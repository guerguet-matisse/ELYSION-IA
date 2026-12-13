package agent

import (
	"compress/gzip"
	"encoding/gob"
	"io/fs"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"
)

const MaxFiles = 50000

type FileEntry struct {
	Mod    int64
	Size   int64
	Chunks []string
	Err    string
}

type Hit struct {
	Path     string  `json:"path"`
	Title    string  `json:"title"`
	Excerpt  string  `json:"excerpt"`
	Score    float64 `json:"score"`
	Modified string  `json:"modified,omitempty"`
}

type posting struct {
	chunk int
	tf    float64
}

// Index : index plein texte local (BM25), conservé sur le PC dans le dossier de l'utilisateur.
type Index struct {
	mu       sync.RWMutex
	Files    map[string]*FileEntry // chemin absolu → contenu découpé
	path     string
	refs     []chunkRef
	post     map[string][]posting
	lens     []float64
	avg      float64
	LastScan time.Time
	scanning bool
}

type chunkRef struct {
	file string
	text string
}

type Stats struct {
	Files      int       `json:"files"`
	Chunks     int       `json:"chunks"`
	Unreadable int       `json:"unreadable"`
	LastScan   time.Time `json:"last_scan"`
	Scanning   bool      `json:"scanning"`
}

func NewIndex(path string) *Index {
	ix := &Index{Files: map[string]*FileEntry{}, path: path}
	ix.load()
	ix.rebuild()
	return ix
}

func (ix *Index) load() {
	f, err := os.Open(ix.path)
	if err != nil {
		return
	}
	defer f.Close()
	zr, err := gzip.NewReader(f)
	if err != nil {
		return
	}
	var files map[string]*FileEntry
	if gob.NewDecoder(zr).Decode(&files) == nil {
		ix.Files = files
	}
}

func (ix *Index) save() error {
	if err := os.MkdirAll(filepath.Dir(ix.path), 0o700); err != nil {
		return err
	}
	tmp := ix.path + ".tmp"
	f, err := os.OpenFile(tmp, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o600) // lisible par l'utilisateur seul
	if err != nil {
		return err
	}
	zw := gzip.NewWriter(f)
	ix.mu.RLock()
	err = gob.NewEncoder(zw).Encode(ix.Files)
	ix.mu.RUnlock()
	if err2 := zw.Close(); err == nil {
		err = err2
	}
	if err2 := f.Close(); err == nil {
		err = err2
	}
	if err != nil {
		os.Remove(tmp)
		return err
	}
	return os.Rename(tmp, ix.path)
}

func (ix *Index) rebuild() {
	ix.mu.Lock()
	defer ix.mu.Unlock()
	ix.refs, ix.post, ix.lens = nil, map[string][]posting{}, nil
	paths := make([]string, 0, len(ix.Files))
	for p := range ix.Files {
		paths = append(paths, p)
	}
	sort.Strings(paths)
	total := 0.0
	for _, p := range paths {
		for _, c := range ix.Files[p].Chunks {
			id := len(ix.refs)
			ix.refs = append(ix.refs, chunkRef{p, c})
			toks := Tokens(filepath.Base(p) + " " + c)
			tf := map[string]float64{}
			for _, t := range toks {
				tf[t]++
			}
			for t, n := range tf {
				ix.post[t] = append(ix.post[t], posting{id, n})
			}
			ix.lens = append(ix.lens, float64(len(toks)))
			total += float64(len(toks))
		}
	}
	if len(ix.lens) > 0 {
		ix.avg = total / float64(len(ix.lens))
	}
}

// Scan : met l'index à jour (fichiers nouveaux, modifiés, supprimés) pour les dossiers activés.
func (ix *Index) Scan(folders []Folder) (changed bool) {
	ix.mu.Lock()
	if ix.scanning {
		ix.mu.Unlock()
		return false
	}
	ix.scanning = true
	old := ix.Files
	ix.mu.Unlock()
	next := map[string]*FileEntry{}
	count := 0
	for _, fo := range folders {
		if !fo.Enabled {
			continue
		}
		root := fo.Path
		_ = filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
			if err != nil {
				if d != nil && d.IsDir() && p != root {
					return fs.SkipDir
				}
				return nil
			}
			if d.IsDir() {
				if p != root && skipDir(d.Name()) {
					return fs.SkipDir
				}
				return nil
			}
			if !d.Type().IsRegular() || count >= MaxFiles { // liens, raccourcis, jonctions : jamais suivis
				return nil
			}
			name := d.Name()
			if strings.HasPrefix(name, "~$") || strings.HasPrefix(name, ".") || !Extensions[strings.ToLower(filepath.Ext(name))] {
				return nil
			}
			info, err := d.Info()
			if err != nil || info.Size() > MaxFileBytes || info.Size() == 0 {
				return nil
			}
			count++
			if e, ok := old[p]; ok && e.Mod == info.ModTime().Unix() && e.Size == info.Size() {
				next[p] = e
				return nil
			}
			changed = true
			e := &FileEntry{Mod: info.ModTime().Unix(), Size: info.Size()}
			if text, err := Extract(p); err != nil {
				e.Err = err.Error()
			} else {
				e.Chunks = Chunks(text)
			}
			next[p] = e
			return nil
		})
	}
	if len(next) != len(old) {
		changed = true
	}
	ix.mu.Lock()
	ix.Files, ix.LastScan, ix.scanning = next, time.Now(), false
	ix.mu.Unlock()
	if changed {
		ix.rebuild()
		_ = ix.save()
	}
	return changed
}

func (ix *Index) Stats() Stats {
	ix.mu.RLock()
	defer ix.mu.RUnlock()
	s := Stats{Files: len(ix.Files), Chunks: len(ix.refs), LastScan: ix.LastScan, Scanning: ix.scanning}
	for _, e := range ix.Files {
		if e.Err != "" {
			s.Unreadable++
		}
	}
	return s
}

// Search : BM25, 2 passages au plus par fichier. Les chemins renvoyés sont relatifs au profil de l'utilisateur.
func (ix *Index) Search(q string, k int) []Hit {
	ix.mu.RLock()
	defer ix.mu.RUnlock()
	toks := Tokens(q)
	if len(toks) == 0 || len(ix.refs) == 0 {
		return nil
	}
	n := float64(len(ix.refs))
	scores := map[int]float64{}
	seen := map[string]bool{}
	for _, t := range toks {
		if seen[t] {
			continue
		}
		seen[t] = true
		ps := ix.post[t]
		if len(ps) == 0 {
			continue
		}
		idf := math.Log(1 + (n-float64(len(ps))+0.5)/(float64(len(ps))+0.5))
		for _, p := range ps {
			l := ix.lens[p.chunk] / math.Max(ix.avg, 1)
			scores[p.chunk] += idf * p.tf * 2.2 / (p.tf + 1.2*(0.25+0.75*l))
		}
	}
	ids := make([]int, 0, len(scores))
	for id := range scores {
		ids = append(ids, id)
	}
	sort.Slice(ids, func(a, b int) bool { return scores[ids[a]] > scores[ids[b]] })
	home, _ := os.UserHomeDir()
	per := map[string]int{}
	var out []Hit
	for _, id := range ids {
		r := ix.refs[id]
		if per[r.file] >= 2 {
			continue
		}
		per[r.file]++
		rel := r.file
		if rp, err := filepath.Rel(home, r.file); err == nil && !strings.HasPrefix(rp, "..") {
			rel = filepath.ToSlash(rp)
		}
		ex := cut(r.text, 1400)
		mod := ""
		if e := ix.Files[r.file]; e != nil {
			mod = time.Unix(e.Mod, 0).Format("2006-01-02")
		}
		out = append(out, Hit{Path: cut(rel, 480), Title: cut(filepath.Base(r.file), 190), Excerpt: ex, Score: math.Round(scores[id]*1000) / 1000, Modified: mod})
		if len(out) >= k {
			break
		}
	}
	return out
}

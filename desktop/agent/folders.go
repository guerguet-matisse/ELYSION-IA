package agent

import (
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
)

// Dossiers et noms jamais parcourus : système, applications, profils, caches, corbeilles, dépôts de code.
var skipDirs = map[string]bool{"appdata": true, "library": true, "applications": true, "application data": true,
	"node_modules": true, "$recycle.bin": true, "system volume information": true, "windows": true, "program files": true,
	"program files (x86)": true, "programdata": true, "__pycache__": true, ".git": true, "venv": true, ".venv": true,
	"onedrivetemp": true, "temp": true, "tmp": true, "cache": true, "caches": true}

var systemRoots = []string{`C:\Windows`, `C:\Program Files`, `C:\Program Files (x86)`, `C:\ProgramData`, "/System", "/Library",
	"/Applications", "/usr", "/bin", "/sbin", "/etc", "/var", "/private", "/opt", "/Volumes/Recovery"}

type Folder struct {
	Path    string `json:"path"`
	Label   string `json:"label"`
	Default bool   `json:"default"`
	Enabled bool   `json:"enabled"`
}

func samePrefix(p, root string) bool {
	if runtime.GOOS == "windows" || runtime.GOOS == "darwin" { // systèmes de fichiers insensibles à la casse
		p, root = strings.ToLower(p), strings.ToLower(root)
	}
	root = strings.TrimRight(root, `\/`)
	return p == root || strings.HasPrefix(p, root+string(filepath.Separator))
}

// DefaultFolders : Documents, Bureau, Téléchargements de l'utilisateur (dossiers réels, y compris redirigés vers OneDrive).
func DefaultFolders() []Folder {
	var out []Folder
	for _, k := range []struct{ id, label string }{{"documents", "Documents"}, {"desktop", "Bureau"}, {"downloads", "Téléchargements"}} {
		if p := knownFolder(k.id); p != "" {
			if st, err := os.Stat(p); err == nil && st.IsDir() {
				out = append(out, Folder{Path: p, Label: k.label, Default: true, Enabled: true})
			}
		}
	}
	return out
}

// ValidateFolder : un dossier ajouté par l'utilisateur doit être dans son profil, hors zones système, et pas le profil entier.
func ValidateFolder(p string) (string, error) {
	if strings.TrimSpace(p) == "" {
		return "", errors.New("chemin vide")
	}
	if strings.HasPrefix(p, "~") {
		h, _ := os.UserHomeDir()
		p = filepath.Join(h, p[1:])
	}
	if !filepath.IsAbs(p) {
		return "", errors.New("indiquez un chemin complet (ex. C:\\Users\\vous\\Projets)")
	}
	p, err := filepath.EvalSymlinks(filepath.Clean(p))
	if err != nil {
		return "", errors.New("dossier introuvable")
	}
	st, err := os.Stat(p)
	if err != nil || !st.IsDir() {
		return "", errors.New("ce n'est pas un dossier")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	if h, err := filepath.EvalSymlinks(home); err == nil {
		home = h
	}
	if !samePrefix(p, home) {
		return "", errors.New("seuls les dossiers de votre profil utilisateur sont autorisés")
	}
	if samePrefix(home, p) {
		return "", errors.New("choisissez un sous-dossier, pas votre profil entier")
	}
	for _, part := range strings.Split(strings.TrimPrefix(p[len(home):], string(filepath.Separator)), string(filepath.Separator)) {
		if skipDirs[strings.ToLower(part)] || strings.HasPrefix(part, ".") {
			return "", errors.New("dossier système ou d'application : non autorisé")
		}
	}
	for _, r := range systemRoots {
		if samePrefix(p, r) {
			return "", errors.New("dossier système : non autorisé")
		}
	}
	return p, nil
}

// skipDir : décision de parcours pour un sous-dossier rencontré.
func skipDir(name string) bool {
	n := strings.ToLower(name)
	return skipDirs[n] || strings.HasPrefix(n, ".") || strings.HasPrefix(n, "~") || strings.HasPrefix(n, "$")
}

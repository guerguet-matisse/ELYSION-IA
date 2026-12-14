package agent

import (
	"archive/zip"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"testing"
	"time"
)

func writeZip(t *testing.T, path string, files map[string]string) {
	f, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	z := zip.NewWriter(f)
	for n, c := range files {
		w, _ := z.Create(n)
		io.WriteString(w, c)
	}
	z.Close()
	f.Close()
}

func TestExtractFormats(t *testing.T) {
	d := t.TempDir()
	writeZip(t, filepath.Join(d, "a.docx"), map[string]string{"word/document.xml": `<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Délai : </w:t></w:r><w:r><w:t>48 heures</w:t></w:r></w:p><w:p><w:r><w:t>Préavis 3 mois</w:t></w:r></w:p></w:body></w:document>`})
	writeZip(t, filepath.Join(d, "b.xlsx"), map[string]string{
		"xl/sharedStrings.xml":     `<sst><si><t>Client</t></si><si><t>Dupont</t></si></sst>`,
		"xl/worksheets/sheet1.xml": `<worksheet><sheetData><row><c t="s"><v>0</v></c><c><v>1200.5</v></c></row><row><c t="s"><v>1</v></c><c t="inlineStr"><is><t>payée</t></is></c></row></sheetData></worksheet>`})
	writeZip(t, filepath.Join(d, "c.pptx"), map[string]string{"ppt/slides/slide2.xml": `<p:sld xmlns:a="x"><a:p><a:r><a:t>Deuxième</a:t></a:r></a:p></p:sld>`,
		"ppt/slides/slide1.xml": `<p:sld xmlns:a="x"><a:p><a:r><a:t>Première</a:t></a:r></a:p></p:sld>`})
	writeZip(t, filepath.Join(d, "d.odt"), map[string]string{"content.xml": `<office:document-content xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><text:p>Bonjour<text:s/><text:span>Léa</text:span></text:p></office:document-content>`})
	os.WriteFile(filepath.Join(d, "e.txt"), []byte("caf\xe9 cr\xe8me \x80"), 0o600) // Windows-1252
	cases := map[string]string{"a.docx": "Délai : 48 heures\nPréavis 3 mois", "b.xlsx": "Client | 1200.5\nDupont | payée",
		"c.pptx": "Première\n\nDeuxième", "d.odt": "Bonjour Léa", "e.txt": "café crème €"}
	for f, want := range cases {
		got, err := Extract(filepath.Join(d, f))
		if err != nil || !strings.Contains(strings.Join(strings.Fields(got), " "), strings.Join(strings.Fields(want), " ")) {
			t.Errorf("%s : %q (%v), attendu %q", f, got, err, want)
		}
	}
	for _, f := range []string{"lo.pdf", "rl.pdf", "objstm.pdf"} {
		got, err := Extract(filepath.Join("testdata", f))
		if err != nil {
			t.Fatalf("%s : %v", f, err)
		}
		for _, w := range map[string][]string{"lo.pdf": {"48 heures ouvrées", "15 000 € HT", "Deuxième page"}, "objstm.pdf": {"Préavis de résiliation"},
			"rl.pdf": {"filtres d'aspiration tous les 6 mois", "urgence interne : 2222", "extincteurs"}}[f] {
			if !strings.Contains(got, w) {
				t.Errorf("%s : %q absent de %q", f, w, got)
			}
		}
	}
	if _, err := Extract(filepath.Join(d, "x.exe")); err == nil {
		t.Error("format non pris en charge accepté")
	}
	os.WriteFile(filepath.Join(d, "scan.pdf"), []byte("%PDF-1.4\n1 0 obj<</Type/Page>>endobj"), 0o600)
	if _, err := Extract(filepath.Join(d, "scan.pdf")); err == nil {
		t.Error("PDF sans texte : doit être signalé illisible, jamais inventé")
	}
}

func TestZipBombIsBounded(t *testing.T) {
	d := t.TempDir()
	writeZip(t, filepath.Join(d, "big.docx"), map[string]string{"word/document.xml": "<w:t>" + strings.Repeat("A ", 3<<20) + "</w:t>"})
	s, err := Extract(filepath.Join(d, "big.docx"))
	if err != nil || len(s) > maxTextBytes {
		t.Fatalf("texte non borné : %d %v", len(s), err)
	}
}

func setHome(t *testing.T) string {
	h := t.TempDir()
	h, _ = filepath.EvalSymlinks(h)
	t.Setenv("HOME", h)
	t.Setenv("USERPROFILE", h)
	return h
}

func TestFolderRules(t *testing.T) {
	h := setHome(t)
	for _, p := range []string{"Documents", "Projets/Client A", "AppData/Roaming/x", "Library/Mail", ".ssh", "Projets/node_modules"} {
		os.MkdirAll(filepath.Join(h, p), 0o700)
	}
	if _, err := ValidateFolder(filepath.Join(h, "Projets", "Client A")); err != nil {
		t.Fatal(err)
	}
	if _, err := ValidateFolder("~/Projets"); err != nil {
		t.Fatal("~ doit être accepté :", err)
	}
	for _, bad := range []string{h, filepath.Join(h, "AppData", "Roaming", "x"), filepath.Join(h, "Library", "Mail"), filepath.Join(h, ".ssh"),
		filepath.Join(h, "Projets", "node_modules"), os.TempDir(), "/etc", `C:\Windows\System32`, "Projets", filepath.Join(h, "absent")} {
		if _, err := ValidateFolder(bad); err == nil {
			t.Errorf("accepté à tort : %s", bad)
		}
	}
	if runtime.GOOS != "windows" {
		os.Symlink("/etc", filepath.Join(h, "Projets", "lien"))
		if _, err := ValidateFolder(filepath.Join(h, "Projets", "lien")); err == nil {
			t.Error("lien vers un dossier système accepté")
		}
	}
}

func TestScanSkipsSystemHiddenLinksAndSearches(t *testing.T) {
	h := setHome(t)
	docs := filepath.Join(h, "Documents")
	for _, p := range []string{"Contrats", ".cache", "AppData", "node_modules"} {
		os.MkdirAll(filepath.Join(docs, p), 0o700)
	}
	os.WriteFile(filepath.Join(docs, "Contrats", "dupont.txt"), []byte("Le cadenas du local vélo a pour code 4812.\nRendez-vous jeudi."), 0o600)
	os.WriteFile(filepath.Join(docs, "notes.md"), []byte("Liste de courses : pain, lait."), 0o600)
	os.WriteFile(filepath.Join(docs, ".cache", "x.txt"), []byte("cadenas secret caché"), 0o600)
	os.WriteFile(filepath.Join(docs, "AppData", "y.txt"), []byte("cadenas application"), 0o600)
	os.WriteFile(filepath.Join(docs, "~$brouillon.txt"), []byte("cadenas temporaire"), 0o600)
	os.WriteFile(filepath.Join(docs, "prog.exe"), []byte("cadenas binaire"), 0o600)
	os.WriteFile(filepath.Join(h, "hors-dossier.txt"), []byte("cadenas hors dossier"), 0o600)
	if runtime.GOOS != "windows" {
		os.Symlink(h, filepath.Join(docs, "boucle"))
		os.Symlink(filepath.Join(h, "hors-dossier.txt"), filepath.Join(docs, "lien.txt"))
	}
	ix := NewIndex(filepath.Join(t.TempDir(), "i.gob.gz"))
	if !ix.Scan([]Folder{{Path: docs, Enabled: true}}) {
		t.Fatal("rien indexé")
	}
	st := ix.Stats()
	if st.Files != 2 {
		t.Fatalf("2 fichiers attendus, %d : %v", st.Files, ix.Files)
	}
	hits := ix.Search("code du cadenas du local velo", 5)
	if len(hits) != 1 || hits[0].Title != "dupont.txt" || hits[0].Path != "Documents/Contrats/dupont.txt" || !strings.Contains(hits[0].Excerpt, "4812") {
		t.Fatalf("recherche : %+v", hits)
	}
	if ix.Scan([]Folder{{Path: docs, Enabled: true}}) {
		t.Error("rien n'a changé : pas de réindexation attendue")
	}
	os.Remove(filepath.Join(docs, "notes.md"))
	ix.Scan([]Folder{{Path: docs, Enabled: true}})
	if ix.Stats().Files != 1 {
		t.Error("fichier supprimé encore indexé")
	}
	ix2 := NewIndex(ix.path) // index conservé sur le disque, lisible par l'utilisateur seul
	if len(ix2.Search("cadenas", 3)) != 1 {
		t.Error("index non rechargé")
	}
	if fi, _ := os.Stat(ix.path); runtime.GOOS != "windows" && fi.Mode().Perm() != 0o600 {
		t.Errorf("droits du fichier d'index : %v", fi.Mode().Perm())
	}
	ix.Scan([]Folder{{Path: docs, Enabled: false}})
	if ix.Stats().Files != 0 {
		t.Error("dossier désactivé encore indexé")
	}
}

func TestLocalPageSecurity(t *testing.T) {
	setHome(t)
	a := New(t.TempDir(), 47615)
	h := a.Handler()
	call := func(method, path, host, origin, token, body string) int {
		r := httptest.NewRequest(method, path, strings.NewReader(body))
		r.Host = host
		if origin != "" {
			r.Header.Set("Origin", origin)
		}
		if token != "" {
			r.Header.Set("X-Elysion-Token", token)
		}
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w.Code
	}
	ok := "127.0.0.1:47615"
	if c := call("GET", "/", ok, "", "", ""); c != 200 {
		t.Fatal("page", c)
	}
	if call("GET", "/", "evil.example:47615", "", "", "") != 403 {
		t.Error("DNS rebinding : hôte étranger accepté")
	}
	if call("GET", "/api/state", ok, "", "", "") != 403 {
		t.Error("API sans jeton acceptée")
	}
	if call("POST", "/api/search", ok, "https://site-malveillant.fr", a.token, `{"q":"x"}`) != 403 {
		t.Error("requête d'un autre site acceptée")
	}
	if call("POST", "/api/search", ok, "http://127.0.0.1:47615", a.token, `{"q":"x"}`) != 200 {
		t.Error("requête légitime refusée")
	}
	if call("POST", "/api/folders", ok, "", a.token, `{"action":"add","path":"/etc"}`) != 400 {
		t.Error("dossier système accepté via la page")
	}
}

// Faux serveur ELYSION en HTTPS (certificat auto-signé) : association, épinglage, recherche relayée.
func TestPairingPinningAndPolling(t *testing.T) {
	h := setHome(t)
	docs := filepath.Join(h, "Documents")
	os.MkdirAll(docs, 0o700)
	os.WriteFile(filepath.Join(docs, "budget.txt"), []byte("Budget vacances : 1 850 euros pour la Bretagne."), 0o600)
	var mu sync.Mutex
	got := map[string]any{}
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		switch r.URL.Path {
		case "/api/v1/agent/pair":
			var b map[string]string
			json.NewDecoder(r.Body).Decode(&b)
			if b["code"] != "ABCD-2345" {
				w.WriteHeader(400)
				io.WriteString(w, `{"detail":"Code invalide"}`)
				return
			}
			io.WriteString(w, `{"device_id":"d1","token":"tok-123","user":"lea@acme.fr","tenant":"Acme"}`)
		case "/api/v1/agent/poll":
			if r.Header.Get("Authorization") != "Device tok-123" {
				w.WriteHeader(401)
				return
			}
			if got["asked"] == nil {
				got["asked"] = true
				io.WriteString(w, `{"requests":[{"id":"r1","q":"budget vacances Bretagne","k":5}]}`)
				return
			}
			io.WriteString(w, `{"requests":[]}`)
		case "/api/v1/agent/results/r1":
			var b map[string]any
			json.NewDecoder(r.Body).Decode(&b)
			got["results"] = b["results"]
			w.WriteHeader(204)
		case "/api/v1/agent/stats":
			w.WriteHeader(204)
		}
	}))
	defer srv.Close()
	a := New(t.TempDir(), 47615)
	a.ix.Scan(a.cfg.Folders())
	trustLocal = false // simule un serveur distant
	defer func() { trustLocal = true }()
	err := a.cl.Pair(srv.URL, "ABCD-2345", "PC-Test", "linux", "")
	ce, isCert := err.(*CertError)
	if !isCert || len(ce.SHA256) != 64 {
		t.Fatalf("certificat auto-signé : erreur d'empreinte attendue, obtenu %v", err)
	}
	if fingerprint(srv.Certificate().Raw) != ce.SHA256 {
		t.Fatal("empreinte incorrecte")
	}
	a.cfg.PinSHA = "00" + ce.SHA256[2:] // mauvaise empreinte : refus
	if err := a.cl.Pair(srv.URL, "ABCD-2345", "PC-Test", "linux", ""); err == nil {
		t.Fatal("certificat différent de l'empreinte accepté")
	}
	a.cfg.PinSHA = ce.SHA256
	if err := a.cl.Pair(srv.URL, "MAUVAIS", "PC-Test", "linux", ""); err == nil || !strings.Contains(err.Error(), "Code invalide") {
		t.Fatalf("code invalide : %v", err)
	}
	// empreinte copiée depuis ELYSION (format libre) : approuvée et association faite en une fois
	a.cfg.PinSHA = ""
	if err := a.cl.Pair(srv.URL, "ABCD-2345", "PC-Test", "linux", "00"+ce.SHA256[2:]); err == nil {
		t.Fatal("empreinte attendue différente : association acceptée")
	}
	if a.cfg.PinSHA != "" {
		t.Fatal("empreinte erronée enregistrée")
	}
	pretty := ""
	for i := 0; i < len(ce.SHA256); i += 2 {
		pretty += strings.ToLower(ce.SHA256[i:i+2]) + ":"
	}
	if err := a.cl.Pair(srv.URL, "ABCD-2345", "PC-Test", "linux", " "+pretty); err != nil {
		t.Fatal(err)
	}
	saved := LoadConfig(filepath.Dir(a.cfg.path))
	if saved.Token != "tok-123" || saved.User != "lea@acme.fr" || saved.PinSHA != ce.SHA256 {
		t.Fatalf("configuration non enregistrée : %+v", saved)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := a.cl.Poll(ctx, a.ix, 1); err != nil {
		t.Fatal(err)
	}
	mu.Lock()
	res, _ := got["results"].([]any)
	mu.Unlock()
	if len(res) != 1 || !strings.Contains(res[0].(map[string]any)["excerpt"].(string), "1 850 euros") {
		t.Fatalf("résultats relayés : %v", got["results"])
	}
	// serveur sur ce PC (localhost) : approbation automatique, sans recopie
	trustLocal = true
	b := New(t.TempDir(), 47616)
	if err := b.cl.Pair(srv.URL, "ABCD-2345", "PC-Local", "linux", ""); err != nil || b.cfg.PinSHA != ce.SHA256 {
		t.Fatalf("serveur local : %v (pin %q)", err, b.cfg.PinSHA)
	}
	a.cfg.Token = "révoqué"
	if err := a.cl.Poll(ctx, a.ix, 1); err != ErrUnpaired {
		t.Fatalf("jeton refusé : ErrUnpaired attendu, obtenu %v", err)
	}
}

func TestChunksAndTokens(t *testing.T) {
	c := Chunks(strings.Repeat("Phrase numéro un du paragraphe. ", 80))
	if len(c) < 2 {
		t.Fatal("texte long non découpé")
	}
	for _, x := range c {
		if len(x) > 1300 {
			t.Fatalf("passage trop long : %d", len(x))
		}
	}
	if got := strings.Join(Tokens("Le Délai d'INTERVENTION : 48h"), ","); got != "delai,intervention,48h" {
		t.Fatal(got)
	}
	if cut("été", 1) != "" || cut("été", 2) != "é" || cut("été", 3) != "ét" {
		t.Fatal("découpe UTF-8 incorrecte")
	}
}

package agent

import (
	"context"
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"
)

const DefaultPort = 47615

var ErrRunning = errors.New("l'agent ELYSION fonctionne déjà sur ce PC")

type Agent struct {
	cfg      *Config
	ix       *Index
	cl       *Client
	token    string // jeton de la page locale (anti-CSRF) : seule la page servie par l'agent le connaît
	port     int
	reindex  chan struct{}
	mu       sync.Mutex
	online   bool
	lastErr  string
	certSeen string
}

func New(dir string, port int) *Agent {
	b := make([]byte, 24)
	_, _ = rand.Read(b)
	cfg := LoadConfig(dir)
	return &Agent{cfg: cfg, ix: NewIndex(filepath.Join(dir, "index.gob.gz")), cl: &Client{cfg: cfg},
		token: hex.EncodeToString(b), port: port, reindex: make(chan struct{}, 1)}
}

func (a *Agent) setErr(err error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.lastErr = ""
	if err != nil {
		a.lastErr = err.Error()
		var ce *CertError
		if errors.As(err, &ce) {
			a.certSeen = ce.SHA256
		}
	}
}

func (a *Agent) paired() bool {
	a.cfg.mu.Lock()
	defer a.cfg.mu.Unlock()
	return a.cfg.Token != ""
}

// Run : page locale + indexation périodique + relais vers le serveur. Bloquant jusqu'à l'annulation du contexte.
func (a *Agent) Run(ctx context.Context) error {
	ln, err := net.Listen("tcp", "127.0.0.1:"+strconv.Itoa(a.port)) // jamais accessible depuis le réseau
	if err != nil {
		return ErrRunning
	}
	srv := &http.Server{Handler: a.Handler(), ReadHeaderTimeout: 5 * time.Second}
	go func() { <-ctx.Done(); _ = srv.Close() }()
	go a.scanLoop(ctx)
	go a.pollLoop(ctx)
	if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	return nil
}

func (a *Agent) scanLoop(ctx context.Context) {
	for {
		folders := a.cfg.Folders()
		a.ix.Scan(folders)
		if a.paired() {
			a.cl.SendStats(a.ix.Stats(), len(folders))
		}
		select {
		case <-ctx.Done():
			return
		case <-a.reindex:
		case <-time.After(10 * time.Minute):
		}
	}
}

func (a *Agent) pollLoop(ctx context.Context) {
	wait := 2 * time.Second
	for ctx.Err() == nil {
		if !a.paired() {
			a.mu.Lock()
			a.online = false
			a.mu.Unlock()
			select {
			case <-ctx.Done():
				return
			case <-time.After(2 * time.Second):
			}
			continue
		}
		a.mu.Lock()
		w := 25
		if !a.online { // première connexion : réponse rapide pour afficher « En ligne » tout de suite
			w = 1
		}
		a.mu.Unlock()
		err := a.cl.Poll(ctx, a.ix, w)
		a.setErr(err)
		a.mu.Lock()
		a.online = err == nil
		a.mu.Unlock()
		if err == nil {
			wait = 2 * time.Second
			continue
		}
		if errors.Is(err, ErrUnpaired) {
			a.cfg.mu.Lock()
			a.cfg.Token = ""
			a.cfg.mu.Unlock()
			_ = a.cfg.Save()
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(wait):
		}
		if wait < time.Minute {
			wait *= 2
		}
	}
}

// ---------- page locale http://127.0.0.1:47615 ----------

func (a *Agent) allowed(r *http.Request) bool {
	host := r.Host
	ok := host == "127.0.0.1:"+strconv.Itoa(a.port) || host == "localhost:"+strconv.Itoa(a.port) // contre le « DNS rebinding »
	if o := r.Header.Get("Origin"); o != "" && o != "http://"+host {
		ok = false // requête venant d'un autre site
	}
	return ok
}

func (a *Agent) Handler() http.Handler {
	m := http.NewServeMux()
	m.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
		if !a.allowed(r) {
			http.Error(w, "interdit", 403)
			return
		}
		w.Write([]byte("elysion-agent " + Version))
	})
	m.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if !a.allowed(r) || r.URL.Path != "/" {
			http.Error(w, "interdit", 403)
			return
		}
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
		w.Header().Set("X-Frame-Options", "DENY")
		w.Header().Set("Cache-Control", "no-store")
		w.Write([]byte(strings.Replace(page, "{{TOKEN}}", a.token, 1)))
	})
	m.HandleFunc("/api/", a.api)
	return m
}

func (a *Agent) api(w http.ResponseWriter, r *http.Request) {
	if !a.allowed(r) || subtle.ConstantTimeCompare([]byte(r.Header.Get("X-Elysion-Token")), []byte(a.token)) != 1 {
		http.Error(w, `{"error":"interdit"}`, 403)
		return
	}
	var in struct{ Server, Code, Name, Path, Action, Q, SHA string }
	if r.Method == "POST" {
		if !strings.HasPrefix(r.Header.Get("Content-Type"), "application/json") {
			http.Error(w, `{"error":"type"}`, 415)
			return
		}
		_ = json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<10)).Decode(&in)
	}
	reply := func(v any, err error) {
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		if err != nil {
			w.WriteHeader(400)
			v = map[string]any{"error": err.Error()}
		}
		_ = json.NewEncoder(w).Encode(v)
	}
	switch r.URL.Path {
	case "/api/state":
		reply(a.state(), nil)
	case "/api/pair":
		name := strings.TrimSpace(in.Name)
		if name == "" {
			name, _ = os.Hostname()
		}
		err := a.cl.Pair(in.Server, in.Code, cut(name, 100), runtime.GOOS)
		a.setErr(err)
		if err == nil {
			a.kick()
		}
		reply(a.state(), err)
	case "/api/trust":
		a.mu.Lock()
		seen := a.certSeen
		a.mu.Unlock()
		if seen == "" || !strings.EqualFold(strings.ReplaceAll(in.SHA, ":", ""), seen) {
			reply(nil, errors.New("l'empreinte saisie ne correspond pas au certificat présenté par le serveur"))
			return
		}
		a.cfg.mu.Lock()
		a.cfg.PinSHA = seen
		a.cfg.mu.Unlock()
		reply(a.state(), a.cfg.Save())
	case "/api/folders":
		reply(a.folders(in.Action, in.Path))
	case "/api/reindex":
		a.kick()
		reply(a.state(), nil)
	case "/api/search":
		reply(map[string]any{"hits": a.ix.Search(in.Q, 8)}, nil)
	case "/api/unpair":
		a.cfg.mu.Lock()
		a.cfg.Token, a.cfg.DeviceID = "", ""
		a.cfg.mu.Unlock()
		reply(a.state(), a.cfg.Save())
	default:
		http.Error(w, `{"error":"inconnu"}`, 404)
	}
}

func (a *Agent) kick() {
	select {
	case a.reindex <- struct{}{}:
	default:
	}
}

func (a *Agent) folders(action, p string) (any, error) {
	c := a.cfg
	switch action {
	case "add":
		v, err := ValidateFolder(p)
		if err != nil {
			return nil, err
		}
		c.mu.Lock()
		c.Custom = append(c.Custom, v)
		c.mu.Unlock()
	case "remove":
		c.mu.Lock()
		var keep []string
		for _, x := range c.Custom {
			if x != p {
				keep = append(keep, x)
			}
		}
		c.Custom = keep
		c.mu.Unlock()
	case "toggle":
		c.mu.Lock()
		var keep []string
		found := false
		for _, x := range c.Disabled {
			if x == p {
				found = true
			} else {
				keep = append(keep, x)
			}
		}
		if !found {
			keep = append(keep, p)
		}
		c.Disabled = keep
		c.mu.Unlock()
	default:
		return nil, errors.New("action inconnue")
	}
	if err := c.Save(); err != nil {
		return nil, err
	}
	a.kick()
	return a.state(), nil
}

func (a *Agent) state() map[string]any {
	a.cfg.mu.Lock()
	cfg := map[string]any{"server": a.cfg.Server, "user": a.cfg.User, "tenant": a.cfg.Tenant, "paired": a.cfg.Token != "", "pinned": a.cfg.PinSHA != ""}
	a.cfg.mu.Unlock()
	a.mu.Lock()
	defer a.mu.Unlock()
	cfg["online"], cfg["error"], cfg["cert"] = a.online, a.lastErr, a.certSeen
	cfg["version"], cfg["folders"], cfg["stats"] = Version, a.cfg.Folders(), a.ix.Stats()
	return cfg
}

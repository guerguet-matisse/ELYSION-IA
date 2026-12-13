package agent

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sync"
)

// Config : réglages de l'agent, dans le dossier de configuration de l'utilisateur (accès réservé à lui seul).
type Config struct {
	Server   string   `json:"server"`
	Token    string   `json:"token,omitempty"`
	DeviceID string   `json:"device_id,omitempty"`
	User     string   `json:"user,omitempty"`
	Tenant   string   `json:"tenant,omitempty"`
	PinSHA   string   `json:"pin_sha256,omitempty"` // certificat du serveur approuvé explicitement (auto-signé)
	Custom   []string `json:"custom_folders"`
	Disabled []string `json:"disabled_defaults"`
	mu       sync.Mutex
	path     string
}

func Dir() string {
	d, err := os.UserConfigDir()
	if err != nil {
		d = os.TempDir()
	}
	return filepath.Join(d, "ELYSION")
}

func LoadConfig(dir string) *Config {
	c := &Config{path: filepath.Join(dir, "agent.json")}
	if b, err := os.ReadFile(c.path); err == nil {
		_ = json.Unmarshal(b, c)
	}
	return c
}

func (c *Config) Save() error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if err := os.MkdirAll(filepath.Dir(c.path), 0o700); err != nil {
		return err
	}
	b, err := json.MarshalIndent(c, "", "  ")
	if err != nil {
		return err
	}
	tmp := c.path + ".tmp"
	if err := os.WriteFile(tmp, b, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, c.path)
}

// Folders : dossiers par défaut (désactivables) + dossiers ajoutés, revalidés à chaque lecture.
func (c *Config) Folders() []Folder {
	c.mu.Lock()
	disabled := map[string]bool{}
	for _, d := range c.Disabled {
		disabled[d] = true
	}
	custom := append([]string{}, c.Custom...)
	c.mu.Unlock()
	out := DefaultFolders()
	for i := range out {
		out[i].Enabled = !disabled[out[i].Path]
	}
	for _, p := range custom {
		if v, err := ValidateFolder(p); err == nil {
			dup := false
			for _, f := range out {
				if samePrefix(v, f.Path) && f.Enabled {
					dup = true
				}
			}
			if !dup {
				out = append(out, Folder{Path: v, Label: filepath.Base(v), Enabled: true})
			}
		}
	}
	return out
}

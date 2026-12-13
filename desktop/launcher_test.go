package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestConfigCreatedThenRead(t *testing.T) {
	d := t.TempDir()
	c := loadConfig(d)
	if c.URL != defaultURL || !c.AutoStart {
		t.Fatalf("défauts inattendus : %+v", c)
	}
	if _, err := os.Stat(filepath.Join(d, "ELYSION.ini")); err != nil {
		t.Fatal("ELYSION.ini non créé")
	}
	os.WriteFile(filepath.Join(d, "ELYSION.ini"), []byte("; commentaire\r\nURL = https://elysion.corp.local/ \r\nautostart=false\r\n"), 0o644)
	c = loadConfig(d)
	if c.URL != "https://elysion.corp.local" || c.AutoStart {
		t.Fatalf("lecture incorrecte : %+v", c)
	}
}

func TestValidURL(t *testing.T) {
	for _, u := range []string{"https://localhost", "http://10.0.0.5:8443", "https://elysion.corp.local"} {
		if !validURL(u) {
			t.Error("refusée à tort :", u)
		}
	}
	for _, u := range []string{"", "localhost", "file:///C:/x", "javascript:alert(1)", "calc.exe", "https://"} {
		if validURL(u) {
			t.Error("acceptée à tort :", u)
		}
	}
}

func TestHealthy(t *testing.T) {
	ok := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/v1/health/ready" {
			w.Write([]byte(`{"status":"ready"}`))
			return
		}
		w.WriteHeader(404)
	}))
	defer ok.Close()
	if !healthy(ok.URL) { // certificat auto-signé accepté pour le seul test de disponibilité
		t.Fatal("serveur sain non détecté")
	}
	down := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(503) }))
	defer down.Close()
	if healthy(down.URL) || healthy("https://127.0.0.1:9") {
		t.Fatal("serveur indisponible considéré comme sain")
	}
}

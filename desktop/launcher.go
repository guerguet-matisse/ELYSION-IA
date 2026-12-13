// ELYSION — lanceur de bureau Windows.
// Ouvre ELYSION dans une fenêtre d'application dédiée (Edge ou Chrome en mode « app », sans barre d'adresse).
// Si le serveur ne répond pas et que l'exécutable est posé dans le dossier d'installation (à côté de
// docker-compose.yml), il propose de démarrer le serveur avec Docker.
// Configuration : ELYSION.ini à côté de l'exécutable (créé au premier lancement).
package main

import (
	"bufio"
	"context"
	"crypto/tls"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"elysion/desktop/agent"
)

const defaultURL = "https://localhost"

type config struct {
	URL          string
	AutoStart    bool
	StartTimeout time.Duration
}

func exeDir() string {
	p, err := os.Executable()
	if err != nil {
		return "."
	}
	return filepath.Dir(p)
}

// loadConfig lit ELYSION.ini (clé=valeur) ; le crée avec les valeurs par défaut s'il n'existe pas.
func loadConfig(dir string) config {
	c := config{URL: defaultURL, AutoStart: true, StartTimeout: 180 * time.Second}
	path := filepath.Join(dir, "ELYSION.ini")
	f, err := os.Open(path)
	if err != nil {
		_ = os.WriteFile(path, []byte("; Adresse du serveur ELYSION (ex. https://elysion.monentreprise.local)\r\n"+
			"url="+defaultURL+"\r\n"+
			"; Proposer de démarrer le serveur Docker s'il ne répond pas (poste serveur uniquement)\r\n"+
			"autostart=true\r\n"), 0o644)
		return c
	}
	defer f.Close()
	s := bufio.NewScanner(f)
	for s.Scan() {
		line := strings.TrimSpace(s.Text())
		if line == "" || strings.HasPrefix(line, ";") || strings.HasPrefix(line, "#") {
			continue
		}
		k, v, ok := strings.Cut(line, "=")
		if !ok {
			continue
		}
		k, v = strings.ToLower(strings.TrimSpace(k)), strings.TrimSpace(v)
		switch k {
		case "url":
			c.URL = strings.TrimRight(v, "/")
		case "autostart":
			c.AutoStart = strings.EqualFold(v, "true") || v == "1" || strings.EqualFold(v, "oui")
		}
	}
	return c
}

// validURL n'accepte que http(s) : l'adresse est passée au navigateur, jamais à un interpréteur de commandes.
func validURL(raw string) bool {
	u, err := url.Parse(raw)
	return err == nil && (u.Scheme == "https" || u.Scheme == "http") && u.Host != ""
}

// healthy vérifie que l'API répond. La vérification du certificat est désactivée UNIQUEMENT pour ce test
// de disponibilité (certificat auto-signé fréquent en interne) ; aucune donnée n'est envoyée.
func healthy(base string) bool {
	cl := &http.Client{Timeout: 4 * time.Second, Transport: &http.Transport{
		TLSClientConfig: &tls.Config{InsecureSkipVerify: true}, Proxy: nil}}
	r, err := cl.Get(base + "/api/v1/health/ready")
	if err != nil {
		return false
	}
	r.Body.Close()
	return r.StatusCode == 200
}


// agentRunning : l'agent de ce PC répond-il sur 127.0.0.1 ?
func agentRunning() bool {
	cl := &http.Client{Timeout: 800 * time.Millisecond, Transport: &http.Transport{Proxy: nil}}
	r, err := cl.Get("http://127.0.0.1:47615/health")
	if err != nil {
		return false
	}
	r.Body.Close()
	return r.StatusCode == 200
}

// runAgent : mode « --agent » (lancé à l'ouverture de session, sans fenêtre).
func runAgent() error {
	a := agent.New(agent.Dir(), agent.DefaultPort)
	return a.Run(context.Background())
}

const agentURL = "http://127.0.0.1:47615/"

//go:build windows

package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"
	"unsafe"

	"elysion/desktop/agent"
)

const (
	title      = "ELYSION"
	mbOK       = 0x00000000
	mbYesNo    = 0x00000004
	mbIconErr  = 0x00000010
	mbIconQ    = 0x00000020
	mbIconInfo = 0x00000040
	idYes      = 6
	createNoWindow = 0x08000000
)

var (
	user32      = syscall.NewLazyDLL("user32.dll")
	messageBoxW = user32.NewProc("MessageBoxW")
)

func msg(text string, flags uintptr) int {
	t, _ := syscall.UTF16PtrFromString(text)
	c, _ := syscall.UTF16PtrFromString(title)
	r, _, _ := messageBoxW.Call(0, uintptr(unsafe.Pointer(t)), uintptr(unsafe.Pointer(c)), flags)
	return int(r)
}

func hidden(cmd *exec.Cmd) *exec.Cmd {
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: createNoWindow}
	return cmd
}

func startServer(dir string, timeout time.Duration, base string) error {
	if _, err := exec.LookPath("docker"); err != nil {
		return fmt.Errorf("Docker n'est pas installé ou pas dans le PATH")
	}
	if err := hidden(exec.Command("docker", "info")).Run(); err != nil {
		return fmt.Errorf("Docker Desktop n'est pas démarré : lancez-le puis réessayez")
	}
	cmd := hidden(exec.Command("docker", "compose", "up", "-d"))
	cmd.Dir = dir
	if out, err := cmd.CombinedOutput(); err != nil {
		o := string(out)
		if len(o) > 600 {
			o = o[len(o)-600:]
		}
		return fmt.Errorf("docker compose a échoué :\n%s", o)
	}
	for end := time.Now().Add(timeout); time.Now().Before(end); time.Sleep(2 * time.Second) {
		if healthy(base) {
			return nil
		}
	}
	return fmt.Errorf("le serveur a démarré mais ne répond pas encore (premier démarrage ?). Réessayez dans une minute")
}

func browsers() []string {
	var out []string
	for _, env := range []string{"ProgramFiles(x86)", "ProgramFiles", "LocalAppData"} {
		root := os.Getenv(env)
		if root == "" {
			continue
		}
		out = append(out,
			filepath.Join(root, "Microsoft", "Edge", "Application", "msedge.exe"),
			filepath.Join(root, "Google", "Chrome", "Application", "chrome.exe"))
	}
	return out
}

func openApp(base string) error {
	for _, b := range browsers() {
		if _, err := os.Stat(b); err == nil {
			// fenêtre d'application dédiée, profil séparé : sessions ELYSION isolées du navigateur personnel
			prof := filepath.Join(os.Getenv("LocalAppData"), "ELYSION", "profil")
			return exec.Command(b, "--app="+base, "--user-data-dir="+prof, "--no-first-run", "--window-size=1280,860").Start()
		}
	}
	return exec.Command("rundll32", "url.dll,FileProtocolHandler", base).Start() // navigateur par défaut
}

// ensureAgent : démarre l'agent de recherche locale en arrière-plan (sans fenêtre) s'il ne tourne pas déjà.
func ensureAgent() {
	if agentRunning() {
		return
	}
	if self, err := os.Executable(); err == nil {
		cmd := exec.Command(self, "--agent")
		cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: createNoWindow | 0x00000008} // DETACHED_PROCESS
		_ = cmd.Start()
		for i := 0; i < 20 && !agentRunning(); i++ {
			time.Sleep(150 * time.Millisecond)
		}
	}
}

func main() {
	if len(os.Args) > 1 {
		switch os.Args[1] {
		case "--agent": // ouverture de session : agent seul
			if err := runAgent(); err != nil && err != agent.ErrRunning {
				msg("Agent ELYSION : "+err.Error(), mbOK|mbIconErr)
			}
			return
		case "--agent-settings": // réglages de l'agent (dossiers, association)
			ensureAgent()
			_ = exec.Command("rundll32", "url.dll,FileProtocolHandler", agentURL).Start()
			return
		}
	}
	ensureAgent()
	dir := exeDir()
	c := loadConfig(dir)
	if !validURL(c.URL) {
		msg("Adresse invalide dans ELYSION.ini : "+c.URL+"\n\nExemple : url=https://elysion.monentreprise.local", mbOK|mbIconErr)
		os.Exit(1)
	}
	if !healthy(c.URL) {
		_, err := os.Stat(filepath.Join(dir, "docker-compose.yml"))
		isServer := err == nil
		if isServer && c.AutoStart && msg("Le serveur ELYSION ne répond pas sur "+c.URL+".\n\nLe démarrer maintenant ?", mbYesNo|mbIconQ) == idYes {
			if err := startServer(dir, c.StartTimeout, c.URL); err != nil {
				msg("Impossible de démarrer ELYSION :\n\n"+err.Error(), mbOK|mbIconErr)
				os.Exit(1)
			}
		} else if !isServer {
			msg("Le serveur ELYSION ne répond pas sur "+c.URL+".\n\nVérifiez votre connexion au réseau de l'entreprise, "+
				"ou l'adresse dans ELYSION.ini, puis contactez votre administrateur.", mbOK|mbIconErr)
			os.Exit(1)
		} else {
			os.Exit(1)
		}
	}
	if err := openApp(c.URL); err != nil {
		msg("Impossible d'ouvrir la fenêtre ELYSION : "+err.Error(), mbOK|mbIconErr)
		os.Exit(1)
	}
}

//go:build !windows

package main

// Mac (et Linux) : même logique que Windows, sans boîtes de dialogue natives.
//   ELYSION --agent            agent seul (lancé à l'ouverture de session par launchd)
//   ELYSION --agent-settings   réglages de l'agent dans le navigateur
//   ELYSION                    ouvre ELYSION dans le navigateur (et démarre l'agent si besoin)

import (
	"fmt"
	"os"
	"os/exec"
	"runtime"
	"time"

	"elysion/desktop/agent"
)

func openURL(u string) error {
	if runtime.GOOS == "darwin" {
		return exec.Command("open", u).Start()
	}
	return exec.Command("xdg-open", u).Start()
}

func ensureAgent() {
	if agentRunning() {
		return
	}
	if self, err := os.Executable(); err == nil {
		_ = exec.Command(self, "--agent").Start()
		for i := 0; i < 20 && !agentRunning(); i++ {
			time.Sleep(150 * time.Millisecond)
		}
	}
}

func main() {
	if len(os.Args) > 1 {
		switch os.Args[1] {
		case "--agent":
			if err := runAgent(); err != nil && err != agent.ErrRunning {
				fmt.Fprintln(os.Stderr, "Agent ELYSION :", err)
				os.Exit(1)
			}
			return
		case "--agent-settings":
			ensureAgent()
			_ = openURL(agentURL)
			return
		}
	}
	ensureAgent()
	c := loadConfig(agent.Dir()) // ELYSION.ini dans ~/Library/Application Support/ELYSION
	if !validURL(c.URL) {
		fmt.Fprintln(os.Stderr, "Adresse invalide dans ELYSION.ini :", c.URL)
		os.Exit(1)
	}
	if err := openURL(c.URL); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

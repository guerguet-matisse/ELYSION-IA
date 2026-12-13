//go:build !windows

package agent

import (
	"os"
	"path/filepath"
)

func knownFolder(id string) string {
	h, err := os.UserHomeDir()
	if err != nil {
		return ""
	}
	return filepath.Join(h, map[string]string{"documents": "Documents", "desktop": "Desktop", "downloads": "Downloads"}[id])
}

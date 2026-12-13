//go:build windows

package agent

import (
	"syscall"
	"unsafe"
)

type guid struct {
	d1     uint32
	d2, d3 uint16
	d4     [8]byte
}

var (
	shell32        = syscall.NewLazyDLL("shell32.dll")
	ole32          = syscall.NewLazyDLL("ole32.dll")
	getKnownFolder = shell32.NewProc("SHGetKnownFolderPath")
	coTaskMemFree  = ole32.NewProc("CoTaskMemFree")
	folderIDs      = map[string]guid{
		"documents": {0xFDD39AD0, 0x238F, 0x46AF, [8]byte{0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7}},
		"desktop":   {0xB4BFCC3A, 0xDB2C, 0x424C, [8]byte{0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41}},
		"downloads": {0x374DE290, 0x123F, 0x4565, [8]byte{0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B}},
	}
)

// knownFolder : emplacement réel du dossier connu (gère la redirection OneDrive / stratégie d'entreprise).
func knownFolder(id string) string {
	g, ok := folderIDs[id]
	if !ok {
		return ""
	}
	var p *uint16
	r, _, _ := getKnownFolder.Call(uintptr(unsafe.Pointer(&g)), 0, 0, uintptr(unsafe.Pointer(&p)))
	if r != 0 || p == nil {
		return ""
	}
	defer coTaskMemFree.Call(uintptr(unsafe.Pointer(p)))
	return syscall.UTF16ToString(unsafe.Slice(p, 32768))
}

package script

import (
	"encoding/binary"
	"os"
	"path/filepath"
	"testing"
	"unicode/utf16"
)

func TestWindowsEditorLuaFiles(t *testing.T) {
	dir := t.TempDir()
	e := NewEngine(nolog, nil)
	t.Cleanup(e.Close)
	if err := e.SetWorkspace(dir); err != nil {
		t.Fatal(err)
	}
	text := "-- Windows editor\r\nreturn \"héllo 🌍\"\r\n"
	utf16LE := []byte{0xff, 0xfe}
	for _, unit := range utf16.Encode([]rune(text)) {
		utf16LE = binary.LittleEndian.AppendUint16(utf16LE, unit)
	}
	for name, code := range map[string][]byte{
		"utf8.lua":     append([]byte{0xef, 0xbb, 0xbf}, []byte(text)...),
		"utf16-le.lua": utf16LE,
	} {
		t.Run(name, func(t *testing.T) {
			if err := os.WriteFile(filepath.Join(dir, name), code, 0o600); err != nil {
				t.Fatal(err)
			}
			got, err := e.Eval(`return dofile("` + name + `")`)
			if err != nil || got != "héllo 🌍" {
				t.Fatalf("Windows source: %v, %v", got, err)
			}
		})
	}
}

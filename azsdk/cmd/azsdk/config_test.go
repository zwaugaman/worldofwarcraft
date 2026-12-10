package main

import (
	"encoding/binary"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"unicode/utf16"
)

func TestConfigFromPowerShellPreservesWorkspaceAndCharacter(t *testing.T) {
	text := `{"auth_server":"127.0.0.1:13724","data_dir":"C:\\世界 🌍\\data",` +
		`"listen":"127.0.0.1:18780","characters":[{"name":"Leeroywar","account":"fixture",` +
		`"password":"fixture","race":1,"class":1,"workspace":"C:\\Jérôme\\Lua 🌍",` +
		`"script":"C:\\Jérôme\\Lua 🌍\\start.lua"}]}`
	utf16le := []byte{0xff, 0xfe}
	for _, unit := range utf16.Encode([]rune(text)) {
		utf16le = binary.LittleEndian.AppendUint16(utf16le, unit)
	}
	for name, raw := range map[string][]byte{
		"powershell-5-out-file": utf16le,
		"powershell-7-utf8-bom": append([]byte{0xef, 0xbb, 0xbf}, text...),
	} {
		t.Run(name, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "clients hé 🌍.json")
			if err := os.WriteFile(path, raw, 0600); err != nil {
				t.Fatal(err)
			}
			cfg, err := loadConfig(path)
			if err != nil {
				t.Fatal(err)
			}
			if cfg.AuthServer != "127.0.0.1:13724" || cfg.Listen != "127.0.0.1:18780" || cfg.DataDir != `C:\世界 🌍\data` || len(cfg.Characters) != 1 {
				t.Fatalf("config changed: %+v", cfg)
			}
			char := cfg.Characters[0]
			if char.Name != "Leeroywar" || char.Workspace != `C:\Jérôme\Lua 🌍` || char.Script != `C:\Jérôme\Lua 🌍\start.lua` || char.Race != 1 || char.Class != 1 {
				t.Fatalf("character config changed: %+v", char)
			}
		})
	}
}

func TestConfigEncodingErrorIdentifiesFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "broken clients.json")
	if err := os.WriteFile(path, []byte{0xff, 0xfe, '{'}, 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := loadConfig(path); err == nil || !strings.Contains(err.Error(), path) || !strings.Contains(err.Error(), "UTF-16") {
		t.Fatalf("bad encoding diagnostic: %v", err)
	}
}

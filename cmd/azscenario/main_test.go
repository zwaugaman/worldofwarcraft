package main

import (
	"encoding/binary"
	"os"
	"path/filepath"
	"testing"
	"unicode/utf16"
)

func TestApplyReadsPowerShellPlanBeforeSemanticValidation(t *testing.T) {
	// A missing scenario must fail before opening a database or changing actors.
	// Reaching this error proves the real apply entrypoint decoded the plan.
	t.Chdir(filepath.Join("..", ".."))
	text := `{"task":"世界 🌍","scenario":null}`
	raw := []byte{0xff, 0xfe}
	for _, unit := range utf16.Encode([]rune(text)) {
		raw = binary.LittleEndian.AppendUint16(raw, unit)
	}
	path := filepath.Join(t.TempDir(), "plan hé 🌍.json")
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := command([]string{"apply", path}); err == nil || err.Error() != "missing scenario" {
		t.Fatalf("expected semantic plan error after decoding: %v", err)
	}
}

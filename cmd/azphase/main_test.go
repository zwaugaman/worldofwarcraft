package main

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCommandRejectsHistoricalReceiptAndLiveOptions(t *testing.T) {
	path := filepath.Join(t.TempDir(), "old-cleanup.json")
	if err := os.WriteFile(path, []byte(`{"outcome":"completed"}`), 0600); err != nil {
		t.Fatal(err)
	}
	for _, args := range [][]string{{"replay", path}, {"apply", "default"}, nil} {
		var out, errout bytes.Buffer
		if code := run(args, &out, &errout); code != 2 || out.Len() != 0 {
			t.Fatal("unsupported operation or unknown history was accepted", code, out.String())
		}
	}
}

func TestCommandRunsExecutorWithoutAProcessHarness(t *testing.T) {
	path := filepath.Join(t.TempDir(), "empty-cleanup.json")
	text := `{"replay":{"version":1,"owner":"owner","phase":"empty","characters":[],"game_budget_s":10,"complete":true,"frames":[],"omitted_frames":0,"expected":{"outcome":"completed","rpc_calls":{"start":0,"sample":0,"stop":0}}}}`
	if err := os.WriteFile(path, []byte(text), 0600); err != nil {
		t.Fatal(err)
	}
	var out, errout bytes.Buffer
	if code := run([]string{"replay", path}, &out, &errout); code != 0 || !strings.Contains(out.String(), `"matched": true`) {
		t.Fatal(code, out.String(), errout.String())
	}
}

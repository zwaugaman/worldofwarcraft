package main

import (
	"encoding/binary"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"unicode/utf16"

	"github.com/pthm/leeroy/azsdk/jqjson"
	"github.com/pthm/leeroy/azsdk/script"
)

func useTCPServer(t *testing.T, handler http.HandlerFunc) {
	t.Helper()
	srv := httptest.NewServer(handler)
	t.Cleanup(srv.Close)
	_, port, err := net.SplitHostPort(srv.Listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("WOW_PORT", port)
}

func TestWindowsEditorPipedInput(t *testing.T) {
	text := `return "héllo 🌍"` + "\r\n"
	wide := []byte{0xff, 0xfe}
	for _, unit := range utf16.Encode([]rune(text)) {
		wide = binary.LittleEndian.AppendUint16(wide, unit)
	}
	for name, source := range map[string][]byte{
		"utf8-bom": append([]byte{0xef, 0xbb, 0xbf}, []byte(text)...), "utf16": wide,
	} {
		t.Run(name, func(t *testing.T) {
			e := script.NewEngine(func(string, ...any) {}, nil)
			t.Cleanup(e.Close)
			useTCPServer(t, func(w http.ResponseWriter, r *http.Request) {
				var req struct{ Params struct{ Code string } }
				if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
					t.Error(err)
				}
				got, err := e.Eval(req.Params.Code)
				if err != nil || got != "héllo 🌍" {
					t.Errorf("piped Lua: %v, %v", got, err)
				}
				json.NewEncoder(w).Encode(map[string]any{"jsonrpc": "2.0", "id": 1,
					"result": map[string]any{"result": got}})
			})
			reader, writer, err := os.Pipe()
			if err != nil {
				t.Fatal(err)
			}
			previous := os.Stdin
			os.Stdin = reader
			t.Cleanup(func() { os.Stdin = previous; reader.Close() })
			if _, err := writer.Write(source); err != nil {
				t.Fatal(err)
			}
			writer.Close()
			if got := run(nil); got != 0 {
				t.Fatalf("piped input failed: exit %d", got)
			}
		})
	}
}

func TestRPCOverTCPSelectsCharacter(t *testing.T) {
	t.Setenv("WOW_CHAR", "Leeroymage")
	useTCPServer(t, func(w http.ResponseWriter, r *http.Request) {
		var req struct {
			Method string
			Params map[string]any
		}
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			t.Error(err)
		}
		if r.URL.Path != "/rpc" || req.Params["char"] != "Leeroymage" {
			t.Errorf("wrong character or endpoint: %s %+v", r.URL.Path, req)
		}
		json.NewEncoder(w).Encode(map[string]any{"jsonrpc": "2.0", "id": 1, "result": req.Method})
	})
	for _, method := range []string{"script.eval", "events.query", "events.wait", "events.subscribe"} {
		if v, ok := rpc(method, jqjson.NewObj()); !ok || v != method {
			t.Fatalf("%s: %v %v", method, v, ok)
		}
	}
}

func TestFileLoadsNativePath(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "Lua scripts hé")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(dir, "test.lua")
	if err := os.WriteFile(path, []byte(`return "loaded native path"`), 0o600); err != nil {
		t.Fatal(err)
	}
	e := script.NewEngine(func(string, ...any) {}, nil)
	t.Cleanup(e.Close)
	if err := e.SetWorkspace(dir); err != nil {
		t.Fatal(err)
	}
	t.Setenv("WOW_CHAR", "")
	useTCPServer(t, func(w http.ResponseWriter, r *http.Request) {
		var req struct{ Params struct{ Code string } }
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			t.Error(err)
		}
		v, err := e.Eval(req.Params.Code)
		if err != nil || v != "loaded native path" {
			t.Errorf("file load: %v, %v; Lua: %s", v, err, req.Params.Code)
		}
		json.NewEncoder(w).Encode(map[string]any{"jsonrpc": "2.0", "id": 1,
			"result": map[string]any{"result": v}})
	})
	if exit := run([]string{"-f", path}); exit != 0 {
		t.Fatalf("wow -f failed: %d", exit)
	}
}

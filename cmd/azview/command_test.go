package main

import (
	"bytes"
	"context"
	"encoding/json"
	"image"
	"image/png"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"

	"github.com/pthm/leeroy/azsdk/script"
)

func commandTestServer(t *testing.T, s *Store) (*server, *commandCenter) {
	t.Helper()
	v := &server{ServeMux: http.NewServeMux(), s: s, title: "local test"}
	c := newCommandCenter(v)
	return v, c
}

func commandPOST(v *server, body string) *httptest.ResponseRecorder {
	r := httptest.NewRequest("POST", "http://127.0.0.1:8800/api/command", strings.NewReader(body))
	r.RemoteAddr = "127.0.0.1:12345"
	r.Header.Set("Origin", "http://127.0.0.1:8800")
	r.Header.Set("Content-Type", "application/json")
	r.Header.Set("X-Leeroy-Command", "1")
	w := httptest.NewRecorder()
	v.ServeHTTP(w, r)
	return w
}

func TestStandaloneCharacterFilesStaySeparate(t *testing.T) {
	s := NewStore()
	src := &Source{Games: map[string]string{}}
	for _, char := range []string{"Leeroywar", "Leeroymage"} {
		path := filepath.Join(t.TempDir(), "events", char+".events.jsonl")
		for _, e := range src.parse(path, `{"t":1000,"type":"state","data":{"map":0,"x":1,"health":{"current":100,"max":100}}}`) {
			s.add(e)
		}
	}
	if len(s.players) != 2 || s.byName["Leeroywar"] == nil || s.byName["Leeroymage"] == nil {
		t.Fatalf("characters merged: %+v", s.players)
	}
	bench := filepath.Join("game", "Benchchar", "events.jsonl")
	if got := src.parse(bench, `{"t":1000,"type":"state","data":{}}`); len(got) != 1 || S(got[0], "char") != "Benchchar" {
		t.Fatalf("bench naming changed: %v", got)
	}
}

func TestCommandStateReadsWithoutConsumingEvalCursor(t *testing.T) {
	var mu sync.Mutex
	methods := []string{}
	rpc := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var in struct {
			Method string
			Params map[string]any
		}
		json.NewDecoder(r.Body).Decode(&in)
		mu.Lock()
		methods = append(methods, in.Method)
		mu.Unlock()
		var result any
		if in.Method == "sessions.list" {
			result = []liveCharacter{{Char: "Leeroywar", Status: "in_world"}, {Char: "Leeroymage", Status: "in_world"}}
		} else if in.Method == "api.call" && in.Params["fn"] == "me.status" {
			result = map[string]any{"name": in.Params["char"], "level": 1}
		} else {
			t.Errorf("unexpected method: %s", in.Method)
		}
		writeJSON(w, map[string]any{"jsonrpc": "2.0", "id": 1, "result": result})
	}))
	defer rpc.Close()
	s := storeOf(t, `{"char":"Leeroywar","t":1000,"type":"damage","data":{"src":{"name":"Leeroywar","player":true},"dst":{"name":"Wolf"},"amount":13}}
{"char":"Leeroywar","t":1100,"type":"damage","data":{"src":{"name":"Wolf"},"dst":{"name":"Leeroywar","player":true},"amount":4,"taken":true}}`)
	v, c := commandTestServer(t, s)
	c.rpcURL = rpc.URL + "/rpc"
	w := httptest.NewRecorder()
	v.ServeHTTP(w, httptest.NewRequest("GET", "/api/command/state", nil))
	var out struct {
		Connected bool
		Sessions  []liveCharacter
		Recorded  []map[string]any
	}
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatal(err)
	}
	if !out.Connected || len(out.Sessions) != 2 || out.Recorded[0]["damage"] != float64(13) || out.Recorded[0]["taken"] != float64(4) {
		t.Fatalf("bad state: %s", w.Body.String())
	}
	mu.Lock()
	defer mu.Unlock()
	if strings.Contains(strings.Join(methods, ","), "script.eval") {
		t.Fatal("polling consumed eval cursor")
	}
}

func TestCommandBatchValidationRepliesAndAudit(t *testing.T) {
	var calls []map[string]any
	rpc := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var in struct {
			Method string
			Params map[string]any
		}
		json.NewDecoder(r.Body).Decode(&in)
		if in.Method == "sessions.list" {
			writeJSON(w, map[string]any{"result": []liveCharacter{{Char: "A", Status: "in_world"}, {Char: "B", Status: "in_world"}}})
			return
		}
		calls = append(calls, in.Params)
		if in.Params["char"] == "B" {
			writeJSON(w, map[string]any{"error": map[string]any{"message": "B disconnected"}})
			return
		}
		writeJSON(w, map[string]any{"result": map[string]any{"result": 42}})
	}))
	defer rpc.Close()
	v, c := commandTestServer(t, NewStore())
	c.rpcURL = rpc.URL + "/rpc"
	c.logPath = filepath.Join(t.TempDir(), "commands.jsonl")
	for _, body := range []string{`{"characters":["A","missing"],"action":"eval","code":"return 42"}`, `{"characters":["A","A"],"action":"eval","code":"return 42"}`, `{"characters":[],"action":"stop"}`, `{"characters":["A"],"action":"eval","code":"return 1"} {}`} {
		if w := commandPOST(v, body); w.Code != 400 {
			t.Fatalf("accepted invalid batch: %s: %d %s", body, w.Code, w.Body.String())
		}
	}
	if len(calls) != 0 {
		t.Fatal("invalid batch partially executed")
	}
	w := commandPOST(v, `{"characters":["A","B"],"action":"eval","code":"return 42"}`)
	var out commandRecord
	json.Unmarshal(w.Body.Bytes(), &out)
	if w.Code != 200 || len(calls) != 2 || len(out.Results) != 2 || out.Results[0].Error != "" || !strings.Contains(out.Results[1].Error, "B disconnected") {
		t.Fatalf("partial result lost: %d %s", w.Code, w.Body.String())
	}
	_, loaded := commandTestServer(t, NewStore())
	loaded.logPath = c.logPath
	loaded.loadHistory()
	if len(loaded.history) != 1 || len(loaded.history[0].Results) != 2 {
		t.Fatalf("audit not recovered: %+v", loaded.history)
	}
	c.chars = []string{"A"}
	if w := commandPOST(v, `{"characters":["B"],"action":"stop"}`); w.Code != 400 {
		t.Fatal("--chars allowlist bypassed")
	}
}

func TestLocalCommandBoundary(t *testing.T) {
	for _, raw := range []string{"http://example.com/rpc", "http://127.0.0.1/other", "https://localhost/rpc", "http://user:pass@localhost/rpc", "http://localhost/rpc?url=http://example.com"} {
		if validateRPC(raw) == nil {
			t.Fatalf("unsafe RPC URL %q", raw)
		}
	}
	for _, raw := range []string{"http://127.0.0.1:8780/rpc", "http://[::1]:8780/rpc", "http://localhost:8780/rpc"} {
		if err := validateRPC(raw); err != nil {
			t.Fatal(err)
		}
	}
	base := func() *http.Request {
		r := httptest.NewRequest("POST", "http://127.0.0.1:8800/api/command", nil)
		r.RemoteAddr = "127.0.0.1:12345"
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("X-Leeroy-Command", "1")
		return r
	}
	if !commandRequestAllowed(base()) {
		t.Fatal("native local caller rejected")
	}
	for _, mutate := range []func(*http.Request){
		func(r *http.Request) { r.Header.Set("Origin", "https://hostile.example") },
		func(r *http.Request) { r.Host = "rebind.example:8800" },
		func(r *http.Request) { r.RemoteAddr = "192.168.1.2:12345" },
		func(r *http.Request) { r.Header.Set("Sec-Fetch-Site", "cross-site") },
		func(r *http.Request) { r.Header.Del("X-Leeroy-Command") },
		func(r *http.Request) { r.Header.Set("Content-Type", "text/plain") },
	} {
		r := base()
		mutate(r)
		if commandRequestAllowed(r) {
			t.Fatalf("unsafe request accepted: %+v", r)
		}
	}
	v, _ := commandTestServer(t, NewStore())
	if w := commandPOST(v, `{"characters":["A"],"action":"stop"}`); w.Code != 403 {
		t.Fatal("controls enabled without --rpc")
	}
}

func TestLuaTextCannotBecomeCode(t *testing.T) {
	e := script.NewEngine(func(string, ...any) {}, nil)
	defer e.Close()
	for _, text := range []string{"hello", "\nfirst line\nsecond line", `]]); error("injected") --`, "]==] ]=] ]]", "a quote \" and backslash \\ · 火球术"} {
		got, err := e.Eval("return " + luaString(text))
		if err != nil || got != text {
			t.Fatalf("text roundtrip %q: %v %v", text, got, err)
		}
	}
	code, err := commandCode(commandInput{Action: "say", Channel: "party", Text: `]]); error("injected") --`})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = e.Eval(`chat={party=function(text) return text end}`); err != nil {
		t.Fatal(err)
	}
	if _, err = e.Eval(code); err != nil {
		t.Fatal(err)
	}
}

func TestTaskControlsUseTheRealLuaScheduler(t *testing.T) {
	e := script.NewEngine(func(string, ...any) {}, nil)
	defer e.Close()
	if _, err := e.Eval(`task.spawn("command-center-check", function() wait(60) end)`); err != nil {
		t.Fatal(err)
	}
	e.CallTick()
	assertState := func(want string) {
		t.Helper()
		got, err := e.Eval(`return task.list()[1].state`)
		if err != nil || got != want {
			t.Fatalf("want %s, got %v (%v)", want, got, err)
		}
	}
	assertState("waiting")
	for _, action := range []string{"pause", "resume"} {
		code, err := commandCode(commandInput{Action: action})
		if err != nil {
			t.Fatal(err)
		}
		if _, err = e.Eval(code); err != nil {
			t.Fatal(err)
		}
		if action == "pause" {
			assertState("paused")
		} else {
			assertState("waiting")
		}
	}
	if _, err := e.Eval(`move={stop=function() return "move" end}; combat={stop=function() return "combat" end}; spells={stop_casting=function() return "cast" end,stop_auto_repeat=function() return "repeat" end}; on_tick=function() end`); err != nil {
		t.Fatal(err)
	}
	code, _ := commandCode(commandInput{Action: "stop"})
	if _, err := e.Eval(code); err != nil {
		t.Fatal(err)
	}
	assertState("stopped")
	if got, err := e.Eval(`return on_tick == nil`); err != nil || got != true {
		t.Fatal("on_tick kept running")
	}
}

func TestScreenshotFeedServesOnlyImagesWithinFolder(t *testing.T) {
	v, c := commandTestServer(t, NewStore())
	c.shotsDir = t.TempDir()
	var b bytes.Buffer
	png.Encode(&b, image.NewRGBA(image.Rect(0, 0, 2, 2)))
	os.WriteFile(filepath.Join(c.shotsDir, "wow.png"), b.Bytes(), 0o600)
	os.WriteFile(filepath.Join(c.shotsDir, "notes.txt"), []byte("private"), 0o600)
	os.WriteFile(filepath.Join(c.shotsDir, "bad.png"), []byte("<!doctype html><script>alert(1)</script>"), 0o600)
	w := httptest.NewRecorder()
	v.ServeHTTP(w, httptest.NewRequest("GET", "/api/screenshots", nil))
	if !strings.Contains(w.Body.String(), "wow.png") || strings.Contains(w.Body.String(), "notes.txt") {
		t.Fatalf("bad listing: %s", w.Body.String())
	}
	w = httptest.NewRecorder()
	v.ServeHTTP(w, httptest.NewRequest("GET", "/api/screenshots/file/wow.png", nil))
	if w.Code != 200 || w.Header().Get("Content-Type") != "image/png" || !bytes.Equal(w.Body.Bytes(), b.Bytes()) {
		t.Fatal("image not served")
	}
	w = httptest.NewRecorder()
	v.ServeHTTP(w, httptest.NewRequest("GET", "/api/screenshots/file/bad.png", nil))
	if w.Code != 415 {
		t.Fatal("HTML served as image")
	}
	for _, name := range []string{"../private.png", `..\private.png`, "C:private.png", "notes.txt"} {
		if _, err := c.screenshotPath(name); err == nil {
			t.Fatalf("path escaped: %s", name)
		}
	}
	outside := filepath.Join(t.TempDir(), "private.png")
	os.WriteFile(outside, b.Bytes(), 0o600)
	if err := os.Symlink(outside, filepath.Join(c.shotsDir, "linked.png")); err == nil {
		if _, err := c.screenshotPath("linked.png"); err == nil {
			t.Fatal("external symlink served")
		}
	}
}

func TestSDKUnavailableKeepsRecordingsAndPage(t *testing.T) {
	s := storeOf(t, `{"char":"A","t":1000,"type":"state","data":{"map":0,"health":{"current":50,"max":100}}}`)
	v, c := commandTestServer(t, s)
	c.rpcURL = "http://127.0.0.1:1/rpc"
	w := httptest.NewRecorder()
	v.ServeHTTP(w, httptest.NewRequest("GET", "/api/command/state", nil))
	if w.Code != 200 || !strings.Contains(w.Body.String(), `"connected":false`) || !strings.Contains(w.Body.String(), `"char":"A"`) {
		t.Fatalf("recordings lost offline: %s", w.Body.String())
	}
	w = httptest.NewRecorder()
	v.ServeHTTP(w, httptest.NewRequest("GET", "/command", nil))
	if w.Code != 200 || !strings.Contains(w.Body.String(), "Live map / replay") {
		t.Fatal("command page failed")
	}
	_, err := c.call(context.Background(), "sessions.list", map[string]any{})
	if err == nil {
		t.Fatal("unavailable SDK reported as connected")
	}
}

func TestActivityFeedKeepsCombatAndFiltersAPISeparately(t *testing.T) {
	s := storeOf(t, `{"char":"A","t":1000,"type":"api","data":{"method":"api.call","params":"me.status"}}
{"char":"B","t":1100,"type":"damage","data":{"amount":7}}
{"char":"A","t":1200,"type":"script_error","data":{"error":"failed"}}`)
	v, _ := commandTestServer(t, s)
	for _, tc := range []struct {
		query  string
		want   []string
		absent []string
	}{
		{"kind=activity", []string{"damage", "script_error"}, []string{"api.call"}},
		{"char=A&kind=api,script_error", []string{"api.call", "script_error"}, []string{"damage"}},
		{"char=B&kind=damage", []string{"damage"}, []string{"api.call", "script_error"}},
	} {
		w := httptest.NewRecorder()
		v.ServeHTTP(w, httptest.NewRequest("GET", "/api/command/events?"+tc.query, nil))
		for _, text := range tc.want {
			if !strings.Contains(w.Body.String(), text) {
				t.Fatalf("missing %s in %s", text, w.Body.String())
			}
		}
		for _, text := range tc.absent {
			if strings.Contains(w.Body.String(), text) {
				t.Fatalf("unexpected %s in %s", text, w.Body.String())
			}
		}
	}
}

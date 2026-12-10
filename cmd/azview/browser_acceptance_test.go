package main

// Opt-in browser fixture. This uses real templates, routes, map data and Lua
// scheduling, with explicit fixture sessions instead of an AzerothCore server.
// It never touches the two local game characters or their recordings.
import (
	"context"
	"encoding/json"
	"image"
	"image/color"
	"image/png"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/script"
)

func TestBrowserAcceptanceFixture(t *testing.T) {
	addr := os.Getenv("AZVIEW_ACCEPTANCE_ADDR")
	if addr == "" {
		t.Skip("set AZVIEW_ACCEPTANCE_ADDR=127.0.0.1:8802 for the isolated browser fixture")
	}
	host, _, err := net.SplitHostPort(addr)
	if err != nil || !localHost(host) {
		t.Fatal("fixture requires a loopback listen address")
	}
	dir, err := filepath.Abs(os.Getenv("AZVIEW_ACCEPTANCE_DIR"))
	if err != nil {
		t.Fatal(err)
	}
	if err = os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	stopFile := filepath.Join(dir, "stop")
	_ = os.Remove(stopFile)
	s := NewStore()
	start := float64(time.Now().Add(-30 * time.Second).UnixMilli())
	s.Start = start
	engines := map[string]*script.Engine{}
	for i, name := range []string{"Fixturewar", "Fixturemage"} {
		i, name := i, name
		e := script.NewEngine(func(string, ...any) {}, nil)
		defer e.Close()
		engines[name] = e
		state := map[string]any{"name": name, "class": []string{"warrior", "mage"}[i], "race": "human", "level": 1, "alive": true, "health": map[string]any{"current": 100 - i*10, "max": 100}, "power": map[string]any{"current": 80, "max": 100}, "position": map[string]any{"map": 0, "x": -8949 + i*10, "y": -132, "z": 83}, "location": map[string]any{"zone": "Elwynn Forest", "area": "Northshire — fixture"}, "quests": []any{}, "gear": map[string]any{"score": 52}, "last_minute": map[string]any{"damage": 13 + i*11}}
		e.Func("me.status", "() → any", "fixture state", func() any {
			out := map[string]any{}
			for k, v := range state {
				out[k] = v
			}
			out["tasks"] = e.TasksHeld()
			return out
		})
		e.Func("items.list", "() → any", "fixture items", func() any { return []any{map[string]any{"name": "Fixture training item", "entry": 1}} })
		if _, err = e.Eval(`task.spawn("fixture-wait",function() wait(3600) end)`); err != nil {
			t.Fatal(err)
		}
		e.CallTick()
		for sec := 0; sec <= 25; sec++ {
			s.add(Ev{"char": name, "t": start + float64(sec*1000), "type": "state", "map": float64(0), "x": float64(-8949 + i*10 + sec/5), "y": float64(-132), "alive": true, "health": map[string]any{"current": float64(100 - i*10), "max": float64(100)}, "level": float64(1), "group": float64(7)})
		}
		s.add(Ev{"char": name, "t": start, "type": "login", "class": []string{"warrior", "mage"}[i]})
		s.add(Ev{"char": name, "t": start + 20000, "type": "damage", "src": map[string]any{"name": name, "player": true}, "dst": map[string]any{"name": "Fixture wolf"}, "amount": float64(13 + i*11)})
		s.add(Ev{"char": name, "t": start + 22000, "type": "chat", "kind": "party", "self": true, "from": name, "text": "Browser acceptance fixture — no game server used."})
		s.add(Ev{"char": name, "t": start + 24000, "type": "say", "text": "Fixture transcript: testing the local command center."})
	}
	rpc := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var in struct {
			Method string
			Params struct {
				Char string
				Fn   string
				Args []any
				Code string
			}
		}
		if err := json.NewDecoder(r.Body).Decode(&in); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		var result any
		var err error
		switch in.Method {
		case "sessions.list":
			result = []liveCharacter{{Char: "Fixturewar", Status: "in_world"}, {Char: "Fixturemage", Status: "in_world"}}
		case "api.call":
			if e := engines[in.Params.Char]; e != nil {
				result, err = e.Call(in.Params.Fn, in.Params.Args)
			} else {
				http.Error(w, "unknown fixture character", 400)
				return
			}
		case "script.eval":
			if e := engines[in.Params.Char]; e != nil {
				var value any
				value, err = e.Eval(in.Params.Code)
				result = map[string]any{"result": value}
			} else {
				http.Error(w, "unknown fixture character", 400)
				return
			}
		default:
			http.Error(w, "unsupported fixture method", 400)
			return
		}
		if err != nil {
			writeJSON(w, map[string]any{"error": map[string]any{"message": err.Error()}})
		} else {
			writeJSON(w, map[string]any{"result": result})
		}
	}))
	defer rpc.Close()
	v := newServer(s, "BROWSER TEST FIXTURE")
	v.command.rpcURL = rpc.URL + "/rpc"
	v.command.logPath = filepath.Join(dir, "commands.jsonl")
	v.command.shotsDir = filepath.Join(dir, "screenshots")
	if err = os.MkdirAll(v.command.shotsDir, 0o755); err != nil {
		t.Fatal(err)
	}
	img := image.NewRGBA(image.Rect(0, 0, 640, 360))
	for y := 0; y < 360; y++ {
		for x := 0; x < 640; x++ {
			img.SetRGBA(x, y, color.RGBA{uint8(25 + x/8), uint8(35 + y/4), 70, 255})
		}
	}
	f, err := os.Create(filepath.Join(v.command.shotsDir, "TEST-FIXTURE-image.png"))
	if err != nil {
		t.Fatal(err)
	}
	err = png.Encode(f, img)
	f.Close()
	if err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("tcp", addr)
	if err != nil {
		t.Fatal(err)
	}
	srv := &http.Server{Handler: v, ReadHeaderTimeout: 5 * time.Second}
	defer srv.Close()
	go srv.Serve(listener)
	meta, _ := json.Marshal(map[string]any{"url": "http://" + addr + "/command", "stop_file": stopFile, "fixture": true})
	if err = os.WriteFile(filepath.Join(dir, "ready.json"), meta, 0o600); err != nil {
		t.Fatal(err)
	}
	t.Logf("Isolated fixture ready at http://%s/command; create %s to finish", addr, stopFile)
	deadline := time.NewTimer(15 * time.Minute)
	defer deadline.Stop()
	tick := time.NewTicker(200 * time.Millisecond)
	defer tick.Stop()
	for {
		select {
		case <-deadline.C:
			t.Fatal("browser fixture expired")
		case <-tick.C:
			if _, err := os.Stat(stopFile); err == nil {
				ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
				defer cancel()
				_ = srv.Shutdown(ctx)
				return
			}
		}
	}
}

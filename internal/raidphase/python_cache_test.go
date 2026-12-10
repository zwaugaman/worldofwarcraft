package raidphase

import (
	"context"
	"encoding/json"
	"os"
	"strings"
	"testing"

	"github.com/pthm/leeroy/azsdk/script"
)

type pythonCacheFixture struct {
	Owner       string
	Control     string
	Driver      string
	StartSuffix string `json:"start_suffix"`
	Sample      string
	StopSuffix  string `json:"stop_suffix"`
}

func TestProductionPythonCachedLua(t *testing.T) {
	raw, err := os.ReadFile("testdata/python-lua-cache.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture pythonCacheFixture
	if err := json.Unmarshal(raw, &fixture); err != nil {
		t.Fatal(err)
	}
	// Python's text-mode source read normalizes CRLF on Windows. The fixture is
	// also checked against newly generated production Python requests in unittest.
	if fixture.Control != strings.ReplaceAll(preparationHelper(t), "\r\n", "\n") {
		t.Fatal("fixture no longer uses the current production ownership helper")
	}
	prefix := "local control=(function()\n" + fixture.Control + "\nend)(); "
	start, stop := prefix+fixture.StartSuffix, prefix+fixture.StopSuffix
	for _, mode := range []string{"complete", "lost_start_reply", "partial_start", "missing_cache", "wrong_version", "foreign_cache", "foreign_claim", "late_start", "python_to_go", "go_to_python"} {
		t.Run(mode, func(t *testing.T) {
			e := preparationEngine(t)
			assert := func(code string) {
				t.Helper()
				if _, err := e.Eval(code); err != nil {
					t.Fatal(err)
				}
			}
			if mode == "late_start" {
				assert(stop)
				if _, err := e.Eval(start); err == nil || !strings.Contains(err.Error(), "already ended") {
					t.Fatal("late start accepted", err)
				}
				assert(`assert(raid_prepare_claim==nil and raid_prepare_go_control==nil)`)
				return
			}
			if mode == "foreign_claim" {
				foreign := strings.ReplaceAll(start, fixture.Owner, "foreign")
				assert(foreign)
				if _, err := e.Eval(start); err == nil || !strings.Contains(err.Error(), "already owned") {
					t.Fatal("foreign start accepted", err)
				}
				assert(stop)
				assert(`assert(raid_prepare_claim.owner=="foreign" and raid_prepare_go_control.owner=="foreign");assert(not raid_prepare_last_cleanup)`)
				return
			}
			b, err := NewLuaBackend(fixture.Control, map[string]LuaActor{"Actor": {Driver: fixture.Driver}}, engineEvaluator(map[string]*script.Engine{"Actor": e}))
			if err != nil {
				t.Fatal(err)
			}
			if mode == "partial_start" {
				partial := strings.Replace(start, fixture.Driver, `raid_prepare_state={};task.spawn("partial",function() wait(999) end);error("builder failed")`, 1)
				if _, err := e.Eval(partial); err == nil {
					t.Fatal("partial builder succeeded")
				}
			} else if mode == "go_to_python" {
				if _, err := b.Start(context.Background(), "Actor", fixture.Owner); err != nil {
					t.Fatal(err)
				}
			} else {
				assert(start)
			}
			switch mode {
			case "missing_cache":
				assert(`raid_prepare_go_control=nil`)
			case "wrong_version":
				assert(`raid_prepare_go_control.version="changed"`)
			case "foreign_cache":
				assert(`raid_prepare_go_control={owner="foreign",sentinel=true}`)
			}
			if mode == "missing_cache" || mode == "wrong_version" || mode == "foreign_cache" {
				if _, err := e.Eval(fixture.Sample); err == nil || !strings.Contains(err.Error(), "cache unavailable") {
					t.Fatal("changed cache accepted", err)
				}
			} else if mode != "partial_start" && mode != "lost_start_reply" {
				assert(`clock=clock+250`)
				e.CallTick()
				e.CallTick()
				var sample Sample
				if mode == "python_to_go" {
					sample, err = b.Sample(context.Background(), "Actor", fixture.Owner)
				} else {
					value, evalErr := e.Eval(fixture.Sample)
					err = evalErr
					if err == nil {
						encoded, _ := json.Marshal(value)
						err = json.Unmarshal(encoded, &sample)
						if !strings.Contains(string(encoded), "full driver evidence") {
							t.Fatal("full Python driver evidence lost")
						}
					}
				}
				if err != nil || !sample.Owned || !sample.State.Done || sample.State.Owner != fixture.Owner {
					t.Fatal("cached sample failed", sample, err)
				}
			}
			if mode == "python_to_go" {
				if result, err := b.Stop(context.Background(), "Actor", fixture.Owner); err != nil || !result.Stopped {
					t.Fatal(result, err)
				}
			} else {
				assert(stop)
			}
			assert(`assert(raid_prepare_claim==nil);for _,v in ipairs(task.list()) do assert(v.state=="stopped" or v.state=="done") end`)
			if mode == "foreign_cache" {
				assert(`assert(raid_prepare_go_control.owner=="foreign" and raid_prepare_go_control.sentinel)`)
			} else {
				assert(`assert(raid_prepare_go_control==nil)`)
			}
		})
	}
}

// Measure just the SDK Lua evaluation path, without a realm, HTTP, scheduler
// ticks or a performance threshold. Both scripts observe the same owned task.
func BenchmarkPythonCachedLuaSampling(b *testing.B) {
	raw, err := os.ReadFile("testdata/python-lua-cache.json")
	if err != nil {
		b.Fatal(err)
	}
	var fixture pythonCacheFixture
	if err := json.Unmarshal(raw, &fixture); err != nil {
		b.Fatal(err)
	}
	prefix := "local control=(function()\n" + fixture.Control + "\nend)(); "
	for _, mode := range []string{"uncached", "cached"} {
		b.Run(mode, func(b *testing.B) {
			e := script.NewEngine(func(string, ...any) {}, nil)
			b.Cleanup(e.Close)
			if _, err := e.Eval(`now=function() return 0 end;simulation_speed=function() return 1 end`); err != nil {
				b.Fatal(err)
			}
			if _, err := e.Eval(prefix + fixture.StartSuffix); err != nil {
				b.Fatal(err)
			}
			code := fixture.Sample
			if mode == "uncached" {
				code = prefix + "return control.sample(" + luaString(fixture.Owner) + ")"
			}
			b.ReportAllocs()
			for b.Loop() {
				if _, err := e.Eval(code); err != nil {
					b.Fatal(err)
				}
			}
		})
	}
}

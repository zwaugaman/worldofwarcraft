package raidphase

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"strings"
	"sync"
	"testing"

	"github.com/pthm/leeroy/azsdk/script"
)

func preparationHelper(t *testing.T) string {
	t.Helper()
	raw, err := os.ReadFile("../../scripts/raid_prepare_control.lua")
	if err != nil {
		t.Fatal(err)
	}
	return string(raw)
}

func preparationEngine(t *testing.T) *script.Engine {
	t.Helper()
	e := script.NewEngine(func(string, ...any) {}, nil)
	t.Cleanup(e.Close)
	if _, err := e.Eval(`clock=0;now=function() return clock end;simulation_speed=function() return 1 end`); err != nil {
		t.Fatal(err)
	}
	return e
}

func engineEvaluator(engines map[string]*script.Engine) Evaluate {
	return func(ctx context.Context, actor, code string) (json.RawMessage, error) {
		if err := context.Cause(ctx); err != nil {
			return nil, err
		}
		e := engines[actor]
		if strings.Contains(code, "return cache.control.sample(") {
			if _, err := e.Eval(`clock=clock+250`); err != nil {
				return nil, err
			}
			e.CallTick()
		}
		value, err := e.Eval(code)
		if err != nil {
			return nil, err
		}
		return json.Marshal(value)
	}
}

const preparingDriver = `raid_prepare_state={done=false,inventory={kept="full driver evidence"}};
task.spawn("prepare",function() for i=1,(raid_prepare_config.waits or 0) do wait(0) end;raid_prepare_state.done=true end)`

func newLuaFixture(t *testing.T, actors map[string]LuaActor) (*LuaBackend, map[string]*script.Engine) {
	t.Helper()
	engines := map[string]*script.Engine{}
	for name := range actors {
		engines[name] = preparationEngine(t)
	}
	b, err := NewLuaBackend(preparationHelper(t), actors, engineEvaluator(engines))
	if err != nil {
		t.Fatal(err)
	}
	return b, engines
}

func TestLuaBackendRunAndPayload(t *testing.T) {
	b, engines := newLuaFixture(t, map[string]LuaActor{
		"Fast": {Driver: preparingDriver},
		"Slow": {Driver: preparingDriver, Config: json.RawMessage(`{"waits":5}`)},
	})
	evaluate := b.evaluate
	var mu sync.Mutex
	var sampleCodes []string
	b.evaluate = func(ctx context.Context, actor, code string) (json.RawMessage, error) {
		if strings.Contains(code, "return cache.control.sample(") {
			mu.Lock()
			sampleCodes = append(sampleCodes, code)
			mu.Unlock()
		}
		return evaluate(ctx, actor, code)
	}
	result, err := Run(context.Background(), b, plan("Fast", "Slow"))
	if err != nil || result.Outcome != "completed" || result.Scheduling.FinalRechecks != 1 {
		t.Fatalf("Lua backend phase: %v %#v", err, result)
	}
	for actor, e := range engines {
		if !strings.Contains(string(result.States[actor].Raw), "full driver evidence") {
			t.Fatal("full driver sample discarded", result.States[actor])
		}
		if _, err := e.Eval(`assert(raid_prepare_go_control==nil and raid_prepare_claim==nil and raid_prepare_retired["phase-owner"])`); err != nil {
			t.Fatal(actor, err)
		}
	}
	for _, code := range sampleCodes {
		if strings.Contains(code, b.control) || len(code)*4 >= len(b.helper()) {
			t.Fatalf("sample unnecessarily resends helper: %d vs %d bytes", len(code), len(b.helper()))
		}
	}
	t.Logf("cached sample: %d bytes; previous helper prefix alone: %d bytes; %d samples", len(sampleCodes[0]), len(b.helper()), len(sampleCodes))
}

func TestLuaBackendSharedProfilePayload(t *testing.T) {
	for _, count := range []int{10, 40} {
		t.Run(fmt.Sprint(count), func(t *testing.T) {
			actors := make(map[string]LuaActor, count)
			names := make([]string, count)
			for i := range count {
				names[i] = fmt.Sprintf("Actor%02d", i)
				config := json.RawMessage(`{}`)
				if i == count-1 {
					config = json.RawMessage(`{"waits":5}`)
				}
				actors[names[i]] = LuaActor{Driver: preparingDriver, Config: config}
			}
			b, _ := newLuaFixture(t, actors)
			evaluate := b.evaluate
			var mu sync.Mutex
			var candidateBytes, previousBytes int
			b.evaluate = func(ctx context.Context, actor, code string) (json.RawMessage, error) {
				// Compare script bytes at the evaluator boundary. The baseline is
				// Python's uncached helper protocol with these same Lua fixtures.
				var previous string
				switch {
				case strings.Contains(code, "local result=control.start("):
					a := b.actors[actor]
					previous = b.helper() + "return control.start(\"phase-owner\"," + a.config + ",function()\n" + a.driver + "\nend)"
				case strings.Contains(code, "return cache.control.sample("):
					previous = b.helper() + `return control.sample("phase-owner")`
				default:
					previous = b.helper() + `return control.stop("phase-owner")`
				}
				mu.Lock()
				candidateBytes += len(code)
				previousBytes += len(previous)
				mu.Unlock()
				return evaluate(ctx, actor, code)
			}
			result, err := Run(context.Background(), b, plan(names...))
			if err != nil || result.Scheduling.Calls["start"] != count || result.Scheduling.Calls["sample"] != 2*count+4 || result.Scheduling.Calls["stop"] != count || candidateBytes >= previousBytes {
				t.Fatalf("shared Lua profile: %v %#v; bytes %d/%d", err, result.Scheduling, candidateBytes, previousBytes)
			}
			t.Logf("actors=%d calls=%d candidate_script_bytes=%d previous_script_bytes=%d reduction=%.2f%%", count, 4*count+4, candidateBytes, previousBytes, 100*(1-float64(candidateBytes)/float64(previousBytes)))
		})
	}
}

func TestLuaBackendFailureCleanup(t *testing.T) {
	for _, mode := range []string{"lost_start_reply", "partial_start", "missing_cache", "wrong_version", "foreign_cache"} {
		t.Run(mode, func(t *testing.T) {
			driver := preparingDriver
			if mode == "partial_start" {
				driver = `raid_prepare_state={};task.spawn("partial",function() wait(999) end);error("builder failed")`
			}
			b, engines := newLuaFixture(t, map[string]LuaActor{"Actor": {Driver: driver}})
			e := engines["Actor"]
			evaluate := b.evaluate
			b.evaluate = func(ctx context.Context, actor, code string) (json.RawMessage, error) {
				raw, err := evaluate(ctx, actor, code)
				if err == nil && strings.Contains(code, "local result=control.start(") {
					if mode == "lost_start_reply" {
						return nil, errors.New("reply lost after actual Lua start")
					}
					mutation := map[string]string{
						"missing_cache": `raid_prepare_go_control=nil`,
						"wrong_version": `raid_prepare_go_control.version="foreign-version"`,
						"foreign_cache": `raid_prepare_go_control={owner="foreign",sentinel=true}`,
					}[mode]
					if mutation != "" {
						_, err = e.Eval(mutation)
					}
				}
				return raw, err
			}
			result, err := Run(context.Background(), b, plan("Actor"))
			if err == nil || len(result.CleanupErrors) != 0 || len(result.RemoteTaskIDs["Actor"]) != 1 {
				t.Fatalf("lost failure or task cleanup: %v %#v", err, result)
			}
			assertion := `assert(raid_prepare_claim==nil and raid_prepare_retired["phase-owner"]);for _,v in ipairs(task.list()) do assert(v.state=="stopped" or v.state=="done") end`
			if mode == "foreign_cache" {
				assertion += `;assert(raid_prepare_go_control.owner=="foreign" and raid_prepare_go_control.sentinel)`
			} else {
				assertion += `;assert(raid_prepare_go_control==nil)`
			}
			if _, err := e.Eval(assertion); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestLuaBackendLateStartAndForeignOwner(t *testing.T) {
	b, engines := newLuaFixture(t, map[string]LuaActor{"Actor": {Driver: preparingDriver}})
	ctx := context.Background()
	if stopped, err := b.Stop(ctx, "Actor", "retired"); err != nil || !stopped.Stopped {
		t.Fatal(stopped, err)
	}
	if _, err := b.Start(ctx, "Actor", "retired"); err == nil || !strings.Contains(err.Error(), "already ended") {
		t.Fatal("accepted a queued late start", err)
	}
	if _, err := b.Start(ctx, "Actor", "original"); err != nil {
		t.Fatal(err)
	}
	if _, err := b.Start(ctx, "Actor", "intruder"); err == nil {
		t.Fatal("foreign start accepted")
	}
	if stopped, err := b.Stop(ctx, "Actor", "intruder"); err != nil || stopped.Stopped {
		t.Fatal("foreign stop accepted", stopped, err)
	}
	if _, err := engines["Actor"].Eval(`assert(raid_prepare_claim.owner=="original" and raid_prepare_go_control.owner=="original")`); err != nil {
		t.Fatal(err)
	}
	if stopped, err := b.Stop(ctx, "Actor", "original"); err != nil || !stopped.Stopped {
		t.Fatal(stopped, err)
	}
}

func TestLuaBackendConfigAndRouting(t *testing.T) {
	const text = "é雪\x00\n\"\\123');injected=true;--"
	config, _ := json.Marshal(map[string]any{"text": text, "nested": []any{true, nil, map[string]any{"quote\"": 2.5}}})
	b, engines := newLuaFixture(t, map[string]LuaActor{"Actor": {Driver: preparingDriver, Config: config}})
	// Constructor captures config bytes rather than retaining the caller's slice.
	for i := range config {
		config[i] = ' '
	}
	ctx := context.Background()
	if _, err := b.Start(ctx, "Actor", text); err != nil {
		t.Fatal(err)
	}
	value, err := engines["Actor"].Eval(`assert(injected==nil and raid_prepare_config.nested[1]==true and raid_prepare_config.nested[3]['quote"']==2.5);return raid_prepare_config.text`)
	if err != nil || value != text {
		t.Fatal("Lua string/config did not round-trip", value, err)
	}
	if stopped, err := b.Stop(ctx, "Actor", text); err != nil || !stopped.Stopped || stopped.Owner != text {
		t.Fatal(stopped, err)
	}
	b.evaluate = func(context.Context, string, string) (json.RawMessage, error) {
		t.Fatal("unexpected evaluation")
		return nil, nil
	}
	for _, action := range []func(context.Context, string, string) error{
		func(c context.Context, a, o string) error { _, err := b.Start(c, a, o); return err },
		func(c context.Context, a, o string) error { _, err := b.Sample(c, a, o); return err },
		func(c context.Context, a, o string) error { _, err := b.Stop(c, a, o); return err },
	} {
		cancelled, cancel := context.WithCancel(ctx)
		cancel()
		if action(ctx, "Unknown", "owner") == nil || action(ctx, "Actor", "") == nil || !errors.Is(action(cancelled, "Actor", "owner"), context.Canceled) {
			t.Fatal("routing, owner or cancellation check omitted")
		}
	}
}

func TestLuaBackendRejectsInvalidConfigAndReply(t *testing.T) {
	for _, config := range []string{`[]`, `null`, `{"n":1e400}`, `{} {}`, `"string"`} {
		if _, err := NewLuaBackend(preparationHelper(t), map[string]LuaActor{"Actor": {Driver: preparingDriver, Config: json.RawMessage(config)}}, func(context.Context, string, string) (json.RawMessage, error) { return nil, nil }); err == nil {
			t.Fatal("accepted invalid config", config)
		}
	}
	b, _ := newLuaFixture(t, map[string]LuaActor{"Actor": {Driver: preparingDriver}})
	for _, reply := range []string{`null`, `[]`, `{} {}`, `{"task_id":"wrong"}`} {
		b.evaluate = func(context.Context, string, string) (json.RawMessage, error) { return json.RawMessage(reply), nil }
		if _, err := b.Start(context.Background(), "Actor", "owner"); err == nil {
			t.Fatal("accepted invalid start reply", reply)
		}
	}
}

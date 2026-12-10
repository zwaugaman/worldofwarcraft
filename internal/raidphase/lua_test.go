package raidphase

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"strings"
	"testing"

	"github.com/pthm/leeroy/azsdk/script"
)

// Test the unchanged production claim/start/sample/retire helper with real Lua
// engines. No Bot, transport listener, background tick loop or realm is created.
func TestProductionLuaControl(t *testing.T) {
	raw, err := os.ReadFile("../../scripts/raid_prepare_control.lua")
	if err != nil {
		t.Fatal(err)
	}
	prefix := "local control=(function()\n" + string(raw) + "\nend)(); "
	engines := map[string]*script.Engine{}
	newEngine := func(t *testing.T) *script.Engine {
		e := script.NewEngine(func(string, ...any) {}, nil)
		t.Cleanup(e.Close)
		if _, err := e.Eval(`clock=0;now=function() return clock end;simulation_speed=function() return 1 end`); err != nil {
			t.Fatal(err)
		}
		return e
	}
	for _, name := range []string{"Fast", "Slow"} {
		engines[name] = newEngine(t)
	}
	decode := func(actor, code string, target any) error {
		value, err := engines[actor].Eval(prefix + code)
		if err != nil {
			return err
		}
		data, err := json.Marshal(value)
		if err != nil {
			return err
		}
		return json.Unmarshal(data, target)
	}
	f := functions{
		start: func(_ context.Context, actor, owner string) (Start, error) {
			waits := ""
			if actor == "Slow" {
				waits = "wait(0);wait(0);"
			}
			code := fmt.Sprintf(`return control.start(%q,{},function() raid_prepare_state={done=false};task.spawn("owned prepare",function() %s raid_prepare_state.done=true end) end)`, owner, waits)
			var value Start
			err := decode(actor, code, &value)
			return value, err
		},
		sample: func(_ context.Context, actor, owner string) (Sample, error) {
			e := engines[actor]
			if _, err := e.Eval(`clock=clock+250`); err != nil {
				return Sample{}, err
			}
			e.CallTick()
			var value Sample
			err := decode(actor, fmt.Sprintf(`return control.sample(%q)`, owner), &value)
			return value, err
		},
		stop: func(_ context.Context, actor, owner string) (Stop, error) {
			var value Stop
			err := decode(actor, fmt.Sprintf(`return control.stop(%q)`, owner), &value)
			return value, err
		},
	}
	result, err := Run(context.Background(), f, plan("Fast", "Slow"))
	if err != nil || result.Outcome != "completed" || result.Scheduling.FinalRechecks != 1 {
		t.Fatalf("real Lua control failed: %v %#v", err, result)
	}
	for actor, e := range engines {
		if _, err := e.Eval(`assert(raid_prepare_claim==nil);for _,task in ipairs(task.list()) do assert(task.state=="done" or task.state=="stopped") end`); err != nil {
			t.Fatal(actor, err)
		}
		// Retirement is part of the actual helper contract, not a fake backend.
		var value Start
		err := decode(actor, `return control.start("phase-owner",{},function() error("late start executed") end)`, &value)
		if err == nil || !strings.Contains(err.Error(), "already ended") {
			t.Fatal("retired token accepted a late start", err)
		}
	}
	t.Run("foreign_task_is_preserved", func(t *testing.T) {
		e := newEngine(t)
		engines["Foreign"] = e
		if _, err := e.Eval(`task.spawn("foreign",function() wait(999) end)`); err != nil {
			t.Fatal(err)
		}
		result, err := Run(context.Background(), f, plan("Foreign"))
		if err == nil || len(result.CleanupErrors) != 0 || result.Scheduling.Calls["stop"] != 1 {
			t.Fatalf("foreign work was not protected: %v %#v", err, result)
		}
		if _, err := e.Eval(`local tasks=task.list();assert(#tasks==1 and tasks[1].name=="foreign" and tasks[1].state=="new");assert(raid_prepare_retired["phase-owner"])`); err != nil {
			t.Fatal(err)
		}
	})
	t.Run("lost_start_reply_still_retires_real_lua_claim", func(t *testing.T) {
		e := newEngine(t)
		engines["Lost"] = e
		lost := f
		lost.start = func(ctx context.Context, actor, owner string) (Start, error) {
			_, err := f.start(ctx, actor, owner)
			if err != nil {
				return Start{}, err
			}
			return Start{}, fmt.Errorf("start reply lost after evaluation")
		}
		result, err := Run(context.Background(), lost, plan("Lost"))
		if err == nil || len(result.CleanupErrors) != 0 || len(result.RemoteTaskIDs["Lost"]) != 1 {
			t.Fatalf("lost real Lua task: %v %#v", err, result)
		}
		if _, err := e.Eval(`assert(raid_prepare_claim==nil and raid_prepare_retired["phase-owner"]);for _,task in ipairs(task.list()) do assert(task.state=="stopped") end`); err != nil {
			t.Fatal(err)
		}
	})
}

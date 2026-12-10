package script

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Exercise the actual wrapper with the SDK scheduler. No session/game API is
// registered: the fixture only creates local Lua tasks that wait.
func preparationControl(t *testing.T) (*Engine, string) {
	t.Helper()
	data, err := os.ReadFile(filepath.Join("..", "..", "scripts", "raid_prepare_control.lua"))
	if err != nil {
		t.Fatal(err)
	}
	e := NewEngine(nolog, nil)
	t.Cleanup(e.Close)
	return e, "local control=(function()\n" + string(data) + "\nend)(); "
}

func evalPreparation(t *testing.T, e *Engine, code string) any {
	t.Helper()
	got, err := e.Eval(code)
	if err != nil {
		t.Fatal(err)
	}
	return got
}

const preparationFixture = `function()
    starts=(starts or 0)+1
    raid_prepare_state={done=false}
    task.spawn("raid_prepare",function() wait(1000) end)
end`

func TestRaidPreparationLostStartReplyKeepsExactRemoteTask(t *testing.T) {
	e, prefix := preparationControl(t)
	// Discard the return, as when an RPC executes but its response is lost.
	evalPreparation(t, e, prefix+`return control.start("phase-a",{},`+preparationFixture+`)`)
	e.CallTick()
	evalPreparation(t, e, `unrelated=task.spawn("unrelated",function() wait(1000) end)`)
	got := evalPreparation(t, e, prefix+`return control.stop("phase-a")`).(map[string]any)
	if got["stopped"] != true || got["owner"] != "phase-a" {
		t.Fatalf("lost-reply cleanup: %#v", got)
	}
	states := evalPreparation(t, e, `local states={} for _,t in ipairs(task.list()) do states[t.name]=t.state end return states`).(map[string]any)
	if states["raid_prepare"] != "stopped" || states["unrelated"] != "new" {
		t.Fatalf("cleanup affected another task: %#v", states)
	}
}

func TestRaidPreparationStaleOwnerCannotStopReusedTaskID(t *testing.T) {
	// A replacement engine starts its task IDs at 1 again, but has a new claim.
	e, prefix := preparationControl(t)
	start := evalPreparation(t, e, prefix+`return control.start("new-phase",{},`+preparationFixture+`)`).(map[string]any)
	if start["task_id"] != float64(1) {
		t.Fatalf("fixture did not reuse first task ID: %#v", start)
	}
	stop := evalPreparation(t, e, prefix+`return control.stop("old-phase")`).(map[string]any)
	if stop["stopped"] != false || stop["reason"] != "ownership_changed" {
		t.Fatalf("stale owner accepted: %#v", stop)
	}
	if got := evalPreparation(t, e, `return task.list()[1].state`); got != "new" {
		t.Fatalf("stale cleanup changed replacement task: %#v", got)
	}
}

func TestRaidPreparationBuilderFailureRetainsSpawnForCleanup(t *testing.T) {
	e, prefix := preparationControl(t)
	code := prefix + `return control.start("phase-a",{},function()
        raid_prepare_state={done=false}
        task.spawn("raid_prepare",function() wait(1000) end)
        error("builder failed after spawn")
    end)`
	if _, err := e.Eval(code); err == nil || !strings.Contains(err.Error(), "builder failed after spawn") {
		t.Fatalf("missing builder failure: %v", err)
	}
	if _, err := e.Eval(prefix + `return control.start("phase-a",{},` + preparationFixture + `)`); err == nil {
		t.Fatal("failed builder was treated as a successful idempotent start")
	}
	evalPreparation(t, e, prefix+`return control.stop("phase-a")`)
	if got := evalPreparation(t, e, `return task.list()[1].state`); got != "stopped" {
		t.Fatalf("failed builder leaked a task: %#v", got)
	}
}

func TestRaidPreparationRefusesExistingForeignTaskBeforeClaim(t *testing.T) {
	e, prefix := preparationControl(t)
	evalPreparation(t, e, `task.spawn("foreign",function() wait(1000) end)`)
	if _, err := e.Eval(prefix + `return control.start("phase-a",{},` + preparationFixture + `)`); err == nil {
		t.Fatal("preparation accepted an actor with an active task")
	}
	evalPreparation(t, e, prefix+`return control.stop("phase-a")`)
	if got := evalPreparation(t, e, `return raid_prepare_claim==nil and task.list()[1].state=="new"`); got != true {
		t.Fatalf("refused start or its cleanup touched the foreign task: %#v", got)
	}
}

func TestRaidPreparationRetriesDoNotDuplicateActionsOrTouchNewOwner(t *testing.T) {
	e, prefix := preparationControl(t)
	first := evalPreparation(t, e, prefix+`return control.start("phase-a",{},`+preparationFixture+`)`).(map[string]any)
	retry := evalPreparation(t, e, prefix+`return control.start("phase-a",{},`+preparationFixture+`)`).(map[string]any)
	if first["task_id"] != retry["task_id"] || evalPreparation(t, e, `return starts`) != float64(1) {
		t.Fatalf("retry duplicated preparation: first=%#v retry=%#v", first, retry)
	}
	evalPreparation(t, e, prefix+`return control.stop("phase-a")`)
	evalPreparation(t, e, prefix+`return control.start("phase-b",{},`+preparationFixture+`)`)
	// The old completed cleanup receipt may be replayed, without any stop on B.
	got := evalPreparation(t, e, prefix+`return control.stop("phase-a")`).(map[string]any)
	if got["stopped"] != true || evalPreparation(t, e, `return task.list()[2].state`) != "new" {
		t.Fatalf("replayed stop interfered with the new owner: %#v", got)
	}
}

func TestRaidPreparationSampleCannotCompleteFromAnotherOwnersState(t *testing.T) {
	e, prefix := preparationControl(t)
	evalPreparation(t, e, prefix+`return control.start("phase-a",{},`+preparationFixture+`)`)
	got := evalPreparation(t, e, prefix+`return control.sample("phase-b")`).(map[string]any)
	if got["owned"] != false || got["state"] != nil {
		t.Fatalf("foreign state leaked into completion: %#v", got)
	}
	evalPreparation(t, e, `raid_prepare_state={owner="phase-b",done=true}`)
	if _, err := e.Eval(prefix + `return control.sample("phase-a")`); err == nil {
		t.Fatal("stale done state completed another owner's phase")
	}
}

func TestRaidPreparationWrapperRunsTheUnmodifiedDriver(t *testing.T) {
	e, prefix := preparationControl(t)
	driver, err := os.ReadFile(filepath.Join("..", "..", "scripts", "raid_prepare.lua"))
	if err != nil {
		t.Fatal(err)
	}
	// Even an empty buff phase must observe the production driver's living/idle
	// precondition. Keep the driver intact and supply that typed game API fixture.
	evalPreparation(t, e, `me={alive=function() return true end, in_combat=function() return false end}`)
	start := evalPreparation(t, e, prefix+`return control.start("phase-a",{phase="buffs",buffs={}},function()`+
		string(driver)+"\nend)").(map[string]any)
	e.CallTick()
	sample := evalPreparation(t, e, prefix+`return control.sample("phase-a")`).(map[string]any)
	state := sample["state"].(map[string]any)
	if sample["owned"] != true || state["owner"] != "phase-a" || state["done"] != true || state["error"] != nil {
		t.Fatalf("production driver did not finish under its claim: %#v", sample)
	}
	if sample["now_ms"].(float64) < start["started_ms"].(float64) || sample["simulation_speed"] != start["simulation_speed"] {
		t.Fatalf("clock provenance changed: start=%#v sample=%#v", start, sample)
	}
}

func TestRaidPreparationCancellationRetiresAQueuedStart(t *testing.T) {
	e, prefix := preparationControl(t)
	stop := evalPreparation(t, e, prefix+`return control.stop("late-phase")`).(map[string]any)
	if stop["stopped"] != true || stop["cancelled_before_start"] != true {
		t.Fatalf("queued start was not cancelled: %#v", stop)
	}
	if _, err := e.Eval(prefix + `return control.start("late-phase",{},` + preparationFixture + `)`); err == nil {
		t.Fatal("a late start ran after its cancellation")
	}
	if got := evalPreparation(t, e, `return #task.list()`); got != float64(0) {
		t.Fatalf("cancelled start created a task: %#v", got)
	}
}

func TestRaidPreparationCompletedTokenCannotStartAgain(t *testing.T) {
	e, prefix := preparationControl(t)
	evalPreparation(t, e, prefix+`return control.start("phase-a",{},`+preparationFixture+`)`)
	evalPreparation(t, e, prefix+`return control.stop("phase-a")`)
	evalPreparation(t, e, prefix+`return control.start("phase-b",{},`+preparationFixture+`)`)
	evalPreparation(t, e, prefix+`return control.stop("phase-b")`)
	// B's receipt replaced A's, but A's terminal token still rejects retries.
	if _, err := e.Eval(prefix + `return control.start("phase-a",{},` + preparationFixture + `)`); err == nil {
		t.Fatal("an old start duplicated actions after a newer phase completed")
	}
	if got := evalPreparation(t, e, `return starts`); got != float64(2) {
		t.Fatalf("old token created another task: %#v", got)
	}
}

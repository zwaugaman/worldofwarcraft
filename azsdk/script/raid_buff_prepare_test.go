package script

import (
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

// Execute the production policy in the SDK scheduler. The fixture advances
// observed game time independently of wall time; no native session is started.
func buffPreparation(t *testing.T, fixture string) map[string]any {
	t.Helper()
	driver, err := os.ReadFile(filepath.Join("..", "..", "scripts", "raid_prepare.lua"))
	if err != nil {
		t.Fatal(err)
	}
	e := NewEngine(nolog, nil)
	t.Cleanup(e.Close)
	code := `clock=0; wall=0; speed=1; calls={}; effect_at=10500; known={Delayed=101,Next=102}
now=function() return clock end
wait=function(s) clock=clock+s*1000; wall=wall+s/speed end
local next_present=false
local function auras(target)
    if target=="caster" and next_present then
        return {{spell=102,caster={guid="caster"},harmful=false}}
    end
    if target==first_target and clock>=effect_at then
        return late_auras or {{spell=101,caster={guid="caster"},harmful=false,seconds_left=500}}
    end
    return initial_auras or {}
end
me={guid=function() return "caster" end,auras=function() return auras("caster") end,
    alive=function() return not dead end,in_combat=function() return combat_at and clock>=combat_at or false end}
units={auras=function(target) last_aura_target=target; return auras(target) end}
spells={find=function(name) return {id=known[name]} end}
act={cast=function(id,target)
    calls[#calls+1]={spell=id,target=target}
    if id==101 then
        clock=clock+5000; wall=wall+5/speed
        return {ok=false,op="act.cast",error={code=error_code or "timeout"}}
    end
    next_present=true
    return {ok=true,op="act.cast"}
end}
first_target="target"
raid_prepare_config={phase="buffs",buffs={
    {name="Delayed",spell=101,caster="caster",target="target"},
    {name="Next",spell=102,caster="caster",target="caster"}}}
` + fixture + "\n" + string(driver)
	if _, err := e.Eval(code); err != nil {
		t.Fatal(err)
	}
	e.CallTick()
	e.CallTick() // A completed policy must not replay its terminal cast.
	got, err := e.Eval(`return {state=raid_prepare_state,calls=calls,call_count=#calls,clock=clock,wall=wall,last_aura_target=last_aura_target}`)
	if err != nil {
		t.Fatal(err)
	}
	return got.(map[string]any)
}

func TestRaidBuffLateAuraContinuesWithoutRecastingAtEverySpeed(t *testing.T) {
	for _, speed := range []float64{.1, 1, 10} {
		t.Run(fmt.Sprint(speed), func(t *testing.T) {
			got := buffPreparation(t, fmt.Sprintf("speed=%g", speed))
			state := got["state"].(map[string]any)
			if state["done"] != true || state["error"] != nil || got["call_count"] != float64(2) || state["actions"] != float64(1) {
				t.Fatalf("late aura did not permit only the next buff: %#v", got)
			}
			rows := state["results"].([]any)
			first := rows[0].(map[string]any)
			if first["result"].(map[string]any)["ok"] != false || first["timeout_postcondition"].(map[string]any)["observed"] != true {
				t.Fatalf("terminal timeout was relabelled or not independently observed: %#v", got)
			}
			if got["clock"] != float64(13700) || got["wall"].(float64) < 13.69/speed || got["wall"].(float64) > 13.71/speed || got["last_aura_target"] != "target" {
				t.Fatalf("wrong target or clock domain: %#v", got)
			}
		})
	}
}

func TestRaidBuffSelfTimeoutUsesSelfAuraObservation(t *testing.T) {
	got := buffPreparation(t, `first_target="caster"; raid_prepare_config.buffs[1].target="caster"`)
	if got["state"].(map[string]any)["error"] != nil || got["call_count"] != float64(2) || got["last_aura_target"] != nil {
		t.Fatalf("self buff did not use target-self evidence: %#v", got)
	}
}

func TestRaidBuffUnresolvedTimeoutStopsWithoutRetryOrRemainingBuff(t *testing.T) {
	got := buffPreparation(t, `effect_at=math.huge`)
	state := got["state"].(map[string]any)
	if state["error"] != "required_buff_refused" || got["call_count"] != float64(1) || got["clock"] != float64(20000) {
		t.Fatalf("unresolved effect was retried or unbounded: %#v", got)
	}
}

func TestRaidBuffWrongOrExpiredAuraCannotSettleTimeout(t *testing.T) {
	for name, aura := range map[string]string{
		"caster":    `{spell=101,caster={guid="other"},harmful=false}`,
		"spell":     `{spell=999,caster={guid="caster"},harmful=false}`,
		"harmful":   `{spell=101,caster={guid="caster"},harmful=true}`,
		"expired":   `{spell=101,caster={guid="caster"},harmful=false,seconds_left=0}`,
		"unknown":   `{spell=101,harmful=false}`,
		"nan_timer": `{spell=101,caster={guid="caster"},harmful=false,seconds_left=0/0}`,
	} {
		t.Run(name, func(t *testing.T) {
			got := buffPreparation(t, "late_auras={"+aura+"}")
			if got["state"].(map[string]any)["error"] != "required_buff_refused" || got["call_count"] != float64(1) {
				t.Fatalf("nonmatching aura authorized progress: %#v", got)
			}
		})
	}
}

func TestRaidBuffAlreadyObservedExactAuraSkipsCast(t *testing.T) {
	got := buffPreparation(t, `effect_at=0`)
	if got["state"].(map[string]any)["error"] != nil || got["call_count"] != float64(1) || got["calls"].([]any)[0].(map[string]any)["spell"] != float64(102) {
		t.Fatalf("confirmed state was recast: %#v", got)
	}
}

func TestRaidBuffNonTimeoutFailureCannotEnterSettling(t *testing.T) {
	for _, code := range []string{"wait_timeout", "dont_report", "bad_target"} {
		t.Run(code, func(t *testing.T) {
			got := buffPreparation(t, fmt.Sprintf("error_code=%q", code))
			row := got["state"].(map[string]any)["results"].([]any)[0].(map[string]any)
			if got["call_count"] != float64(1) || row["timeout_postcondition"] != nil || got["clock"] != float64(5000) {
				t.Fatalf("non-timeout failure was accepted or delayed: %#v", got)
			}
		})
	}
}

func TestRaidBuffCombatDuringSettlingCannotPermitMoreActions(t *testing.T) {
	got := buffPreparation(t, `combat_at=6000`)
	if got["state"].(map[string]any)["error"] != "buff_settle_not_living_idle" || got["call_count"] != float64(1) || got["clock"] != float64(6000) {
		t.Fatalf("combat did not stop buff settling: %#v", got)
	}
}

func TestRaidBuffChangedCasterIdentityRefusesBeforeCast(t *testing.T) {
	got := buffPreparation(t, `raid_prepare_config.buffs[1].caster="other"`)
	if got["state"].(map[string]any)["error"] != "required_buff_identity_changed" || got["call_count"] != float64(0) {
		t.Fatalf("changed caster identity was accepted: %#v", got)
	}
}

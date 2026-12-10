package script

import (
	"os"
	"path/filepath"
	"testing"
)

// Run the production policy in the real Lua scheduler, with synthetic game
// observations and an advancing test clock. These are policy checks, not native
// server evidence or a test of the SDK's separate simulation clock.
func petPreparation(t *testing.T, fixture string) map[string]any {
	t.Helper()
	driver, err := os.ReadFile(filepath.Join("..", "..", "scripts", "raid_pet_prepare.lua"))
	if err != nil {
		t.Fatal(err)
	}
	e := NewEngine(nolog, nil)
	t.Cleanup(e.Close)
	code := `clock=0; calls={}; live=nil
now=function() return clock end
wait=function(s) clock=clock+s*1000 end
me={guid=function() return "hunter" end,alive=function() return true end,in_combat=function() return false end,
    health=function() return owner_health or {current=100,max=100} end,casting=function() return channel end}
pet={info=function() return live end}
units={get=function() return {entry=7432} end}
spells={find=function(name) return {id=name} end,stop_casting=function() channel=nil; stopped=true; return {ok=true} end}
await=function(request) return request end
act={cast=function(name,target,opts)
    calls[#calls+1]=name
    if action then return action(name) end
    return {ok=false,error={code="no_pet"}}
end}
function healthy(hp)
    return {guid="pet",level=80,health={current=hp or 100,max=100},spells={{id=1}}}
end
raid_prepare_config={kind="hunter",level=80,entry=7432}
` + fixture + "\n" + string(driver)
	if _, err := e.Eval(code); err != nil {
		t.Fatal(err)
	}
	e.CallTick()
	got, err := e.Eval(`return {state=raid_prepare_state,calls=calls,call_count=#calls,clock=clock,tasks=task.list(),stopped=stopped,stop_calls=stop_calls}`)
	if err != nil {
		t.Fatal(err)
	}
	return got.(map[string]any)
}

func TestRaidPetAlreadyHealthyRequiresNoSummon(t *testing.T) {
	got := petPreparation(t, `live=healthy()`)
	state := got["state"].(map[string]any)
	if state["done"] != true || state["error"] != nil || state["actions"] != float64(0) {
		t.Fatalf("healthy companion: %#v", got)
	}
}

func TestRaidPetDismissedCompanionMustAppearAfterCall(t *testing.T) {
	got := petPreparation(t, `action=function(name) live=healthy(); return {ok=true} end`)
	state := got["state"].(map[string]any)
	if state["error"] != nil || state["observed_guid"] != "pet" || state["actions"] != float64(1) {
		t.Fatalf("dismissed companion: %#v", got)
	}
}

func TestRaidPetDeadSavedCompanionRevivesAndHeals(t *testing.T) {
	got := petPreparation(t, `action=function(name)
    if name=="Call Pet" then return {ok=false,error={code="dont_report"}} end
    if name=="Revive Pet" then live=healthy(15); return {ok=true} end
    if name=="Mend Pet" then live=healthy(); return {ok=true} end
end`)
	state := got["state"].(map[string]any)
	calls := got["calls"].([]any)
	if state["error"] != nil || len(calls) != 3 || calls[1] != "Revive Pet" || calls[2] != "Mend Pet" {
		t.Fatalf("saved dead companion: %#v", got)
	}
}

func TestRaidPetMissingCompanionIsNeverManufactured(t *testing.T) {
	got := petPreparation(t, "")
	state := got["state"].(map[string]any)
	if state["error"] != "pet_call_not_observed" || len(got["calls"].([]any)) != 1 {
		t.Fatalf("missing companion: %#v", got)
	}
}

func TestRaidPetUnresolvedCallDoesNotCauseBlindRevive(t *testing.T) {
	got := petPreparation(t, `action=function() return {ok=false,error={code="wait_timeout"}} end`)
	state := got["state"].(map[string]any)
	if state["error"] != "pet_call_unresolved" || len(got["calls"].([]any)) != 1 {
		t.Fatalf("unresolved summon: %#v", got)
	}
}

func TestRaidPetAcknowledgementWithoutUnitIsNotSuccess(t *testing.T) {
	got := petPreparation(t, `action=function() return {ok=true} end`)
	if got["state"].(map[string]any)["error"] != "pet_call_not_observed" {
		t.Fatalf("unobserved companion: %#v", got)
	}
}

func TestRaidPetLivingButUnhealedCompanionHasBoundedFailure(t *testing.T) {
	got := petPreparation(t, `live=healthy(15)`)
	if got["state"].(map[string]any)["error"] != "permanent_pet_not_ready" || got["clock"].(float64) > 90000 {
		t.Fatalf("injured companion: %#v", got)
	}
}

func TestRaidPetWarlockSummonRefusalRemainsFailure(t *testing.T) {
	got := petPreparation(t, `raid_prepare_config={kind="warlock",level=80,entry=7432}`)
	if got["state"].(map[string]any)["error"] != "pet_summon_refused" {
		t.Fatalf("warlock refusal: %#v", got)
	}
}

func TestRaidPetWrongObservedCompanionIsNotReady(t *testing.T) {
	got := petPreparation(t, `live=healthy(); raid_prepare_config.entry=999`)
	if got["state"].(map[string]any)["error"] != "permanent_pet_entry_mismatch" {
		t.Fatalf("wrong companion: %#v", got)
	}
}

func TestRaidPetWarlockFunnelHealsAndStopsItsChannel(t *testing.T) {
	got := petPreparation(t, `live=healthy(30); raid_prepare_config.kind="warlock"
action=function(name)
    if name=="Health Funnel" then live=healthy(); channel={spell=name}; return {ok=true} end
    return {ok=false,error={code="unexpected"}}
end`)
	state := got["state"].(map[string]any)
	if state["error"] != nil || got["stopped"] != true || got["calls"].([]any)[0] != "Health Funnel" {
		t.Fatalf("funnel channel: %#v", got)
	}
}

func TestRaidPetWarlockDoesNotSpendLowOwnerHealth(t *testing.T) {
	got := petPreparation(t, `live=healthy(30); raid_prepare_config.kind="warlock"; owner_health={current=40,max=100}`)
	if got["state"].(map[string]any)["error"] != "pet_healing_requires_healthy_owner" || got["call_count"] != float64(0) {
		t.Fatalf("low owner health: %#v", got)
	}
}

func TestRaidPetWarlockStopsFunnelAtOwnerHealthLimit(t *testing.T) {
	got := petPreparation(t, `live=healthy(30); raid_prepare_config.kind="warlock"
action=function(name) channel={spell=name}; owner_health={current=45,max=100}; return {ok=true} end`)
	if got["state"].(map[string]any)["error"] != "pet_healing_owner_health_limit" || got["stopped"] != true {
		t.Fatalf("owner health limit: %#v", got)
	}
}

func TestRaidPetUnconfirmedFunnelStopCannotFinishPreparation(t *testing.T) {
	got := petPreparation(t, `live=healthy(30); raid_prepare_config.kind="warlock"
spells.stop_casting=function() return {ok=false,error={code="wait_timeout"}} end
action=function(name) live=healthy(); channel={spell=name}; return {ok=true} end`)
	if got["state"].(map[string]any)["error"] != "pet_heal_channel_not_stopped" {
		t.Fatalf("unconfirmed channel stop: %#v", got)
	}
}

func TestRaidPetLateMaxHealthGrowthTriggersFreshMendDecision(t *testing.T) {
	got := petPreparation(t, `live=healthy(); grown=false
wait=function(s)
    clock=clock+s*1000
    if not grown and clock>=250 then live.health.max=150; grown=true end
end
action=function(name)
    if name=="Mend Pet" then live.health.current=live.health.max; return {ok=true} end
    return {ok=false,error={code="unexpected"}}
end`)
	state := got["state"].(map[string]any)
	if state["error"] != nil || got["call_count"] != float64(1) || got["calls"].([]any)[0] != "Mend Pet" {
		t.Fatalf("late stamina update: %#v", got)
	}
	after := state["after"].(map[string]any)["health"].(map[string]any)
	if after["current"] != float64(150) || after["max"] != float64(150) || state["metadata_stable_ms"].(float64) < 1000 {
		t.Fatalf("late update was not settled and healed: %#v", got)
	}
}

func TestRaidPetWaitsForLateAbilityBarWithoutSummoningAgain(t *testing.T) {
	got := petPreparation(t, `live=healthy(); live.spells={}
wait=function(s) clock=clock+s*1000; if clock>=500 then live.spells={{id=1}} end end`)
	if got["state"].(map[string]any)["error"] != nil || got["call_count"] != float64(0) || got["clock"].(float64) < 1500 {
		t.Fatalf("late ability bar: %#v", got)
	}
}

func TestRaidPetDelayedChannelStopDoesNotRepeatOrRelabelRequest(t *testing.T) {
	got := petPreparation(t, `live=healthy(30); raid_prepare_config.kind="warlock"; stop_calls=0
spells.stop_casting=function()
    stop_calls=stop_calls+1
    return {ok=false,error={code="wait_timeout"}}
end
wait=function(s) clock=clock+s*1000; if clock>=500 then channel=nil end end
action=function(name) live=healthy(); channel={spell=name}; return {ok=true} end`)
	state := got["state"].(map[string]any)
	observation := state["channel_stop_observation"].(map[string]any)
	if state["error"] != nil || observation["channel_ended"] != true || observation["samples"].(float64) < 2 {
		t.Fatalf("late stop state: %#v", got)
	}
	result := observation["request_outcome"].(map[string]any)
	if result["ok"] != false || result["error"].(map[string]any)["code"] != "wait_timeout" {
		t.Fatalf("request timeout was relabelled: %#v", got)
	}
	if state["actions"] != float64(1) || got["call_count"] != float64(1) || got["stop_calls"] != float64(1) {
		t.Fatalf("late state duplicated a cast: %#v", got)
	}
}

func TestRaidPetLateLivingStateSettlesWithoutRecastingCall(t *testing.T) {
	got := petPreparation(t, `
action=function(name)
    clock=5104
    return {ok=false,error={code="timeout"}}
end
wait=function(s)
    clock=clock+s*1000
    if clock>=10100 then live=healthy() end
end
`)
	state := got["state"].(map[string]any)
	observation := state["call_observation"].(map[string]any)
	original := observation["original_outcome"].(map[string]any)
	if state["error"] != nil || observation["living_pet_observed"] != true || got["call_count"] != float64(1) {
		t.Fatalf("late living pet caused failure or duplicate action: %#v", got)
	}
	if original["ok"] != false || original["error"].(map[string]any)["code"] != "timeout" || state["actions"] != float64(0) {
		t.Fatalf("original timeout was relabelled: %#v", got)
	}
}

func TestRaidPetAllTimeoutKindsRemainUnresolvedWithoutPet(t *testing.T) {
	for _, code := range []string{"timeout", "wait_timeout", "cast_timeout"} {
		t.Run(code, func(t *testing.T) {
			got := petPreparation(t, `action=function() return {ok=false,error={code="`+code+`"}} end`)
			state := got["state"].(map[string]any)
			if state["error"] != "pet_call_unresolved" || got["call_count"] != float64(1) || got["clock"].(float64) != 15000 {
				t.Fatalf("unresolved call lost its bound or caused another action: %#v", got)
			}
		})
	}
}

func TestRaidPetExplicitMissingAndUnknownDoNotGetLongerWaitOrRevive(t *testing.T) {
	for _, code := range []string{"no_pet", "unknown"} {
		t.Run(code, func(t *testing.T) {
			got := petPreparation(t, `action=function() return {ok=false,error={code="`+code+`"}} end`)
			state := got["state"].(map[string]any)
			if state["error"] != "pet_call_not_observed" || got["call_count"] != float64(1) || got["clock"].(float64) != 3000 {
				t.Fatalf("missing/unknown response gained a fallback: %#v", got)
			}
		})
	}
}

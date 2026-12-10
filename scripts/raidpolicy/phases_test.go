package raidpolicy

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/pthm/leeroy/azsdk/script"
)

func policyEngine(t *testing.T, fixture string, combat bool) map[string]any {
	t.Helper()
	phase, err := os.ReadFile(filepath.Join("..", "anubrekhan_phases.lua"))
	if err != nil {
		t.Fatal(err)
	}
	e := script.NewEngine(func(string, ...any) {}, nil)
	t.Cleanup(e.Close)
	code := "anubrekhan_phase_policy=(function() " + string(phase) + " end)();" + fixture
	if combat {
		controller, err := os.ReadFile(filepath.Join("..", "anubrekhan_tactics.lua"))
		if err != nil {
			t.Fatal(err)
		}
		code += "\n" + string(controller)
	}
	if _, err := e.Eval(code); err != nil {
		t.Fatal(err)
	}
	if combat {
		e.CallTick()
	}
	v, err := e.Eval("return output or {state=concurrency_probe_state,calls=calls,call_count=#calls,moves=moves,attacks=attacks,shots=shot_requests,pet_attacks=pet_attacks,follows=pet_follows,area_count=area_count}")
	if err != nil {
		t.Fatal(err)
	}
	return v.(map[string]any)
}

func TestLocustMemorySurvivesMissingAuraAndExpires(t *testing.T) {
	v := policyEngine(t, `local s={}; local p=anubrekhan_phase_policy
local first=p.locust(s,1000,true,false)
p.locust(s,4000,false,true)
local missing=p.locust(s,7000,false,false)
local before=p.locust(s,19999,false,false)
p.locust(s,20000,false,false)
local after=p.locust(s,21000,false,false)
output={first=first,missing=missing,before=before,after=after,until_ms=s.until_ms}`, false)
	if v["first"] != true || v["missing"] != true || v["before"] != true || v["after"] != false || v["until_ms"] != float64(20000) {
		t.Fatalf("cast memory: %#v", v)
	}
}

func TestLocustAuraSamplesDoNotContinuouslyExtendThePrediction(t *testing.T) {
	v := policyEngine(t, `local s={};local p=anubrekhan_phase_policy
p.locust(s,1000,false,true);p.locust(s,5000,false,true)
p.locust(s,17000,false,false)
local ended=not p.locust(s,18000,false,false)
p.locust(s,100000,true,false)
output={ended=ended,cycles=s.cycles,until_ms=s.until_ms}`, false)
	if v["ended"] != true || v["cycles"] != float64(2) || v["until_ms"] != float64(119000) {
		t.Fatalf("phase cycles: %#v", v)
	}
}

func TestCompletedLocustTimestampIsNotTheLatestIdleSample(t *testing.T) {
	v := policyEngine(t, `local s={};local p=anubrekhan_phase_policy
p.locust(s,1000,true,false,false,1000,true)
p.locust(s,4000,false,true,false,nil,true)
p.locust(s,21000,false,false,false,nil,true)
p.locust(s,22000,false,false,false,nil,true)
for at=23000,60000,1000 do p.locust(s,at,false,false,false,nil,true) end
local ended=s.ended_ms
p.locust(s,91000,true,false,false,91000,true)
output={first_end=ended,new_cycle=s.cycles,prior_end_cleared=s.ended_ms==nil}`, false)
	if v["first_end"] != float64(22000) || v["new_cycle"] != float64(2) || v["prior_end_cleared"] != true {
		t.Fatalf("completion drifted or leaked into next cycle: %#v", v)
	}
}

const combatFixture = `
clock=0;calls={};moves={};attacks=0
now=function() return clock end
events={seq=function() return 0 end,query=function() return {} end}
wait=function(s) clock=clock+s*1000 end
await=function(r) return r end
result=function() return nil end
client={send=function() error("unexpected native packet in mock policy") end}
me={guid=function() return "self" end,class=function() return class_name end,
 alive=function() return true end,in_combat=function() return true end,
 health=function() return {current=100,max=100} end,
 power=function() return {current=1000,max=1000,type="rage"} end,
 position=function() return {x=0,y=0,z=0} end,pet=function() return nil end,casting=function() return nil end,moving=function() return false end,
 stats=function() return {} end}
talents={points=function() return 0 end}
units={get=function(id)
 if id=="main" then return {guid="main",alive=true,health=100,max_health=100,distance=5} end
 return {guid="boss",alive=true,health=90000,max_health=100000,in_combat=true,target="main",
 distance=3,x=0,y=0,z=0,casting=(dropout and clock>=5000 and clock<6500) and {spell=28785} or nil}
 end,has_aura=function() return false end,auras=function() return {} end,nearby=function() return {} end}
spells={find=function(name) return {id=name} end,check=function() return {usable=true} end,
 cast=function(name) clock=clock+100;shot_requests=(shot_requests or 0)+(name==75 and 1 or 0);return {ok=true,id=1} end,
 stop_casting=function() end,stop_auto_repeat=function() end}
act={cast=function(name,target)
 clock=clock+250;calls[#calls+1]={name=name,target=target,at_ms=clock}
 if name=="Shield Slam" and not parried then parried=true;return {ok=false,error={code="parry"}} end
 return {ok=true}
 end,approach=function() clock=clock+100;return {ok=true} end}
move={to=function(x,y,z)
 clock=clock+250;moves[#moves+1]={at_ms=clock,channel_active=me.casting()~=nil,landed=concurrency_probe_state.pull_threat and concurrency_probe_state.pull_threat.landed or 0}
 return {ok=true}
 end,stop=function() return {ok=true} end,face=function() return {ok=true} end}
combat={attack=function() attacks=attacks+1;return {ok=true} end,stop=function() end,
 log=function() return {{t=clock,kind="melee",src={guid="boss"},dst={guid=concurrency_probe_config.main_guid}}} end}
items={find=function() return nil end}
pet={info=function() return nil end}
world={ground_z=function() return 0 end}
concurrency_probe_config={go=true,role="Tank",boss="boss",main=false,main_guid="main",off_guid="self",
 seconds=20,floor_z=0,anchor={x=0,y=0},tank_anchor={x=0,y=0},kite={{x=0,y=0},{x=1,y=1}}}
`

func TestOffTankWaitsForAddsWithoutCompetingForBossThreat(t *testing.T) {
	v := policyEngine(t, combatFixture+`class_name="paladin"`, true)
	if v["attacks"] != float64(0) {
		t.Fatalf("offtank attacked boss: %#v", v)
	}
	for _, row := range v["calls"].([]any) {
		if row.(map[string]any)["name"] != "Holy Shield" {
			t.Fatalf("offtank hostile spell: %#v", row)
		}
	}
}

func TestTankCountsLandedThreatAndKeepsKitingThroughAuraDropout(t *testing.T) {
	v := policyEngine(t, combatFixture+`
class_name="warrior";dropout=true;concurrency_probe_config.main=true;concurrency_probe_config.main_guid="self"
`, true)
	state := v["state"].(map[string]any)
	pull := state["pull_threat"].(map[string]any)
	if pull["landed"] != float64(2) {
		t.Fatalf("parry counted as landed threat: %#v", pull)
	}
	moves := v["moves"].([]any)
	if len(moves) < 2 || moves[0].(map[string]any)["landed"] != float64(2) {
		t.Fatalf("tank moved before threat or did not kite: %#v", v)
	}
	for _, row := range v["calls"].([]any) {
		if row.(map[string]any)["at_ms"].(float64) > 6500 {
			t.Fatalf("tank returned to casting during predicted Swarm: %#v", row)
		}
	}
}

func TestCachedFriendsPreserveUnknownHealthAndAvoidRichRosterQueries(t *testing.T) {
	v := policyEngine(t, combatFixture+`
class_name="priest";concurrency_probe_config.role="Healer";concurrency_probe_config.roster={"self","main","sparse"}
local rich=units.get
units.get=function(id) if id~="boss" then error("rich friend lookup") end;return rich(id) end
units.observe=function(id)
 return {guid=id,health=id=="sparse" and nil or (id=="main" and 50 or 100),max_health=100,
 distance=5,position={x=0,y=0,z=0},unit_flags=0x80000}
end
-- Lua's and/or idiom cannot represent nil as its middle value.
local observed=units.observe
units.observe=function(id) local u=observed(id);if id=="sparse" then u.health=nil end;return u end
group={info=function() error("rich group lookup") end}
`, true)
	state := v["state"].(map[string]any)
	if state["observation_unknown"].(float64) <= 0 {
		t.Fatalf("sparse health was not retained as unknown: %#v", v)
	}
	for _, row := range v["calls"].([]any) {
		if row.(map[string]any)["target"] != "main" {
			t.Fatalf("healed wrong or unobserved target: %#v", row)
		}
	}
}

func TestCachedAddSelectionRequiresAnObservedCombatFlag(t *testing.T) {
	for _, engaged := range []bool{false, true} {
		t.Run(map[bool]string{false: "unknown", true: "engaged"}[engaged], func(t *testing.T) {
			flag := "nil"
			if engaged {
				flag = "0x80000"
			}
			v := policyEngine(t, combatFixture+`
class_name="paladin"
-- Vary only the Guard's combat evidence. Mirror the rich fixture's damaged,
-- engaged boss so the independent participation gate can pass.
units.observe=function(id) return {guid=id,health=id=="boss" and 90000 or 100,
 max_health=id=="boss" and 100000 or 100,distance=3,
 position={x=0,y=0,z=0},unit_flags=0x80000} end
units.scan=function() return {{guid="guard",entry=16573,health=100,max_health=100,distance=3,
 position={x=0,y=0,z=0},unit_flags=`+flag+`}} end
units.nearby=function() error("rich creature scan") end
`, true)
			attacks := v["attacks"].(float64)
			if engaged && attacks == 0 || !engaged && attacks != 0 {
				t.Fatalf("combat flag selection engaged=%v: %#v", engaged, v)
			}
		})
	}
}

func TestFirstKiteLegRunsAwayFromCurrentBoss(t *testing.T) {
	v := policyEngine(t, `local p={{x=40,y=0},{x=0,y=40},{x=-40,y=0},{x=0,y=-40}}
output={west=anubrekhan_phase_policy.escape_waypoint(p,{x=-3,y=0},{x=0,y=0}),
east=anubrekhan_phase_policy.escape_waypoint(p,{x=3,y=0},{x=0,y=0})}`, false)
	if v["west"] != float64(3) || v["east"] != float64(1) {
		t.Fatalf("initial escape crossed boss: %#v", v)
	}
}

func TestDryRetreatChoosesTheNearestValidatedPointOutsideTheSwarm(t *testing.T) {
	v := policyEngine(t, `local p={{x=40,y=0},{x=0,y=40},{x=-40,y=0},{x=0,y=-40}}
output=anubrekhan_phase_policy.dry_retreat(p,{x=37,y=0},{x=25,y=0},32)`, false)
	if v["x"] != float64(0) || v["y"] != float64(40) {
		t.Fatalf("unsafe or unnecessary retreat: %#v", v)
	}
}

func TestHealthyTankWithMaintainedHotsDoesNotTriggerFillerHealing(t *testing.T) {
	v := policyEngine(t, combatFixture+`
class_name="priest";concurrency_probe_config.role="Healer";concurrency_probe_config.roster={"self","main"}
units.auras=function() return {{name="Renew",mine=true,seconds_left=30},{name="Prayer of Mending",mine=true,seconds_left=30}} end
`, true)
	if v["call_count"] != float64(0) {
		t.Fatalf("spent healing mana with healthy target and maintained buffs: %#v", v)
	}
}

func TestRetreatRearmsHunterShotsAndPetAttack(t *testing.T) {
	v := policyEngine(t, combatFixture+`
class_name="hunter";concurrency_probe_config.role="DPS";concurrency_probe_config.seconds=45
local get=units.get
units.get=function(id)
 local u=get(id)
 if id=="boss" then
  u.distance=(clock>=12000 and clock<32000) and 3 or 30
  u.casting=(clock>=12000 and clock<13000) and {spell=28785} or nil
 end
 return u
end
me.pet=function() return {} end
units.has_aura=function(g,id) return g=="boss" and id==28785 and clock>=15000 and clock<31000 end
pet={info=function() return {spells={}} end,follow=function() pet_follows=(pet_follows or 0)+1 end}
combat.pet_attack=function() pet_attacks=(pet_attacks or 0)+1 end
combat.log=function() return {} end
`, true)
	if v["pet_attacks"] != float64(2) || v["shots"] != float64(2) || v["follows"].(float64) == 0 {
		t.Fatalf("hunter did not rearm after the defensive retreat: %#v", v)
	}
}

func TestScarabClusterUsesGroundAoeWithoutMovingDuringItsChannel(t *testing.T) {
	v := policyEngine(t, combatFixture+`
class_name="mage";concurrency_probe_config.role="DPS"
units.nearby=function() return {
 {guid="s1",entry=16698,alive=true,in_combat=true,distance=20,x=15,y=0},
 {guid="s2",entry=16698,alive=true,in_combat=true,distance=20,x=16,y=0},
 {guid="s3",entry=16698,alive=true,in_combat=true,distance=20,x=17,y=0}} end
me.casting=function() if channel_until and clock<channel_until then return {spell="Blizzard"} end end
spells.cast_at=function(id,x,y,z)
 if id~="Blizzard" or x~=15 or y~=0 then error("wrong area spell/position") end
 area_count=(area_count or 0)+1;channel_until=clock+3000;return {ok=true,id=2}
end
`, true)
	if v["area_count"] == nil || v["area_count"].(float64) == 0 {
		t.Fatalf("scarab cluster ignored: %#v", v)
	}
	for _, move := range v["moves"].([]any) {
		if move.(map[string]any)["channel_active"] == true {
			t.Fatalf("movement interrupted area channel: %#v", move)
		}
	}
	if v["state"].(map[string]any)["channel_waits"] == nil {
		t.Fatalf("channel activation treated as completion: %#v", v)
	}
}

func TestHealthyDruidLetsSingleLifebloomBloomWithoutRegrowthFiller(t *testing.T) {
	v := policyEngine(t, combatFixture+`
class_name="druid";concurrency_probe_config.role="Healer";concurrency_probe_config.roster={"self","main"}
units.auras=function() return {{name="Rejuvenation",mine=true,seconds_left=30},
 {name="Lifebloom",mine=true,stacks=1,seconds_left=1}} end
`, true)
	if v["call_count"] != float64(0) {
		t.Fatalf("rolled unneeded blooms or cast full-health filler: %#v", v)
	}
}

func TestOffTankPicksEngagedScarabsAfterGuards(t *testing.T) {
	v := policyEngine(t, combatFixture+`
class_name="paladin"
units.nearby=function() return {{guid="s1",entry=16698,alive=true,in_combat=true,distance=3,x=0,y=0}} end
`, true)
	if v["attacks"] == float64(0) {
		t.Fatalf("offtank left the engaged scarab on the healer: %#v", v)
	}
}

func TestProtectedOlderNamespaceUsesRichFallback(t *testing.T) {
	v := policyEngine(t, combatFixture+`
class_name="paladin"
setmetatable(units,{__index=function(_,key) error("no such function units."..key) end})
`, true)
	if v["state"].(map[string]any)["controller"].(map[string]any)["observation_mode"] != "rich compatibility queries" {
		t.Fatalf("protected optional API could not fall back: %#v", v)
	}
}

func TestLocustExposureOutlastsPredictionWithoutInventingAnotherCycle(t *testing.T) {
	v := policyEngine(t, `local s={};local p=anubrekhan_phase_policy
p.locust(s,1000,true,false,false)
p.locust(s,4000,false,true,false)
local exposed=p.locust(s,21000,false,false,true)
p.locust(s,24000,false,false,false)
local cleared=p.locust(s,25000,false,false,false)
output={exposed=exposed,cleared=cleared,cycles=s.cycles,until_ms=s.until_ms}`, false)
	if v["exposed"] != true || v["cleared"] != false || v["cycles"] != float64(1) || v["until_ms"] != float64(20000) {
		t.Fatalf("exposure memory: %#v", v)
	}
}

func TestBattleResurrectionKeepsOriginalTaskAndEncounterClock(t *testing.T) {
	v := policyEngine(t, combatFixture+`
class_name="mage";concurrency_probe_config.role="DPS";concurrency_probe_config.roster={"self","main","healer"}
me.alive=function() return clock<12000 or revived==true end
events.query=function(q)
 if clock>=15000 and q.since<1 then return {{seq=1,t=15000,data={from={guid="healer"},sickness=false}}} end
 return {}
end
death={accept_res=function() revived=true;clock=clock+100;return {ok=true} end}
`, true)
	state := v["state"].(map[string]any)
	if state["battle_resurrections"] != float64(1) || state["started_ms"] != float64(0) || state["reason"] != "bounded_window" {
		t.Fatalf("resurrection lost task/clock: %#v", v)
	}
	accepted := 0
	for _, row := range state["attempts"].([]any) {
		if row.(map[string]any)["op"] == "death.accept_res" {
			accepted++
		}
	}
	if accepted != 1 {
		t.Fatalf("accept requests=%d", accepted)
	}
}

func TestBattleResurrectionRejectsSicknessAndUnknownCasters(t *testing.T) {
	v := policyEngine(t, combatFixture+`
class_name="paladin";me.alive=function() return clock<12000 end
concurrency_probe_config.roster={"self","main"}
events.query=function(q)
 if clock>=15000 and q.since<2 then return {
 {seq=1,t=15000,data={from={guid="unknown"},sickness=false}},
 {seq=2,t=15000,data={from={guid="main"},sickness=true}}} end
 return {}
end
death={accept_res=function() error("untrusted offer accepted") end}
`, true)
	if v["state"].(map[string]any)["battle_resurrections"] != nil {
		t.Fatalf("unsafe resurrection: %#v", v)
	}
}

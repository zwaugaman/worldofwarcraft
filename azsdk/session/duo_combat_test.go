package session

import (
	"os"
	"strings"
	"testing"

	lua "github.com/yuin/gopher-lua"
)

func TestDuoCombatConfirmedKillEvidence(t *testing.T) {
	source, err := os.ReadFile("../../scripts/duo-combat.lua")
	if os.IsNotExist(err) {
		t.Skip("Duo controller is outside the standalone SDK")
	}
	if err != nil {
		t.Fatal(err)
	}
	const fixture = `
clock=0;cast_calls=0;kill_rows={};kill_on_turn=false
duo_target="enemy";duo_mage=true
duo_cached_spells={["Frost Armor"]=false,["Arcane Intellect"]=false,["Frostbolt"]=false,
 ["Fire Blast"]=false,["Fireball"]={id=3140,cost=1,range=30,level=18}}
enemy={guid="enemy",alive=true,lootable=false,distance=3,x=3,y=0,z=0,health=100,max_health=100}
function now()return clock end
function wait(s)clock=clock+s*1000 end
function await(r)return r end
me={guid=function()return "me"end,level=function()return 19 end,alive=function()return true end,
 in_combat=function()return true end,auras=function()return {}end,
 health=function()return {current=100,max=100}end,power=function()return {current=1000,max=1000}end,
 position=function()return {x=0,y=0,z=0}end}
units={get=function()return enemy end,engaged=function()return {enemy}end,nearby=function()return {enemy}end}
spells={find=function()return nil end,known=function()return false end,
 cast=function()cast_calls=cast_calls+1;enemy.alive=false;return {ok=true}end}
move={stop=function()return {ok=true}end,turn=function()
 if kill_on_turn then kill_rows={{kind="kill",dst={guid="enemy"},t=clock}}end;return {ok=true}end}
combat={log=function()return kill_rows end,stop=function()return {ok=true}end,
 attack=function()error("unexpected melee attack")end}
`
	for _, tc := range []struct{ name, extra, check string }{
		{"fresh matching kill overrides stale live flags", `kill_rows={{kind="kill",dst={guid="enemy"},t=0}}`, `assert(cast_calls==0 and result.target_dead and result.target_alive_in_cache);assert(result.target_dead_source=="combat_kill_event")`},
		{"kill during turn prevents next cast", `kill_on_turn=true`, `assert(cast_calls==0 and result.target_dead);assert(result.target_dead_source=="combat_kill_event")`},
		{"another creature kill does not suppress damage", `kill_rows={{kind="kill",dst={guid="other"},t=0}}`, `assert(cast_calls==1 and result.target_dead);assert(result.target_dead_source=="unit_state")`},
		{"stale kill does not suppress damage", `clock=10000;kill_rows={{kind="kill",dst={guid="enemy"},t=0}}`, `assert(cast_calls==1 and result.target_dead);assert(result.target_dead_source=="unit_state")`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := lua.NewState()
			defer state.Close()
			if err := state.DoString(fixture + tc.extra + "\nlocal function engage()\n" + string(source) + "\nend;result=engage();\n" + tc.check); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestDuoMaterialPlanRetainsFeatherReserve(t *testing.T) {
	source, err := os.ReadFile("../../scripts/duo_leveling.py")
	if os.IsNotExist(err) {
		t.Skip("Duo controller is outside the standalone SDK")
	}
	if err != nil {
		t.Fatal(err)
	}
	_, body, found := strings.Cut(string(source), "SURPLUS_MATERIAL_LUA = '''")
	if !found {
		t.Fatal("material planner source missing")
	}
	body, _, found = strings.Cut(body, "'''")
	if !found {
		t.Fatal("material planner source unterminated")
	}
	const fixture = `
local inventory={}
for n,count in ipairs({20,20,6})do inventory[n]={guid=tostring(n),entry=17056,class="misc",quality="common",sell_price=7,count=count}end
local quests={}
`
	for _, tc := range []struct{ name, extra, check string }{
		{"twenty reagents retained", ``, `local sold=0;for _,n in pairs(plan)do sold=sold+n end;assert(sold==26)`},
		{"quest quantity adds to reserve", `quests={{objectives={{kind="item",entry=17056,need=21}}}}`, `assert(next(plan)==nil)`},
		{"unknown quest log retained", `quests=nil`, `assert(next(plan)==nil)`},
		{"unrelated miscellaneous items retained", `for _,i in ipairs(inventory)do i.entry=999 end`, `assert(next(plan)==nil)`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := lua.NewState()
			defer state.Close()
			if err := state.DoString(body + fixture + tc.extra + "\nlocal plan=material_sale_plan(inventory,quests);" + tc.check); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestDuoTravelIgnoresEvadedThreatButStopsForAttackers(t *testing.T) {
	source, err := os.ReadFile("../../scripts/duo-travel.lua")
	if os.IsNotExist(err) {
		t.Skip("Duo controller is outside the standalone SDK")
	}
	if err != nil {
		t.Fatal(err)
	}
	const base = `
clock=0;distance=20;stopped=0;foes={};fighting=false
duo_destination={x=20,y=0,z=0};duo_travel_seconds=45
function now()return clock end
function wait(s)clock=clock+s*1000 end
function await(r)if r.moving then distance=0;return {ok=true}end;return r end
act={dist=function()return distance end}
me={in_combat=function()return fighting end}
units={engaged=function()return foes end}
move={to=function()return {moving=true}end,stop=function()stopped=stopped+1;return {ok=true}end}
`
	for _, tc := range []struct {
		name, setup string
		blocked     bool
	}{
		{"stale evaded threat", `foes={{in_combat=false,on_threat={"2"},distance=104}}`, false},
		{"active party attacker", `foes={{in_combat=true,target="2"}}`, true},
		{"target update before combat flag", `foes={{in_combat=false,target="2"}}`, true},
		{"unknown combat state", `foes={{guid="unknown"}}`, true},
		{"own combat flag", `fighting=true`, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := lua.NewState()
			defer state.Close()
			check := `assert(result.ok and stopped==0,"chased stale threat instead of continuing travel")`
			if tc.blocked {
				check = `assert(not result.ok and result.error.code=="travel_combat" and stopped==1,"failed to stop for current combat")`
			}
			if err := state.DoString(base + tc.setup + "\nlocal function travel()\n" + string(source) + "\nend;result=travel();\n" + check); err != nil {
				t.Fatal(err)
			}
		})
	}
}

// Exercise the actual early-level combat script at the death/loot boundary.
// Looting a corpse while adds remain used to leave the tank taking damage.
func TestDuoCombatDefersLootUntilThreatClears(t *testing.T) {
	source, err := os.ReadFile("../../scripts/duo-combat.lua")
	if os.IsNotExist(err) {
		t.Skip("Duo controller is outside the standalone SDK")
	}
	if err != nil {
		t.Fatal(err)
	}
	const base = `
clock=0;looted=0;foes={};still_fighting=false
duo_target="corpse";duo_mage=false
duo_cached_spells={["Battle Shout"]=false}
enemy={guid="corpse",alive=false,lootable=true,distance=1,x=0,y=0,z=0}
function now() return clock end
function wait(s) clock=clock+s*1000 end
function await(r) return r end
me={guid=function()return "me"end,level=function()return 6 end,
    alive=function()return true end,in_combat=function()return still_fighting end,
    auras=function()return {}end,position=function()return {x=0,y=0,z=0}end}
spells={known=function()return false end,
    find=function()error("unexpected rank lookup in a prewarmed fight")end}
units={get=function()return enemy end,engaged=function()return foes end}
combat={stop=function()return {ok=true}end}
items={loot=function()looted=looted+1;return {ok=true}end}
`
	for _, tc := range []struct{ name, setup, check string }{
		{"combat flag", `still_fighting=true`, `assert(looted==0,"looted under attack")`},
		{"remaining threat", `foes={{guid="add"}}`, `assert(looted==0,"looted before threat cleared")`},
		{"clear corpse", ``, `assert(looted==1,"eligible clear corpse was not looted")`},
		{"legacy cache remains warm", `duo_cached_spells={["6:Battle Shout"]=false}`, `assert(duo_cached_spells["Battle Shout"]==false)`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := lua.NewState()
			defer state.Close()
			if err := state.DoString(base + tc.setup + "\nlocal function engage()\n" + string(source) + "\nend;result=engage();\n" + tc.check); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestDuoCombatChargesAfterTheRangedPullSeparates(t *testing.T) {
	source, err := os.ReadFile("../../scripts/duo-combat.lua")
	if os.IsNotExist(err) {
		t.Skip("Duo controller is outside the standalone SDK")
	}
	if err != nil {
		t.Fatal(err)
	}
	const setup = `
clock=0;charged_at=nil;charged_from=nil;observations=0
duo_target="patrol";duo_mage=false;duo_cached_spells={["Battle Shout"]=false}
enemy={guid="patrol",alive=true,lootable=false,distance=30,x=30,y=0,z=0}
function now()return clock end
function wait(s)clock=clock+s*1000 end
function await(r)return r end
me={guid=function()return "me"end,level=function()return 7 end,
    alive=function()return true end,in_combat=function()return false end,
    stance=function()return "battle_stance"end,
    auras=function()return {}end,position=function()return {x=0,y=0,z=0}end}
units={engaged=function()return {}end,get=function()
    observations=observations+1
    enemy.distance=observations==1 and 30 or observations==2 and 20 or 13
    return enemy
end}
spells={known=function(id)return id==100 end,check=function()return {usable=true}end,
    cast=function(id)assert(id==100);charged_at=clock;charged_from=enemy.distance;enemy.alive=false;return {ok=true}end}
move={turn=function()return {ok=true}end}
combat={stop=function()return {ok=true}end}
`
	const check = `
assert(charged_at and charged_at<2000,"warrior waited until the pull timeout instead of charging the separated target")
assert(result.target_dead,"test encounter did not finish")
`
	for _, tc := range []struct{ name, extra, check string }{
		{"social hostile", `enemy.reaction="hostile"`, check + `assert(charged_from==13)`},
		{"neutral boar", `enemy.reaction="neutral";enemy.distance=20;units.get=function()return enemy end`, check + `assert(charged_from==20)`},
		{"target closes during turn", `
enemy.reaction="neutral";enemy.distance=20;units.get=function()return enemy end
duo_cached_spells["Thunder Clap"]=false;duo_cached_spells["Victory Rush"]=false
duo_cached_spells["Rend"]=false;duo_cached_spells["Heroic Strike"]=false
me.health=function()return {current=100,max=100}end
me.power=function()return {current=0,max=1000}end
units.nearby=function()return {enemy}end
local turns=0
move.turn=function()turns=turns+1;if turns==1 then enemy.distance=7 end;return {ok=true}end
move.stop=function()return {ok=true}end
move.to=function()enemy.distance=3;return {ok=true}end
combat.attack=function()enemy.alive=false;return {ok=true}end
`, `assert(charged_at==nil,"charged after the target moved inside the safe range");assert(result.target_dead,"ordinary melee did not finish the encounter")`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := lua.NewState()
			defer state.Close()
			if err := state.DoString(setup + tc.extra + "\nlocal function engage()\n" + string(source) + "\nend;result=engage();\n" + tc.check); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestDuoCombatHealingPotionRespectsHealthAndNativeCooldown(t *testing.T) {
	source, err := os.ReadFile("../../scripts/duo-combat.lua")
	if os.IsNotExist(err) {
		t.Skip("Duo controller is outside the standalone SDK")
	}
	if err != nil {
		t.Fatal(err)
	}
	const setup = `
clock=0;uses=0;initial_health=30;cooldown=0;level=8
duo_target="attacker";duo_mage=false
duo_cached_spells={["Battle Shout"]=false,["Thunder Clap"]=false,["Victory Rush"]=false,["Rend"]=false,["Heroic Strike"]=false}
enemy={guid="attacker",alive=true,lootable=false,distance=3,x=3,y=0,z=0}
function now()return clock end
function wait(s)clock=clock+s*1000 end
function await(r)return r end
me={guid=function()return "me"end,level=function()return level end,alive=function()return true end,
    in_combat=function()return true end,auras=function()return {}end,
    power=function()return {current=0,max=1000}end,
    health=function()return {current=uses>0 and 100 or initial_health,max=100}end,
    position=function()return {x=0,y=0,z=0}end}
units={get=function()return enemy end,engaged=function()return {enemy}end,nearby=function()return {enemy}end}
spells={known=function()return false end}
items={list=function()return {{entry=118,guid="potion"}}end,cooldown=function()return cooldown end,
    use=function(item,target)assert(item=="potion" and target=="me");uses=uses+1;return {ok=true}end}
move={turn=function()return {ok=true}end,stop=function()return {ok=true}end}
combat={attack=function()enemy.alive=false;return {ok=true}end,stop=function()return {ok=true}end}
`
	for _, tc := range []struct{ name, extra, check string }{
		{"ready low health", ``, `assert(uses==1 and #result.potions==1);assert(result.potions[1].after.current>result.potions[1].before.current)`},
		{"stronger healing first", `items.list=function()return {{entry=118,guid="minor"},{entry=858,guid="lesser"}}end;items.use=function(guid,target)assert(guid=="lesser" and target=="me");uses=uses+1;return {ok=true}end`, `assert(uses==1 and result.potions[1].item==858)`},
		{"level twelve healing potion first", `level=18;items.list=function()return {{entry=118,guid="minor"},{entry=929,guid="healing"},{entry=858,guid="lesser"}}end;items.use=function(guid,target)assert(guid=="healing" and target=="me");uses=uses+1;return {ok=true}end`, `assert(uses==1 and result.potions[1].item==929)`},
		{"unlearned potion level falls back", `level=11;items.list=function()return {{entry=929,guid="healing"},{entry=858,guid="lesser"}}end;items.use=function(guid,target)assert(guid=="lesser" and target=="me");uses=uses+1;return {ok=true}end`, `assert(uses==1 and result.potions[1].item==858)`},
		{"strongest cooldown falls back", `level=18;items.list=function()return {{entry=929,guid="healing"},{entry=858,guid="lesser"}}end;items.cooldown=function(guid)return guid=="healing" and 2000 or 0 end;items.use=function(guid,target)assert(guid=="lesser" and target=="me");uses=uses+1;return {ok=true}end`, `assert(uses==1 and result.potions[1].item==858)`},
		{"emergency threshold acts before forty five percent", `initial_health=55`, `assert(uses==1 and #result.potions==1)`},
		{"sixty percent threshold boundary", `initial_health=60`, `assert(uses==0 and #result.potions==0)`},
		{"timed cooldown", `cooldown=2000`, `assert(uses==0 and #result.potions==0)`},
		{"combat locked", `cooldown=-1`, `assert(uses==0 and #result.potions==0)`},
		{"healthy", `initial_health=90`, `assert(uses==0 and #result.potions==0)`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := lua.NewState()
			defer state.Close()
			if err := state.DoString(setup + tc.extra + "\nlocal function engage()\n" + string(source) + "\nend;result=engage();\n" + tc.check); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestDuoQuestObjectPreservesNativeAcknowledgements(t *testing.T) {
	source, err := os.ReadFile("../../scripts/duo-quest.lua")
	if os.IsNotExist(err) {
		t.Skip("Duo controller is outside the standalone SDK")
	}
	if err != nil {
		t.Fatal(err)
	}
	const setup = `
calls=0;duo_quest_kind="object";duo_quest_entry=55;duo_quest_id=37;duo_quest_action="accept"
target={guid="world-object",entry=55,type="questgiver",distance=3}
native={ok=true,data={quest=37}}
objects={find=function(entry,radius)assert(entry==55 and radius==12);return target end}
items={list=function()return {{guid="quest-item",entry=1972,starts_quest=184}}end}
quests={accept=function(guid,id)calls=calls+1;used_guid=guid;used_id=id;return native end,
    turn_in=function(guid,id,reward)calls=calls+1;used_guid=guid;used_id=id;used_reward=reward;return native end}
function await(r)return r end
`
	for _, tc := range []struct{ name, extra, check string }{
		{"object acceptance", ``, `assert(calls==1 and used_guid=="world-object" and used_id==37);assert(result.ok)`},
		{"object reward choice", `duo_quest_action="turn_in";duo_quest_reward=2`, `assert(calls==1 and used_reward==2 and result.ok)`},
		{"native refusal", `native={ok=false,error={code="quest_not_available"}}`, `assert(calls==1 and not result.ok and result.error.code=="quest_not_available")`},
		{"out of range", `target.distance=6`, `assert(calls==0 and not result.ok and result.error.code=="out_of_range")`},
		{"missing object", `target=nil`, `assert(calls==0 and not result.ok and result.error.code=="object_not_found")`},
		{"wrong object type", `target.type="chest"`, `assert(calls==0 and not result.ok and result.error.code=="wrong_object_type")`},
		{"carried quest starter", `duo_quest_kind="item";duo_quest_entry=1972;duo_quest_id=184`, `assert(calls==1 and used_guid=="quest-item" and used_id==184 and result.ok)`},
		{"different quest starter", `duo_quest_kind="item";duo_quest_entry=1972;duo_quest_id=999`, `assert(calls==0 and not result.ok and result.error.code=="quest_item_not_found")`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := lua.NewState()
			defer state.Close()
			if err := state.DoString(setup + tc.extra + "\nlocal function interact()\n" + string(source) + "\nend;result=interact();\n" + tc.check); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestDuoRecoveryWaitRequiresObservedSicknessExpiry(t *testing.T) {
	source, err := os.ReadFile("../../scripts/duo-recovery-wait.lua")
	if os.IsNotExist(err) {
		t.Skip("Duo controller is outside the standalone SDK")
	}
	if err != nil {
		t.Fatal(err)
	}
	const setup = `
clock=0;expires=60000;alive=true;attacked=false;permanent=false;duo_recovery_budget_s=65
function now()return clock end
function wait(s)clock=clock+s*1000 end
me={alive=function()return alive end,in_combat=function()return attacked end,
    auras=function()if permanent or clock<expires then return {{spell=15007,seconds_left=(expires-clock)/1000}} end;return {}end}
units={engaged=function()return {}end}
`
	for _, tc := range []struct{ name, extra, check string }{
		{"one minute sickness", ``, `assert(result.ok and clock>=60000 and #me.auras()==0)`},
		{"already clear", `expires=0`, `assert(result.ok and clock==0)`},
		{"attacked", `attacked=true`, `assert(not result.ok and result.error.code=="attacked" and clock==0 and #me.auras()==1)`},
		{"dead", `alive=false`, `assert(not result.ok and result.error.code=="dead_during_recovery_wait")`},
		{"unexpired aura", `permanent=true;duo_recovery_budget_s=3`, `assert(not result.ok and result.error.code=="recovery_wait_timeout" and clock==3000)`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := lua.NewState()
			defer state.Close()
			if err := state.DoString(setup + tc.extra + "\nlocal function recover()\n" + string(source) + "\nend;result=recover();\n" + tc.check); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestDuoCombatStanceRefusal(t *testing.T) {
	source, err := os.ReadFile("../../scripts/duo-combat.lua")
	if os.IsNotExist(err) {
		t.Skip("Duo controller is outside the standalone SDK")
	}
	if err != nil {
		t.Fatal(err)
	}
	const setup = `
clock=0;attempts=0;fallbacks=0;attacks=0;duo_target="enemy";duo_mage=false
duo_cached_spells={["Battle Shout"]=false,["Thunder Clap"]=false,["Revenge"]=false,
    ["Victory Rush"]={id=34428,cost=0},["Rend"]=false,["Heroic Strike"]={id=285,cost=150}}
enemy={guid="enemy",alive=true,attackable=true,lootable=false,distance=3,x=3,y=0,z=0,
    health=100,max_health=100,reaction="hostile",target="me",in_combat=true}
function now()return clock end
function wait(s)clock=clock+s*1000 end
function await(r)return r end
me={guid=function()return "me"end,level=function()return 18 end,alive=function()return true end,
    in_combat=function()return true end,position=function()return {x=0,y=0,z=0}end,
    health=function()return {current=100,max=100}end,power=function()return {current=1000,max=1000}end,
    auras=function()return {}end,stance=function()return "defensive_stance"end}
units={get=function()return enemy end,engaged=function()return {enemy}end,
    nearby=function()return {enemy}end,has_aura=function()return false end}
spells={known=function(id)return id==71 or id==285 or id==34428 end,find=function()return nil end,
    check=function()return {usable=true}end,cast=function(id)
        if id==34428 then attempts=attempts+1;return {ok=false,op="spells.cast",args={spell=id},error={code=refusal_code}}end
        assert(id==285);fallbacks=fallbacks+1;return {ok=true}
    end}
move={stop=function()return {ok=true}end,turn=function()return {ok=true}end}
combat={attack=function()attacks=attacks+1;if attacks==3 then enemy.alive=false end;return {ok=true}end,
    stop=function()return {ok=true}end}
items={list=function()return {}end}
`
	for _, tc := range []struct{ name, extra, check string }{
		{"native stance refusal", `refusal_code="only_shapeshift"`, `assert(attempts==1,"repeated a native stance refusal");assert(fallbacks==2);assert(#result.failures==1 and result.failures[1].code=="only_shapeshift")`},
		{"transient range refusal", `refusal_code="out_of_range"`, `assert(attempts==2,"blocked a transient range retry");assert(fallbacks==2 and #result.failures==2)`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := lua.NewState()
			defer state.Close()
			if err := state.DoString(setup + tc.extra + "\nlocal function engage()\n" + string(source) + "\nend;result=engage();\n" + tc.check); err != nil {
				t.Fatal(err)
			}
		})
	}
}

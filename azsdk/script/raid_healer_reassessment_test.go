package script

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Use the real patient selector as well as the real healer branch. Observations
// are copies: changing the simulated world cannot update an earlier snapshot.
func healerReassessmentFixture(t *testing.T) string {
	t.Helper()
	path := os.Getenv("LEEROY_HEALER_POLICY_SOURCE")
	if path == "" {
		path = filepath.Join("..", "..", "scripts", "anubrekhan_tactics.lua")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	_, tail, ok := strings.Cut(string(raw), "    local function lowest_friend()")
	if !ok {
		t.Fatal("missing patient selector")
	}
	body, _, ok := strings.Cut(tail, "    local function maintain_pet(")
	if !ok {
		t.Fatal("missing patient selector boundary")
	}
	return "function select_current_patient()" + body + healerReassessmentBase
}

const healerReassessmentBase = `
function copy_observation(value)
    if not value then return nil end
    local observed={};for key,item in pairs(value) do observed[key]=item end
    return observed
end
local mutable_unit=unit
unit=function(guid) return copy_observation(mutable_unit(guid)) end
local observed_mana={type="mana",current=100,max=100}
me.power=function() return copy_observation(observed_mana) end
mana=observed_mana
class="paladin";clock=20000;own_hp=1
c.stationary=false
s.started_ms=1000;s.locust={cycles=0,active=false,complete=false,boss_known=true}
for _,friend in pairs(friends) do friend.alive=true;friend.health=100 end
friends.tank.health=95
friends.tank.x=position.x+42;friends.tank.y=position.y;friends.tank.z=position.z
missing.Rebirth=true
healing_actions={};maintenance_actions={};follow_count=0;patient_reads=0
lowest_friend=function() patient_reads=patient_reads+1;return select_current_patient() end
cast=function(name,guid)
    local observed=unit(guid)
    healing_actions[#healing_actions+1]={name=name,target=guid,at_ms=clock,
        health=observed and observed.health,alive=observed and observed.alive}
    return false
end
refresh=function(name,guid)
    maintenance_actions[#maintenance_actions+1]={name=name,target=guid}
    return false
end
aura=function(guid,name)
    if name=="Lifebloom" then return {name=name,stacks=3} end
    if name=="Rejuvenation" then return {name=name} end
end
function has_heal(name,guid)
    for _,action in ipairs(healing_actions) do
        if action.name==name and (not guid or action.target==guid) then return true end
    end
    return false
end
function has_maintenance(name,guid)
    for _,action in ipairs(maintenance_actions) do
        if action.name==name and action.target==guid then return true end
    end
    return false
end
function no_direct_heals()
    for _,action in ipairs(healing_actions) do
        if action.name~="Divine Illumination" and action.name~="Divine Plea" then return false end
    end
    return true
end
act.approach=function(args)
    assert(args.unit=="tank" and args.range==32 and args.timeout==4)
    follow_count=follow_count+1;clock=clock+4000
    if not fail_follow then position.x=position.x+12 end
    if after_move then after_move() end
    if fail_follow then return {ok=false,error={code="route_unreachable"}} end
    return {ok=true}
end
function decision_tick()
    power=me.power();healer_tick()
end
`

func TestRaidHealerReassessesAfterFollowing(t *testing.T) {
	base := healerReassessmentFixture(t)
	cases := []struct{ name, setup, check string }{
		{"PaladinSeesNewTankInjury", `after_move=function() friends.tank.health=40 end`,
			`assert(has_heal("Holy Shock","tank"),"missed tank injury during movement")`},
		{"PriestSeesNewTankInjury", `class="priest";after_move=function() friends.tank.health=20 end`,
			`assert(has_heal("Guardian Spirit","tank") and has_heal("Power Word: Shield","tank"))`},
		{"DruidSeesNewTankInjury", `class="druid";after_move=function() friends.tank.health=30 end`,
			`assert(has_heal("Swiftmend","tank"))`},
		{"PaladinDoesNotHealRecoveredPatient", `friends.tank.health=40;after_move=function() friends.tank.health=100 end`,
			`assert(no_direct_heals(),"spent a direct heal using the old health snapshot")`},
		{"PriestDoesNotShieldRecoveredPatient", `class="priest";friends.tank.health=20;after_move=function() friends.tank.health=100 end`,
			`assert(no_direct_heals())`},
		{"DruidDoesNotSwiftmendRecoveredPatient", `class="druid";friends.tank.health=20;after_move=function() friends.tank.health=100 end`,
			`assert(no_direct_heals())`},
		{"NewCriticalPatientGetsTriage", `after_move=function() friends.off.health=10 end`,
			`assert(has_heal("Holy Shock","off"),"retained the old patient despite a new emergency")`},
		{"DeadPatientIsReplaced", `friends.off.health=10;after_move=function() friends.off.alive=false;friends.off.health=0;friends.priest.health=30 end`,
			`assert(has_heal("Holy Shock","priest"));for _,action in ipairs(healing_actions) do assert(action.target~="off","submitted a heal to the dead patient") end`},
		{"DeadMainUsesLivingOffTank", `after_move=function() friends.tank.alive=false;friends.tank.health=0;friends.off.health=35 end`,
			`assert(has_heal("Holy Shock","off") and has_maintenance("Beacon of Light","off"));for _,action in ipairs(healing_actions) do assert(action.target~="tank") end`},
		{"UnobservedPatientIsReplaced", `friends.off.health=10;after_move=function() friends.off=nil;friends.priest.health=30 end`,
			`assert(has_heal("Holy Shock","priest"));for _,action in ipairs(healing_actions) do assert(action.target~="off") end`},
		{"NoLivingPatientSkipsHealing", `friends.tank.health=20;after_move=function() for _,friend in pairs(friends) do friend.alive=false;friend.health=0 end end`,
			`assert(#healing_actions==0 and #maintenance_actions==0,"healed after every patient became unavailable")`},
		{"FailedFollowStillReassessesNearbyPatient", `fail_follow=true;after_move=function() friends.off.health=10 end`,
			`assert(has_heal("Holy Shock","off"));assert(#records==1 and records[1].op=="healer_follow" and records[1].outcome.ok==false and records[1].outcome.error.code=="route_unreachable")`},
		{"NewManaNeedIsObserved", `after_move=function() mana.current=40;friends.tank.health=100 end`,
			`assert(has_heal("Divine Plea"),"retained old mana after following")`},
		{"RecoveredManaAvoidsUnneededUtility", `mana.current=40;after_move=function() mana.current=100;friends.tank.health=100 end`,
			`assert(not has_heal("Divine Plea") and not has_heal("Divine Illumination"))`},
		{"NewExposureEnablesExistingBurstPolicy", `after_move=function() units.has_aura=function(guid,id) return guid=="tank" and id==28786 end;units.auras=function(guid) return guid=="tank" and {{spell=28786,stacks=8}} or {} end end`,
			`assert(s.healer.burst.active and s.healer.burst.stacks==8 and has_heal("Holy Light","tank"));assert(not has_maintenance("Beacon of Light","tank"))`},
		{"InRangePatientKeepsExistingPolicy", `friends.tank.x=position.x+30;friends.tank.health=40`,
			`assert(follow_count==0 and patient_reads==1 and has_heal("Holy Shock","tank"))`},
	}
	for _, row := range cases {
		t.Run(row.name, func(t *testing.T) {
			healerPolicy(t, base+"\n"+row.setup+"\ndecision_tick()\n"+row.check)
		})
	}
}

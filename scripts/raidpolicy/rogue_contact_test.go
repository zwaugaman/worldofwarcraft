package raidpolicy

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/pthm/leeroy/azsdk/script"
)

func roguePolicy(t *testing.T) string {
	t.Helper()
	path := os.Getenv("LEEROY_MELEE_POLICY_SOURCE")
	if path == "" {
		path = "../anubrekhan_tactics.lua"
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	source := string(raw)
	between := func(begin, end string) string {
		_, tail, ok := strings.Cut(source, begin)
		if !ok {
			t.Fatal("missing source boundary", begin)
		}
		body, _, ok := strings.Cut(tail, end)
		if !ok {
			t.Fatal("missing source boundary", end)
		}
		return body
	}
	var helper, positioning string
	if strings.Contains(source, "-- BEGIN anchored rogue contact") {
		helper = between("-- BEGIN anchored rogue contact", "-- END anchored rogue contact")
		positioning = between("-- BEGIN melee contact actions", "-- END melee contact actions")
	} else {
		// Previous policies had no contact hold; evaluate their actual attack
		// positioning and rogue rotation as the negative control.
		helper = "local function rogue_contact() return true end"
		positioning = "if melee then\n" + between("                        if melee then\n", "                        if class==\"warrior\" then")
	}
	rotation := between("                        elseif class==\"rogue\" then", "                        elseif class==\"mage\" then")
	e := script.NewEngine(func(string, ...any) {}, nil)
	defer e.Close()
	if _, err := e.L.LoadString(source); err != nil {
		t.Fatal("whole controller syntax", err)
	}
	return rogueFixture + helper + "\nlocal function position_tick()\n" + positioning +
		"\nend\nlocal function action_tick()\nposition_tick()\n" + rotation + "\nend\n"
}

const rogueFixture = `
local class,me_guid="rogue","self"
local c={boss="boss",swarm_anchor={x=0,y=0}}
local s={locust={cycles=1}}
local target,melee,melee_range,swarm,nearby_scarabs="add",true,5,true,0
local observed={guid="add",alive=true,distance=12}
local calls,faces,attacks,stops={},0,0,0
local clock,points,face_hook=1000,nil,nil
local denied,native_refusals={},{}
function now() return clock end
function unit(guid) return observed end
function cast(name,guid)
    calls[#calls+1]={name=name,target=guid}
    if native_refusals[name] then return false,native_refusals[name] end
    return not denied[name]
end
function has_cast(name)
    for _,call in ipairs(calls) do if call.name==name then return true end end
    return false
end
function targeted()
    for _,call in ipairs(calls) do if call.target==target then return true end end
    return false
end
function aura() return nil end
me={combo_points=function() return points end}
combat={stop=function() stops=stops+1;return {id=stops,op="combat.stop",pending=true} end,
    attack=function() attacks=attacks+1;return {op="attack"} end}
move={face=function() faces=faces+1;return {op="face"} end}
function await(request)
    clock=clock+100
    if request.op=="face" and face_hook then face_hook() end
    return {ok=true}
end
`

func runRoguePolicy(t *testing.T, code string) {
	t.Helper()
	e := script.NewEngine(func(string, ...any) {}, nil)
	defer e.Close()
	if _, err := e.Eval(code); err != nil {
		t.Fatal(err)
	}
}

func TestAnchoredRogueContact(t *testing.T) {
	prefix := roguePolicy(t)
	cases := []struct{ name, setup, check string }{
		{"FarAddHoldsTargetedAttacksAndCooldowns", "", `action_tick();assert(faces==0 and attacks==0 and not targeted() and #calls==0 and stops==1 and s.rogue_contact_hold.target==target)`},
		{"NearbyAddKeepsOrdinaryRotation", `observed.distance=4`, `action_tick();assert(faces==1 and attacks==1 and has_cast("Sinister Strike") and has_cast("Blade Flurry") and stops==0)`},
		{"ExactExistingContactBoundaryIsAllowed", `observed.distance=5`, `action_tick();assert(has_cast("Sinister Strike"))`},
		{"NearbyAreaAttackRemainsUseful", `nearby_scarabs=3`, `action_tick();assert(has_cast("Fan of Knives") and has_cast("Blade Flurry") and not targeted() and attacks==0)`},
		{"RefusedAreaAttackDoesNotSpendOffensiveCooldowns", `nearby_scarabs=3;denied["Fan of Knives"]=true`, `action_tick();assert(#calls==1 and has_cast("Fan of Knives") and not targeted() and not has_cast("Blade Flurry"))`},
		{"AreaRefusalStillAllowsAnInReachTarget", `nearby_scarabs=3;denied["Fan of Knives"]=true;observed.distance=4`, `action_tick();assert(has_cast("Sinister Strike") and attacks==1)`},
		{"OutOfReachFinisherIsHeld", `points={target="add",points=5}`, `action_tick();assert(not targeted() and #calls==0)`},
		{"InReachFinisherIsPreserved", `points={target="add",points=5};observed.distance=4`, `action_tick();assert(has_cast("Slice and Dice") and not has_cast("Sinister Strike"))`},
		{"OrdinaryPhaseKeepsExistingMovementAndAttackPolicy", `swarm=false`, `action_tick();assert(attacks==1 and has_cast("Sinister Strike") and stops==0)`},
		{"UnanchoredStrategyKeepsExistingPolicy", `c.swarm_anchor=nil`, `action_tick();assert(attacks==1 and has_cast("Sinister Strike") and stops==0)`},
		{"OtherClassesKeepTheirContactPolicy", `class="warrior"`, `position_tick();assert(faces==1 and attacks==1 and stops==0)`},
		{"RangedPositioningKeepsItsExistingPolicy", `class="mage";melee=false`, `position_tick();assert(faces==0 and attacks==0 and stops==0)`},
		{"ExistingConfiguredContactDistanceIsReused", `melee_range=9;observed.distance=8`, `action_tick();assert(has_cast("Sinister Strike") and attacks==1)`},
		{"UnknownTargetDoesNotStartMelee", `observed=nil`, `action_tick();assert(attacks==0 and #calls==0)`},
		{"WrongGuidDoesNotStartMelee", `observed.guid="different";observed.distance=4`, `action_tick();assert(attacks==0 and #calls==0)`},
		{"DeadTargetDoesNotStartMelee", `observed.alive=false;observed.distance=4`, `action_tick();assert(attacks==0 and #calls==0)`},
		{"UnknownDistanceIsHeld", `observed.distance=nil`, `action_tick();assert(attacks==0 and #calls==0 and s.rogue_contact_hold.distance==nil)`},
		{"InvalidDistanceIsHeld", `observed.distance=0/0`, `action_tick();assert(attacks==0 and #calls==0 and s.rogue_contact_hold.distance==nil)`},
		{"NegativeDistanceIsHeld", `observed.distance=-1`, `action_tick();assert(attacks==0 and #calls==0)`},
		{"StopIsNotRepeatedWhileHolding", "", `action_tick();action_tick();assert(stops==1 and attacks==0)`},
		{"NativeStopRefusalStaysFalseAndIsNotReplayed", `combat.stop=function() stops=stops+1;return {ok=false,error={code="not_connected"}} end`, `action_tick();action_tick();assert(stops==1 and s.rogue_contact_hold.stop_request.ok==false and s.rogue_contact_hold.stop_request.error.code=="not_connected" and attacks==0)`},
		{"TargetEnteringContactResumesImmediately", "", `action_tick();observed.distance=4;action_tick();assert(attacks==1 and has_cast("Sinister Strike") and s.rogue_contact_hold==nil)`},
		{"PhaseEndResumesOrdinaryPolicy", "", `action_tick();swarm=false;action_tick();assert(attacks==1 and s.rogue_contact_hold==nil)`},
		{"TargetLeavingDuringFacingDoesNotStartAttack", `observed.distance=4;face_hook=function() observed.distance=12 end`, `action_tick();assert(faces==1 and attacks==0 and #calls==0 and stops==1)`},
		{"NextCycleCreatesANewHold", "", `action_tick();s.locust.cycles=2;action_tick();assert(stops==2)`},
	}
	for _, row := range cases {
		t.Run(row.name, func(t *testing.T) {
			runRoguePolicy(t, prefix+row.setup+"\n"+row.check)
		})
	}
}

func TestNativeRogueContactReplay(t *testing.T) {
	prefix := roguePolicy(t)
	raw, err := os.ReadFile(filepath.Join("..", "testdata", "native_rogue_contact.json"))
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Source struct{ SHA256 string }
		Count  int `json:"stable_bracketing_cases"`
		Cases  []struct {
			At       int64 `json:"at_ms"`
			Target   string
			Distance float64 `json:"distance_yards"`
			Outcome  struct {
				OK    *bool
				Error struct{ Code string }
			}
			Before struct {
				At     int64 `json:"game_ms"`
				Active *bool
				Cycle  int
			} `json:"phase_before"`
			After struct {
				At     int64 `json:"game_ms"`
				Active *bool
				Cycle  int
			} `json:"phase_after"`
		}
	}
	if err := json.Unmarshal(raw, &fixture); err != nil {
		t.Fatal(err)
	}
	if hash, err := hex.DecodeString(fixture.Source.SHA256); err != nil || len(hash) != 32 || fixture.Count == 0 || fixture.Count != len(fixture.Cases) {
		t.Fatal("missing provenance or inconsistent case count")
	}
	for _, row := range fixture.Cases {
		t.Run(fmt.Sprintf("request_%d", row.At), func(t *testing.T) {
			if row.Target == "" || row.Outcome.OK == nil || *row.Outcome.OK || row.Outcome.Error.Code != "out_of_range" ||
				math.IsNaN(row.Distance) || math.IsInf(row.Distance, 0) || row.Distance <= 5 || row.Before.At > row.At || row.After.At < row.At ||
				row.Before.Active == nil || !*row.Before.Active || row.After.Active == nil || !*row.After.Active || row.Before.Cycle != row.After.Cycle {
				t.Fatal("invalid recorded failure or phase bracket")
			}
			setup := fmt.Sprintf("target=%q;observed.guid=target;observed.distance=%.17g;s.locust.cycles=%d;native_refusals[\"Sinister Strike\"]=\"out_of_range\";", row.Target, row.Distance, row.Before.Cycle)
			runRoguePolicy(t, prefix+setup+`action_tick();assert(not targeted() and faces==0 and attacks==0 and #calls==0,"attempted unreachable melee while anchored")`)
		})
	}
}

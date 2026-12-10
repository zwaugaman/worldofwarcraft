package session

import (
	"os"
	"testing"

	lua "github.com/yuin/gopher-lua"
)

// Run the actual controller with a deterministic clock and observed party state.
// These reproduce the missing acceptance path and healer/add positioning losses.
func TestDeadminesControllerRecoveryAndSpacing(t *testing.T) {
	source, err := os.ReadFile("../../scripts/deadmines_driver.lua")
	if os.IsNotExist(err) {
		t.Skip("Deadmines exercise is outside the standalone SDK")
	}
	if err != nil {
		t.Fatal(err)
	}
	const base = `
clock=0; alive=true; class="mage"; members={}; foes={}; observed={}; attacks={}; res_casts=0; approaches=0
deadmines_config={owner="test",leader="me",healer="healer",end_at_ms=0,closing_seconds=1,advance=false}
function now() return clock end
function simulation_speed() return 8 end
function wait(s) clock=clock+s*1000; assert(clock<10000,"unbounded controller") end
function active_window()
 deadmines_config.end_at_ms=10000
 function wait(s) clock=clock+s*1000;if clock>=800 then deadmines_owner=nil end;assert(clock<10000) end
end
function await(r) return r end
function ok() return {ok=true} end
task={spawn=function(_,fn) fn() end}
me={class=function() return class end,guid=function() return "me" end,alive=function() return alive end,
    ghost=function() return false end,in_combat=function() return false end,position=function() return {x=0,y=0,z=0} end}
talents={points=function() return 0 end}
spells={find=function() return nil end,check=function() return {usable=true} end,
    stop_casting=function() end,stop_auto_repeat=function() end,cooldown=function() return 0 end}
units={get=function(id) return observed[id] end,threats=function() return foes end}
group={info=function() return {members=members} end}
act={hp=function() return 1 end,mana=function() return 1 end,buff=ok,
    dist=function(x,y,z) local p=me.position();return math.sqrt((x-p.x)^2+(y-p.y)^2+((z or p.z)-p.z)^2) end,
    approach=function(o) approaches=approaches+1;return {ok=true} end}
combat={stop=function() end,attack=function(id) attacks[#attacks+1]=id end}
move={face=function() end}
death={accept_res=function() return {ok=false,error={code="no_offer"}} end}
events={seq=function() return 0 end,query=function() return {} end}
`
	for _, tc := range []struct{ name, setup, check string }{
		{"accept delayed resurrection", `alive=false;death.accept_res=function() if clock>=500 then alive=true;return {ok=true} end;return {ok=false,error={code="no_offer"}} end`,
			`assert(alive and deadmines_state.done and deadmines_state.actions==1)`},
		{"paladin resurrects dead healer", `class="paladin";members={{guid="healer",alive=false,in_range=true,health={current=0,max=100}}};spells.find=function(name) if name=="Redemption" then return {id=7328} end end;act.cast=function(id,target) assert(id==7328 and target=="healer");res_casts=res_casts+1;members[1].alive=true;members[1].health.current=100;return {ok=true} end`,
			`assert(res_casts==1 and deadmines_state.resurrections==1)`},
		{"healer stays outside melee cluster", `active_window();class="priest";deadmines_config.leader="tank";members={{guid="tank",alive=true,in_range=true,distance=21,position={z=0},health={current=100,max=100}}}`, `assert(approaches==0)`},
		{"healer follows at casting distance", `active_window();class="priest";deadmines_config.leader="tank";members={{guid="tank",alive=true,in_range=true,distance=30,position={z=0},health={current=100,max=100}}};act.approach=function(o) assert(o.unit=="tank" and o.range==20);approaches=approaches+1;members[1].distance=20;return {ok=true} end`, `assert(approaches==1)`},
		{"healer rejoins tank on another floor", `active_window();class="priest";deadmines_config.leader="tank";members={{guid="tank",alive=true,in_range=true,distance=17,position={z=-15},health={current=100,max=100}}};act.approach=function(o) assert(o.unit=="tank" and o.range==6);approaches=approaches+1;members[1].position.z=0;return {ok=true} end`, `assert(approaches==1)`},
		{"closing healer forms up inside the entrance area", `class="priest";deadmines_config.leader="tank";members={{guid="tank",alive=true,in_range=true,distance=16,position={z=0},health={current=100,max=100}}};act.approach=function(o) assert(o.unit=="tank" and o.range==6);approaches=approaches+1;members[1].distance=6;return {ok=true} end`, `assert(approaches==1)`},
		{"tank waits for healer floor before another leg", `class="warrior";deadmines_config.advance=true;deadmines_config.point={x=20,y=0,z=0};members={{guid="healer",alive=true,in_range=true,distance=17,position={z=15}}};world={path=function() error("must not request another leg") end}`, `assert(deadmines_state.advance_legs==nil)`},
		{"new pull requires current route and sight", `class="warrior";deadmines_config.end_at_ms=500;deadmines_config.pull_allowed=true;deadmines_config.target="lower";observed.lower={guid="lower",alive=true,reaction="hostile",distance=10,z=-15,reachable=true,in_sight=true}`, `assert(#attacks==0)`},
		{"closing defense does not fall back to configured pull", `class="warrior";deadmines_config.target="fresh";deadmines_config.pull_allowed=true;deadmines_config.ending=true;observed.fresh={guid="fresh",alive=true,reaction="hostile",distance=2,z=0,reachable=true,in_sight=true}`, `assert(#attacks==0)`},
		{"fleeing target remains focused outside immediate threats", `class="warrior";deadmines_config.end_at_ms=500;observed.runner={guid="runner",alive=true,fleeing=true,distance=2};foes={observed.runner};combat.attack=function(id) attacks[#attacks+1]=id;foes={};if #attacks>=2 then observed.runner.alive=false end end`, `assert(#attacks==2 and attacks[1]=="runner" and attacks[2]=="runner" and deadmines_state.focus_guid==nil)`},
		{"missing engaged target is not treated as killed", `class="warrior";deadmines_config.advance=true;deadmines_config.point={x=20,y=0,z=0};deadmines_config.closing_seconds=7;foes={{guid="runner",alive=true,distance=2}};combat.attack=function(id) attacks[#attacks+1]=id;foes={} end`, `assert(#attacks==1 and deadmines_state.target_attention and not deadmines_state.advance_legs)`},
		{"native kill event resolves missing engaged target", `class="warrior";foes={{guid="runner",alive=true,distance=2}};combat.attack=function(id) attacks[#attacks+1]=id;foes={} end;events.query=function() if #attacks>0 then return {{data={victim={guid="runner"}}}} end;return {} end`, `assert(#attacks==1 and not deadmines_state.focus_guid and not deadmines_state.target_attention)`},
		{"cached party observations avoid rich metadata and geometry", `active_window();class="priest";deadmines_config.leader="tank";deadmines_config.roster_guids="me,tank";group.info=function() error("rich group query forbidden") end;units.get=function() error("rich unit query forbidden") end;units.observe=function(id) return {health=100,max_health=100,player_flags=0,unit_flags=0,distance=21,position={x=21,y=0,z=0}} end`, `assert(approaches==0 and not deadmines_state.failures.Redemption)`},
		{"missing cached health does not request resurrection", `class="paladin";deadmines_config.roster_guids="me,unknown";units.observe=function() return {position={x=2,y=0,z=0},distance=2} end;spells.find=function(name) if name=="Redemption" then error("unknown health must not be treated as dead") end end`, `assert(not deadmines_state.resurrections)`},
		{"cached health without player state does not establish living party", `class="warrior";deadmines_config.end_at_ms=500;deadmines_config.advance=true;deadmines_config.point={x=20,y=0,z=0};deadmines_config.roster_guids="me,healer";units.observe=function() return {health=100,max_health=100,distance=2,position={x=2,y=0,z=0}} end;world={path=function() error("missing player state cannot establish readiness") end}`, `assert(not deadmines_state.advance_legs)`},
		{"sparse raw cache can use a positive party frame observation", `class="warrior";deadmines_config.end_at_ms=5000;deadmines_config.advance=true;deadmines_config.point={x=20,y=0,z=0};deadmines_config.roster_guids="me,healer";units.observe=function() return {health=100,max_health=100,distance=2,position={x=2,y=0,z=0}} end;units.get=function() error("party frame fallback needs no route annotation") end;members={{guid="healer",alive=true,in_range=true,distance=2,position={x=2,y=0,z=0},health={current=100,max=100}}};world={path=function() deadmines_config.advance=false;return {ok=false,error={code="test_route_end"}} end}`, `assert(deadmines_state.failures["advance_path:test_route_end"]==1)`},
		{"sparse party fields share one frame read per sample", `active_window();class="warrior";frame_reads=0;deadmines_config.advance=true;deadmines_config.point={x=20,y=0,z=0};deadmines_config.roster_guids="me,a,b,c,d";units.observe=function() return {health=100,max_health=100,distance=2,position={x=2,y=0,z=0}} end;for _,g in ipairs({"a","b","c","d"}) do members[#members+1]={guid=g,alive=true,in_range=true,distance=2,position={x=2,y=0,z=0},health={current=100,max=100}} end;group.info=function() frame_reads=frame_reads+1;return {members=members} end;world={path=function() deadmines_config.advance=false;return {ok=false,error={code="test_route_end"}} end}`, `assert(frame_reads==1 and deadmines_state.failures["advance_path:test_route_end"]==1)`},
		{"local deadline returns toward entrance despite stale supervisor goal", `class="warrior";deadmines_config.advance=true;deadmines_config.point={x=20,y=0,z=0};world={path=function(x,y,z) assert(x==-16.4 and y==-383.07 and z==61.78);deadmines_config.advance=false;return {ok=false,error={code="test_route_end"}} end}`, `assert(deadmines_state.failures["advance_path:test_route_end"]==1)`},
		{"already within arrival tolerance is not a no progress stall", `class="warrior";me.position=function() return {x=-19.2,y=-382.1,z=61.2} end;deadmines_config.advance=true;deadmines_config.point={x=20,y=0,z=0};world={path=function() error("already at the entrance within tolerance") end}`, `assert(deadmines_state.arrival and not deadmines_state.stall and not deadmines_state.advance_legs)`},
		{"horizontal arrival does not certify a different floor", `class="warrior";me.position=function() return {x=-19.2,y=-382.1,z=55} end;deadmines_config.advance=true;deadmines_config.point={x=20,y=0,z=0};world={path=function() deadmines_config.advance=false;return {ok=false,error={code="wrong_floor"}} end}`, `assert(not deadmines_state.arrival and deadmines_state.failures["advance_path:wrong_floor"]==1)`},
		{"relinquished controller does not stop the next owner's actions", `revoked_stops=0;combat.stop=function() if deadmines_owner~="test" then revoked_stops=revoked_stops+1 end end;spells.stop_casting=combat.stop;spells.stop_auto_repeat=combat.stop;function wait(s) clock=clock+s*1000;if clock>=500 then deadmines_owner="replacement" end;assert(clock<10000) end`, `assert(deadmines_owner=="replacement" and revoked_stops==0)`},
		{"route query crossing the deadline does not start the old leg", `class="warrior";deadmines_config.end_at_ms=500;deadmines_config.advance=true;deadmines_config.point={x=20,y=0,z=0};world={path=function() clock=clock+600;return {ok=true,data={waypoints={{x=12,y=0,z=0}}}} end};act.go_to=function() error("expired active route must not move") end;function wait(s) clock=clock+s*1000;if deadmines_state and deadmines_state.cancelled_plan then deadmines_config.advance=false end;assert(clock<10000) end`, `assert(deadmines_state.cancelled_plan and not deadmines_state.advance_legs)`},
		{"full wipe performs one corpse run after real time warmup", `alive=false;ghost=false;releases=0;recoveries=0;deadmines_config.wipe_recover=true;me.ghost=function() return ghost end;death.release=function() releases=releases+1;ghost=true;return {ok=true} end;death.corpse=function() return {ok=true,data={x=1,y=2,z=3}} end;world={path=function() return {ok=true} end};await=function(r,seconds) if seconds==240 then warmed=true end;return r end;act.recover=function(o) assert(warmed and o.max_attempts==1 and not o.allow_spirit_fallback and not o.rest);recoveries=recoveries+1;alive=true;ghost=false;return {ok=true} end;function wait(s) clock=clock+s*1000;if deadmines_state.recovery and deadmines_state.recovery.finished_ms then deadmines_owner=nil end;assert(clock<10000) end`, `assert(releases==1 and recoveries==1 and deadmines_state.recovery.alive)`},
		{"uncertain release is observed without duplicate mutation", `alive=false;releases=0;deadmines_config.wipe_recover=true;death.release=function() releases=releases+1;return {ok=false,error={code="wait_timeout"}} end;function wait(s) clock=clock+s*1000;if deadmines_state.recovery and deadmines_state.recovery.finished_ms then deadmines_owner=nil end;assert(clock<10000) end`, `assert(releases==1 and deadmines_state.recovery.release.error.code=="wait_timeout")`},
		{"tank picks up healer attacker", `class="warrior";foes={{guid="add",alive=true,target="healer",distance=2}}`, `assert(attacks[1]=="add" and deadmines_state.rescuing=="add")`},
		{"short route leg requires real arrival", `class="warrior";deadmines_config.end_at_ms=5000;deadmines_config.advance=true;deadmines_config.point={x=20,y=0,z=0};world={path=function() return {ok=true,data={waypoints={{x=12,y=0,z=0}}}} end};act.dist=function(x,y,z) return x end;act.go_to=function(o) assert(o.tolerance==3 and o.vertical_tolerance==3);deadmines_config.advance=false;return {ok=true} end`, `assert(deadmines_state.stall and deadmines_state.stall.reason=="successful_leg_without_progress")`},
		{"curved prefix must leave arrival radius", `class="warrior";deadmines_config.end_at_ms=5000;pos={x=0,y=0,z=0};me.position=function() return pos end;deadmines_config.advance=true;deadmines_config.point={x=0,y=20,z=0};world={path=function() return {ok=true,data={waypoints={{x=5,y=0,z=0},{x=0,y=0,z=0},{x=0,y=20,z=0}}}} end};act.dist=function(x,y,z) return math.sqrt((x-pos.x)^2+(y-pos.y)^2+((z or pos.z)-pos.z)^2) end;act.go_to=function(o) assert(act.dist(o.x,o.y,o.z)>=6 and o.y<=14 and o.tolerance==3);pos={x=o.x,y=o.y,z=o.z};deadmines_config.advance=false;return {ok=true} end`, `assert(deadmines_state.advance_legs==1 and not deadmines_state.stall)`},
		{"gameplay waits for preparation barrier", `deadmines_config.go=false;function wait(s) clock=clock+s*1000;if clock>=600 then deadmines_config.go=true end;assert(clock<10000) end`, `assert(deadmines_state.started_ms>=600 and deadmines_state.done)`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := lua.NewState()
			defer state.Close()
			for _, code := range []string{base, tc.setup, string(source), tc.check} {
				if err := state.DoString(code); err != nil {
					t.Fatal(err)
				}
			}
		})
	}
}

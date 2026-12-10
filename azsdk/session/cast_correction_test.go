package session

import "testing"

func TestCastUsableNominalRangeTriesServerFirst(t *testing.T) {
	actWorld(t, actBase+`
    spells.check=function() return {usable=true,range_yards=20,distance_yards=31.78958185708704,
      nominal_range_exceeded=true,facing=false,target_valid=true,in_sight=true} end
    units.get=function() return {guid="friend",reaction="friendly",x=31.8,y=0,z=0} end
    world.los_spot=function() error("nominal range must not preempt a usable native cast") end
    move.face=function() error("friendly Holy Shock does not require facing") end
    spells.cast=function(id,guid) assert(id==48825 and guid=="friend");return {ok=true,data={spell=id}} end
  `, `
    r=act.cast(48825,"friend",{approach=true,max_move_yards=8})
    assert(r.ok and r.data.attempts==1 and #moves==0 and #r.data.corrections==0)
    assert(r.data.check.nominal_range_exceeded and r.data.action.spell==48825)
  `)
}

func TestCastServerRefusalApproachesOnce(t *testing.T) {
	for _, code := range []string{"out_of_range", "line_of_sight"} {
		t.Run(code, func(t *testing.T) {
			actWorld(t, actBase+`
        casts,plans=0,0
        spells.check=function() return {usable=true,range_yards=30,facing=false} end
        units.get=function() return {x=35,y=0,z=0} end
        move.face=function() error("range/LOS refusal does not establish a facing requirement") end
        world.los_spot=function(x,y,z,range,walk)
          plans=plans+1;assert(casts==1 and plans==1 and range==29 and walk==8)
          return {ok=true,data={x=6,y=0,z=0,walk=6}}
        end
        spells.cast=function()
          casts=casts+1
          if casts==1 then return {ok=false,error={code="`+code+`",message="native refusal"}} end
          assert(#moves==1);return {ok=true,data={spell=48825}}
        end
      `, `
        r=act.cast(48825,"friend",{approach=true,max_move_yards=8})
        assert(r.ok and casts==2 and plans==1 and r.data.attempts==2)
        assert(#r.data.corrections==1 and r.data.corrections[1]=="approach")
        assert(r.data.action.spell==48825)
      `)
		})
	}
}

const castApproachWorld = actBase + fastClock + `
  casts,plans,stops=0,0,0
  spells.check=function() return {usable=true,range_yards=30} end
  spells.cast=function()
    casts=casts+1
    if casts==1 then return {ok=false,error={code="out_of_range",message="native refusal"}} end
    return {ok=true,data={spell=133}}
  end
  units.get=function() return {x=35,y=0,z=0} end
  world.los_spot=function(x,y,z,range,walk)
    plans=plans+1;assert(casts==1 and walk==8)
    return {ok=true,data={x=6,y=0,z=0,walk=6}}
  end
  move.stop=function() stops=stops+1;return {ok=true} end
`

func TestCastApproachKeepsOneRetryAndOneDeadline(t *testing.T) {
	for _, tc := range []struct{ name, stubs, body string }{
		{"second range refusal", `spells.cast=function() casts=casts+1;return {ok=false,error={code="out_of_range",message="still out of range"}} end`, `
      r=act.cast(133,"mob",{approach=true,max_move_yards=8})
      assert(not r.ok and r.error.code=="out_of_range" and casts==2 and plans==1 and #moves==1)
      assert(r.data.attempts==2 and #r.data.corrections==1)
    `},
		{"second facing refusal", `spells.cast=function() casts=casts+1;return {ok=false,error={code=casts==1 and "out_of_range" or "unit_not_infront",message="refused"}} end`, `
      r=act.cast(133,"mob",{approach=true,max_move_yards=8})
      assert(not r.ok and r.error.code=="unit_not_infront" and casts==2 and plans==1 and not faced)
    `},
		{"required facing retained after approach", `spells.check=function() return {usable=false,reason="unit_not_infront",range_yards=30} end`, `
      r=act.cast(133,"mob",{approach=true,max_move_yards=8})
      assert(r.ok and casts==2 and plans==1 and faced==2)
      assert(#r.data.corrections==3 and r.data.corrections[1]=="face" and r.data.corrections[2]=="approach" and r.data.corrections[3]=="face")
    `},
		{"planner uses remaining deadline", `world.los_spot=function() plans=plans+1;clock=600;return {ok=true,data={x=6,y=0,z=0,walk=6}} end`, `
      r=act.cast(133,"mob",{approach=true,max_move_yards=8,max_time_s=0.5})
      assert(not r.ok and r.error.code=="cast_timeout" and casts==1 and plans==1 and #moves==0 and r.data.attempts==1)
    `},
		{"walk uses remaining deadline", `move.to=function() moves[#moves+1]={x=6};clock=600;return {ok=true} end`, `
      r=act.cast(133,"mob",{approach=true,max_move_yards=8,max_time_s=0.5})
      assert(not r.ok and r.error.code=="cast_timeout" and casts==1 and plans==1 and #moves==1 and stops==1 and r.data.attempts==1)
    `},
		{"stop uses remaining deadline", `move.stop=function() stops=stops+1;if stops==2 then clock=600 end;return {ok=true} end`, `
      r=act.cast(133,"mob",{approach=true,max_move_yards=8,max_time_s=0.5})
      assert(not r.ok and r.error.code=="cast_timeout" and casts==1 and plans==1 and #moves==1 and stops==2 and r.data.attempts==1)
    `},
		{"required facing can time out before first attempt", `spells.check=function() return {usable=false,reason="unit_not_infront"} end;move.face=function() clock=600;return {ok=true} end`, `
      r=act.cast(133,"mob",{approach=true,max_move_yards=8,max_time_s=0.5})
      assert(not r.ok and r.error.code=="cast_timeout" and casts==0 and plans==0 and r.data.attempts==0)
    `},
		{"late retry cannot report success", `spells.cast=function() casts=casts+1;if casts==1 then return {ok=false,error={code="out_of_range",message="refused"}} end;clock=600;return {ok=true} end`, `
      r=act.cast(133,"mob",{approach=true,max_move_yards=8,max_time_s=0.5})
      assert(not r.ok and r.error.code=="cast_timeout" and casts==2 and plans==1 and r.data.attempts==2)
    `},
		{"disappearing target", `units.get=function() return nil end`, `
      r=act.cast(133,"mob",{approach=true,max_move_yards=8})
      assert(not r.ok and r.error.code=="unit_gone" and casts==1 and plans==0 and #moves==0)
    `},
	} {
		t.Run(tc.name, func(t *testing.T) { actWorld(t, castApproachWorld+tc.stubs, tc.body) })
	}
}

func TestCastNativeRangeRefusalNeverMovesWithoutOptIn(t *testing.T) {
	for _, code := range []string{"out_of_range", "line_of_sight"} {
		t.Run(code, func(t *testing.T) {
			actWorld(t, actBase+`
        spells.cast=function() return {ok=false,error={code="`+code+`",message="native refusal"}} end
        world.los_spot=function() error("approach was not enabled") end
      `, `r=act.cast(133,"mob");assert(not r.ok and r.error.code=="`+code+`" and r.data.attempts==1 and #moves==0)`)
		})
	}
}

func TestCastApproachPlannerWaitIsBounded(t *testing.T) {
	actWorld(t, actBase+`
    spells.cast=function() return {ok=false,error={code="line_of_sight",message="native refusal"}} end
    units.get=function() return {x=35,y=0,z=0} end
    world.los_spot=function() return {id=9999,pending=true} end
  `, `
    r=act.cast(133,"mob",{approach=true,max_time_s=0.01})
    assert(not r.ok and r.error.code=="cast_timeout" and r.data.attempts==1 and #moves==0)
  `)
}

func TestCastApproachPreemptionLeavesNewOwnerUntouched(t *testing.T) {
	e, f := leaseEngine(t)
	evalMovement(t, e, `
    casts=0
    spells.cast=function() casts=casts+1;return {ok=false,error={code="out_of_range",message="native refusal"}} end
    units.get=function() return {x=35,y=0,z=0} end
    world.los_spot=function()
      events.wait("script.cast_plan_ready",2)
      return {ok=true,data={x=6,y=0,z=0,walk=6}}
    end
    task.spawn("caster",function() cast_result=act.cast(133,"mob",{approach=true}) end)
  `)
	e.CallTick()
	if owner, _ := f.control.snapshot(); owner == nil || owner.TaskID != 1 {
		t.Fatalf("caster did not retain its lease while planning: %+v", owner)
	}
	evalMovement(t, e, `
    task.spawn("urgent",function()
      urgent_result=move.with_control{priority="urgent",fn=function()
        events.emit("cast_plan_ready",{})
        events.wait("script.urgent_finished",2)
        return act.ok("urgent")
      end}
    end)
  `)
	e.CallTick()
	waitMovement(t, func() bool {
		e.CallTick()
		v, _ := e.Eval(`return cast_result~=nil`)
		return v == true
	})
	evalMovement(t, e, `assert(not cast_result.ok and cast_result.error.code=="preempted" and cast_result.data.attempts==1);assert(casts==1 and #moves==0 and urgent_result==nil)`)
	if owner, _ := f.control.snapshot(); owner == nil || owner.TaskID != 2 {
		t.Fatalf("cast cleanup disturbed the new movement owner: %+v", owner)
	}
	evalMovement(t, e, `events.emit("urgent_finished",{})`)
	e.CallTick()
	evalMovement(t, e, `assert(urgent_result.ok)`)
	if owner, _ := f.control.snapshot(); owner != nil {
		t.Fatalf("completed cast/correction left a lease behind: %+v", owner)
	}
}

func TestCastCorrectionBoundsAndEvidence(t *testing.T) {
	for _, tc := range []struct{ name, stubs, body string }{
		{"specific refusal", `spells.check=function() return {usable=false,reason="no_power",power_needed=30} end`, `r=act.cast(133,"mob");assert(not r.ok and r.error.code=="no_power" and r.data.attempts==0 and r.data.check.power_needed==30)`},
		{"foreign movement", `move._acquire=function() return {ok=false,error={code="movement_busy",message="owned"}} end;move.stop=function() error("must not stop") end`, `r=act.cast(133,"mob");assert(not r.ok and r.error.code=="movement_busy")`},
		{"friendly heal facing away", `spells.check=function() return {usable=true,facing=false,target_valid=true} end;move.face=function() error("Holy Light does not require facing") end;spells.cast=function(id,guid) assert(id==635 and guid=="friend");return {ok=true,data={spell=id}} end`, `r=act.cast(635,"friend");assert(r.ok and r.data.attempts==1 and #r.data.corrections==0 and r.data.action.spell==635)`},
		{"required initial facing", `spells.check=function() return {usable=false,reason="unit_not_infront",facing=false} end;local faced=false;move.face=function() faced=true;return {ok=true} end;spells.cast=function() assert(faced);return {ok=true} end`, `r=act.cast(133,"mob");assert(r.ok and r.data.attempts==1 and #r.data.corrections==1)`},
		{"required facing failure", `spells.check=function() return {usable=false,reason="unit_not_infront",facing=false} end;move.face=function() return {ok=false,error={code="not_facing",message="turn refused"}} end;spells.cast=function() error("must face this spell first") end`, `r=act.cast(133,"mob");assert(not r.ok and r.error.code=="not_facing" and r.data.attempts==0)`},
		{"bounded facing", `spells.cast=function() return {ok=false,error={code="unit_not_infront",message="moved"}} end`, `r=act.cast(133,"mob");assert(not r.ok and r.data.attempts==2 and #r.data.corrections==1)`},
		{"default never approaches", `spells.check=function() return {usable=false,reason="out_of_range"} end`, `r=act.cast(133,"mob");assert(not r.ok and r.error.code=="out_of_range" and #moves==0)`},
		{"approach limit", `spells.check=function() return {usable=false,reason="out_of_range",range_yards=30} end;spells.cast=function() return {ok=false,error={code="out_of_range",message="native range refusal"}} end;units.get=function() return {x=100,y=0,z=0} end;world.los_spot=function() return {ok=false,error={code="route_unreachable",message="none within max_walk"}} end`, `r=act.cast(133,"mob",{approach=true});assert(not r.ok and r.error.code=="move_limit" and r.data.attempts==1 and #moves==0)`},
		{"detour limit", `spells.check=function() return {usable=false,reason="out_of_range",range_yards=30} end;spells.cast=function() return {ok=false,error={code="out_of_range",message="native range refusal"}} end;units.get=function() return {x=35,y=0,z=0} end;world.los_spot=function() return {ok=false,error={code="route_unreachable",message="none within max_walk"}} end`, `r=act.cast(133,"mob",{approach=true});assert(not r.ok and r.error.code=="move_limit" and r.data.attempts==1 and #moves==0)`},
		{"explicit approach", `spells.check=function() return {usable=false,reason="out_of_range",range_yards=30} end;units.get=function() return {x=35,y=0,z=0} end;world.los_spot=function(x,y,z,range,walk) assert(range==29 and walk==10) return {ok=true,data={x=6,y=0,z=0,walk=6,distance=29,view=1}} end;casts=0;spells.cast=function() casts=casts+1;if casts==1 then return {ok=false,error={code="out_of_range",message="native range refusal"}} end;return {ok=true,data={spell=133}} end`, `r=act.cast(133,"mob",{approach=true});assert(r.ok and r.data.attempts==2 and #moves==1 and moves[1].x==6 and r.data.action.spell==133)`},
		{"failed path", `spells.check=function() return {usable=false,reason="line_of_sight"} end;spells.cast=function() return {ok=false,error={code="line_of_sight",message="native LOS refusal"}} end;units.get=function() return {x=5,y=0,z=0} end;world.los_spot=function() return {ok=false,error={code="route_unreachable",message="none within max_walk"}} end`, `r=act.cast(133,"mob",{approach=true});assert(not r.ok and r.data.attempts==1 and #moves==0)`},
		{"deadline", `spells.cast=function() return {id=9999,pending=true} end`, `r=act.cast(133,"mob",{max_time_s=0.01});assert(not r.ok and r.error.code=="cast_timeout" and r.data.attempts==1)`},
	} {
		t.Run(tc.name, func(t *testing.T) { actWorld(t, actBase+tc.stubs, tc.body) })
	}
}

package session

import "testing"

const portalSettleWorld = recoveryWorld + fastClock + `
  move._expect_transfer=function() end
  death.corpse=function() return {ok=true,data={x=100,y=0,z=0,instance=36,portal=true}} end
  death._portal_begin=function(map,seconds) assert(map==36 and seconds>0);return 42 end
  death._portal_ready=function(id) assert(id==42);return clock>=1000 end
  move.to=function() alive=true;return {ok=false,op="move.to",error={code="teleported",message="world position changed"}} end
  me.health=function() return {current=clock<1000 and 1 or 100,max=100} end
  me.gear=function() return clock<1000 and {broken={},empty={"main_hand"}} or {broken={},weapon={name="existing weapon"}} end
  stops=0
  move.stop=function()
    stops=stops+1
    if clock<1000 then return {ok=false,op="move.stop",error={code="moving",message="transfer is not settled"}} end
    return {ok=true}
  end
`

// Resurrection and the worldport acknowledgement can precede the destination
// self/inventory stream. Do not rest or publish the ghost's cached health/gear.
func TestPortalRecoveryWaitsForDestinationState(t *testing.T) {
	for _, helper := range []string{"act.recover()", "act.recover{rest=false}", "act.corpse_run()"} {
		t.Run(helper, func(t *testing.T) {
			actWorld(t, portalSettleWorld, `
        r=`+helper+`
        assert(r.ok, r.error and r.error.code)
        assert(clock>=1000 and r.data.health.current==100 and r.data.gear.weapon.name=="existing weapon")
        assert(reclaims==0 and spirits==0)
      `)
		})
	}
}

func TestPortalRecoverySettlementRetainsDeadlineAndCancellation(t *testing.T) {
	for _, tc := range []struct{ name, stubs, body string }{
		{"deadline", `death._portal_ready=function() return false end`, `
      r=act.recover{timeout_s=0.5,rest=false}
      assert(not r.ok and r.error.code=="recovery_timeout" and clock==500 and stops==0)
    `},
		{"lease invalidation", `move._check=function()
      if clock>=400 then return {ok=false,error={code="task_paused",message="recovery owner paused"}} end
      return {ok=true}
    end`, `
      r=act.recover{rest=false}
      assert(not r.ok and r.error.code=="task_paused" and clock==400 and stops==0)
    `},
		{"alive but unobserved", `death._portal_ready=function() return false end`, `
      r=act.recover{timeout_s=60,rest=false}
      assert(not r.ok and r.error.code=="not_ready" and clock>=30000 and clock<30201 and stops==0)
      assert(r.data.alive and r.data.health==nil and r.data.gear==nil)
    `},
		{"fallback cannot bypass settlement", `death._portal_ready=function() return false end`, `
      r=act.recover{timeout_s=60,rest=false,allow_spirit_fallback=true}
      assert(not r.ok and r.error.code=="not_ready" and stops==0)
      assert(r.data.health==nil and r.data.gear==nil)
    `},
		{"no resurrection", `move.to=function() return {ok=true} end`, `
      r=act.recover{timeout_s=60,rest=false}
      assert(not r.ok and r.error.code=="not_alive" and clock>=30000 and clock<30201)
    `},
	} {
		t.Run(tc.name, func(t *testing.T) {
			actWorld(t, portalSettleWorld+tc.stubs, tc.body+`;assert(reclaims==0 and spirits==0)`)
		})
	}
}

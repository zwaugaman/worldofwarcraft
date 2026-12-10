package session

import (
	"fmt"
	"testing"

	"github.com/pthm/leeroy/azsdk/script"
)

// Model a wall-time geometry worker while running the real Lua recovery helper.
// Advancing the fixture clock is deterministic; these tests neither sleep for a
// geometry budget nor change the process-wide simulation clock.
const recoveryGeometryWorld = recoveryWorld + fastClock + `
  rate,geometry_wall_s=4,4
  kind="path"
  queries,action_waits,cancelled={},{},{}
  submitted,reclaims,spirits=0,0,0
  local native_await=await
  await=function(req,seconds)
    if req.geometry then
      queries[#queries+1]={op=req.op,seconds=seconds,wall_seconds=seconds/rate}
      local elapsed=math.min(geometry_wall_s,seconds/rate)
      clock=clock+elapsed*rate*1000
      if on_geometry_reply then on_geometry_reply(req) end
      if elapsed<geometry_wall_s then
        return {id=req.id,op=req.op,ok=false,error={code="wait_timeout",message="fixture worker still pending"}}
      end
      return req.result
    end
    action_waits[#action_waits+1]={op=req.op,seconds=seconds}
    local result=native_await(req,seconds)
    if after_action then after_action(req) end
    return result
  end
  simulation_speed=function() return rate end
  world._cancel=function(id) cancelled[#cancelled+1]=id end
  local function geometry(op,result)
    submitted=submitted+1
    local req={id=700+submitted,op=op,geometry=true,result=result}
    result.id=req.id
    if on_geometry_submit then on_geometry_submit(req) end
    return req
  end
  world.path=function()
    return geometry("world.path",path_result or {ok=true,op="world.path",data={reachable=true,gap=0}})
  end
  world.danger=function()
    return geometry("world.danger",{ok=true,op="world.danger",data={state="clear",hostiles={}}})
  end
  death.corpse=function()
    local point={x=kind=="danger" and 0 or 100,y=0,z=0,reclaim_in=0}
    if kind=="portal" then point.portal=true;point.instance=36;point.radius=7 end
    return {ok=true,op="death.corpse",data=point}
  end
  death.reclaim=function() reclaims=reclaims+1;alive=true;return {ok=true,op="death.reclaim"} end
  death._portal_begin=function(_,seconds) portal_budget=seconds;return 1 end
  death._portal_ready=function() return true end
  move._expect_transfer=function(seconds) transfer_budget=seconds end
  move._check=function()
    if lease_lost then return {ok=false,op="move._check",error={code="task_paused",message="owner became inactive"}} end
    return {ok=true}
  end
  move.to=function(x,y,z)
    moves[#moves+1]={x=x,y=y,z=z};pos={x=x,y=y,z=z}
    if kind=="portal" then alive=true;return {ok=false,op="move.to",error={code="teleported",message="expected portal transfer"}} end
    return {ok=true,op="move.to"}
  end
`

func recoveryGeometryClock(t *testing.T, stubs, body string) {
	t.Helper()
	e := script.NewEngine(func(string, ...any) {}, nil)
	t.Cleanup(e.Close)
	if err := e.DoString(recoveryGeometryWorld + stubs); err != nil {
		t.Fatal(err)
	}
	installTestRecovery(t, e)
	if err := e.DoString(actLua); err != nil {
		t.Fatal(err)
	}
	if _, err := e.Eval(`task.spawn("geometry_clock",function() ` + body + ` geometry_clock_done=true end)`); err != nil {
		t.Fatal(err)
	}
	e.CallTick()
	if done, err := e.Eval(`return geometry_clock_done`); err != nil || done != true {
		tasks, _ := e.Eval(`return task.list()`)
		t.Fatalf("clock fixture did not finish: %v; tasks=%v", err, tasks)
	}
}

func TestRecoveryGeometryWallBudget(t *testing.T) {
	for _, kind := range []string{"path", "danger", "portal"} {
		for _, rate := range []float64{0.1, 0.5, 1, 2, 4, 10} {
			t.Run(fmt.Sprintf("%s/%gx", kind, rate), func(t *testing.T) {
				recoveryGeometryClock(t, fmt.Sprintf(`kind=%q;rate=%g`, kind, rate), `
  r=act.recover{timeout_s=300,rest=false,safe=kind=="danger"}
  assert(r.ok,r.error and r.error.code)
  assert(#queries==(kind=="danger" and 2 or 1))
  for _,q in ipairs(queries) do
    assert(math.abs(q.seconds-15*rate)<1e-9,"geometry game budget")
    assert(math.abs(q.wall_seconds-15)<1e-9,"geometry wall budget")
  end
  assert(#cancelled==0 and spirits==0)
  for _,w in ipairs(action_waits) do
    if w.op=="death.corpse" or w.op=="death.reclaim" then assert(w.seconds==5,"game action budget changed") end
    if w.op=="move.to" then
      local expected=kind=="portal" and (300-4*rate) or 120
      assert(math.abs(w.seconds-expected)<1e-9,"movement budget changed")
    end
  end
  if kind=="portal" then
    assert(reclaims==0 and #moves==1)
    assert(math.abs(portal_budget-(300-4*rate))<1e-9 and math.abs(transfer_budget-(310-4*rate))<1e-9)
  else assert(reclaims==1 and #moves==(kind=="path" and 1 or 0)) end
`)
			})
		}
	}
}

func TestRecoveryGeometryClipsToGameDeadline(t *testing.T) {
	for _, kind := range []string{"path", "danger", "portal"} {
		for _, budget := range []float64{8, 0.0005} {
			t.Run(fmt.Sprintf("%s/%gs", kind, budget), func(t *testing.T) {
				recoveryGeometryClock(t, fmt.Sprintf(`kind=%q;geometry_wall_s=16`, kind), fmt.Sprintf(`
  r=act.corpse_run{timeout_s=%g,safe=kind=="danger"}
  assert(not r.ok and r.error.code=="recovery_timeout")
  assert(#queries==1 and math.abs(queries[1].seconds-%g)<1e-12,"wait exceeded remaining game budget")
  assert(math.abs(clock-%g*1000)<1e-8)
  assert(#cancelled==1 and cancelled[1]==701 and #moves==0 and reclaims==0 and spirits==0)
`, budget, budget, budget))
			})
		}
	}
}

func TestRecoveryGeometryTimeoutCancelsOnlyItsQuery(t *testing.T) {
	for _, kind := range []string{"path", "danger", "portal"} {
		for _, rate := range []float64{0.1, 4, 10} {
			t.Run(fmt.Sprintf("%s/%gx", kind, rate), func(t *testing.T) {
				recoveryGeometryClock(t, fmt.Sprintf(`kind=%q;rate=%g;geometry_wall_s=16`, kind, rate), `
  r=act.recover{timeout_s=600,rest=false,safe=kind=="danger"}
  assert(not r.ok and r.error.code=="wait_timeout")
  assert(#queries==1 and math.abs(queries[1].wall_seconds-15)<1e-9)
  assert(math.abs(clock-15*rate*1000)<1e-8)
  assert(#cancelled==1 and cancelled[1]==701 and #moves==0 and reclaims==0 and spirits==0)
`)
			})
		}
	}
}

func TestRecoveryGeometryGuardsBeforeAndAfterQuery(t *testing.T) {
	for _, kind := range []string{"path", "danger", "portal"} {
		for _, tc := range []struct {
			name, stubs, code string
			submitted, awaits int
		}{
			{"expired before query", `after_action=function(req) if req.op=="death.corpse" then clock=300000 end end`, "recovery_timeout", 0, 0},
			{"owner inactive before query", `after_action=function(req) if req.op=="death.corpse" then lease_lost=true end end`, "task_paused", 0, 0},
			{"expired during submission", `on_geometry_submit=function() clock=300000 end`, "recovery_timeout", 1, 0},
			{"owner inactive during submission", `on_geometry_submit=function() lease_lost=true end`, "task_paused", 1, 0},
			{"late success after deadline", `on_geometry_reply=function() clock=300000 end`, "recovery_timeout", 1, 1},
			{"late success after owner inactive", `on_geometry_reply=function() lease_lost=true end`, "task_paused", 1, 1},
		} {
			t.Run(kind+"/"+tc.name, func(t *testing.T) {
				recoveryGeometryClock(t, fmt.Sprintf(`kind=%q;`, kind)+tc.stubs, fmt.Sprintf(`
  r=act.recover{timeout_s=300,rest=false,safe=kind=="danger"}
  assert(not r.ok and r.error.code==%q,r.error and r.error.code)
  assert(submitted==%d and #queries==%d,"query dispatched or awaited after guard")
  assert(#moves==0 and reclaims==0 and spirits==0)
  if submitted>0 and #queries==0 then assert(#cancelled==1 and cancelled[1]==701) end
`, tc.code, tc.submitted, tc.awaits))
			})
		}
	}
}

func TestRecoveryGeometryRetainsPartialPortalPath(t *testing.T) {
	for _, endpoint := range []int{96, 50} {
		t.Run(fmt.Sprint(endpoint), func(t *testing.T) {
			recoveryGeometryClock(t, fmt.Sprintf(`kind="portal";path_result={ok=false,op="world.path",error={code="route_unreachable",message="ends short"},data={waypoints={{x=%d,y=0,z=0}}}}`, endpoint), fmt.Sprintf(`
  r=act.recover{timeout_s=300,rest=false}
  assert(#queries==1 and queries[1].seconds==60 and #cancelled==0)
  if %d==96 then assert(r.ok and #moves==1 and moves[1].x==96)
  else assert(not r.ok and r.error.code=="route_unreachable" and #moves==0) end
  assert(reclaims==0 and spirits==0)
`, endpoint))
		})
	}
}

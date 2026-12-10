"""Walk ghosts into native trigger5243's verified box on its reachable floor."""
import json
import time
import manage

d=manage.initialize()
owner=manage.lab.read_json(d.directory/'sanctum-run.json')['owner']
code='''if sanctum_owner and sanctum_owner~=OWNER then error("owner changed") end;sanctum_owner=OWNER
task.stop("sanctum_driver");task.stop("sanctum_interrupts");task.stop("sanctum_corpse_run");task.stop("sanctum_portal_run")
sanctum_portal_recovery={started_ms=now()}
task.spawn("sanctum_portal_run",function()
 local s=sanctum_portal_recovery
 if me.alive() and not me.ghost() then s.already_alive=true;s.done=true;return end
 if not me.ghost() then s.release=await(death.release(),15*simulation_speed()) end; local release_deadline=now()+40000;while not me.ghost() and not me.alive() and now()<release_deadline do wait(.25) end;if not me.ghost() then s.error="release_unconfirmed";s.done=true;return end
 s.path=await(world.path(3442.63,260.951,-110.0),30*simulation_speed())
 local route=s.path and s.path.data;local points=route and route.waypoints
 local p=points and points[#points]
 if not p then s.error="missing_path_endpoint";s.done=true;return end
 -- AreaTrigger.dbc5243: center3442.63,260.951,-100; box3x15x25,
 -- yaw0.08093. The floor at-109.858 is inside that native box.
 local dx,dy=p.x-3442.6298828125,p.y-260.95098876953125
 local x=dx*math.cos(.08093)+dy*math.sin(.08093)
 local y=-dx*math.sin(.08093)+dy*math.cos(.08093)
 s.endpoint=p;s.inside_box=false
 for _,q in ipairs(points) do
  local ax,ay=q.x-3442.6298828125,q.y-260.95098876953125
  local lx=ax*math.cos(.08093)+ay*math.sin(.08093)
  local ly=-ax*math.sin(.08093)+ay*math.cos(.08093)
  if math.abs(lx)<1.5 and math.abs(ly)<7.5 and math.abs(q.z+100)<12.5 then s.inside_box=true end
 end
 if not s.inside_box then s.error="endpoint_outside_native_trigger_box";s.done=true;return end
 local transfer=death._portal_begin(615,600);move._expect_transfer(610)
 s.movement=await(move.to(p.x,p.y,p.z),600)
 local deadline=now()+240000
 repeat
  s.alive=me.alive();s.ghost=me.ghost();s.position=me.position();s.ready=death._portal_ready(transfer)
  if s.alive and not s.ghost and s.position.map==615 and s.ready then s.success=true;break end
  wait(.25)
 until now()>=deadline
 s.done=true;s.ended_ms=now()
end);return true'''.replace('OWNER',manage.prep.lua_value(owner))
for n in d.names: d.lua(n,code)
end=time.monotonic()+150
while time.monotonic()<end:
    result=d.each(lambda n:d.observe_readonly(n,'return {alive=me.alive(),ghost=me.ghost(),position=me.position(),recovery=sanctum_portal_recovery,tasks=task.list()}')[0])
    manage.lab.write_json(manage.HERE/'new-runtime-recovery.json',result)
    if all((v.get('recovery') or {}).get('done') for v in result.values()):
        print(json.dumps({n:{'alive':v['alive'],'ghost':v['ghost'],'map':v['position']['map'],'success':v['recovery'].get('success'),'error':v['recovery'].get('error')} for n,v in result.items()}),flush=True)
        break
    time.sleep(.5)
else: raise TimeoutError('Native portal-box walk watchdog expired')

"""Owned native corpse runs; no resurrection, teleport or health reset commands."""
import json
import time
from pathlib import Path
import manage

d=manage.initialize()
owner=manage.lab.read_json(d.directory/'sanctum-run.json')['owner']
code='''if sanctum_owner~=OWNER then error("owner changed") end
task.stop("sanctum_driver");task.stop("sanctum_corpse_run")
sanctum_recovery={started_ms=now()}
task.spawn("sanctum_corpse_run",function()
 local s=sanctum_recovery
 if not me.alive() and not me.ghost() then s.release=await(death.release(),15*simulation_speed()) end
 local released=now()+40000;while not me.ghost() and not me.alive() and now()<released do wait(.25) end
 s.corpse=await(death.corpse(),15*simulation_speed())
 local body=s.corpse and s.corpse.data
 local portal=body and body.portal and body
 if portal and portal.x and portal.y and portal.z then
  s.warm_route=await(world.path(portal.x,portal.y,portal.z),30*simulation_speed())
 end
 s.result=act.corpse_run{safe=true,timeout_s=600,max_attempts=1}
 s.alive=me.alive();s.ghost=me.ghost();s.position=me.position();s.done=true;s.ended_ms=now()
end);return true'''.replace('OWNER',manage.prep.lua_value(owner))
for n in d.names: d.lua(n,code)
end=time.monotonic()+140
while time.monotonic()<end:
    result=d.each(lambda n:d.observe_readonly(n,'return {recovery=sanctum_recovery,alive=me.alive(),ghost=me.ghost(),position=me.position(),tasks=task.list()}')[0])
    manage.lab.write_json(manage.HERE/'new-runtime-corpse-route.json',result)
    if all((v.get('recovery') or {}).get('done') for v in result.values()):
        print(json.dumps({n:{'alive':v['alive'],'ghost':v['ghost'],'position':v['position'],'result':str(v['recovery'].get('result'))[:300]} for n,v in result.items()}),flush=True)
        break
    time.sleep(.5)
else: raise TimeoutError('Owned corpse-run wall watchdog expired')

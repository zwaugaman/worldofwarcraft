import json,time
import manage
d=manage.initialize();owner=manage.lab.read_json(d.directory/"sanctum-run.json")["owner"]
code='''if sanctum_owner~=OWNER then error("owner changed") end;task.stop("sanctum_portal_run");sanctum_box_reentry={};task.spawn("sanctum_box_reentry",function()
 local s=sanctum_box_reentry;s.before=me.position()
 if me.alive() and not me.ghost() then s.done=true;return end
 if not me.ghost() or s.before.map~=571 then error("not the expected ghost outside") end
 local transfer=death._portal_begin(615,180);move._expect_transfer(190)
 s.first=await(move.to(3440,267,-110),120);s.middle=me.position()
 if me.ghost() and me.position().map==571 then s.second=await(move.to(3444,267,-110),120) end
 local limit=now()+30000
 repeat s.position=me.position();s.alive=me.alive();s.ghost=me.ghost();s.ready=death._portal_ready(transfer);if s.alive and not s.ghost and s.position.map==615 and s.ready then s.success=true;break end;wait(.25) until now()>limit
 s.done=true
end);return true'''.replace("OWNER",manage.prep.lua_value(owner))
for n in d.names:d.lua(n,code)
deadline=time.monotonic()+50
while time.monotonic()<deadline:
 r=d.each(lambda n:d.observe_readonly(n,'return {alive=me.alive(),ghost=me.ghost(),position=me.position(),recovery=sanctum_box_reentry}')[0])
 manage.lab.write_json(manage.HERE/"attempt10c-box-reentry.json",r)
 if all(v.get("recovery",{}).get("done") for v in r.values()):
  print(json.dumps({n:{"alive":v["alive"],"ghost":v["ghost"],"position":v["position"],"success":v["recovery"].get("success")} for n,v in r.items()}),flush=True);break
 time.sleep(.5)

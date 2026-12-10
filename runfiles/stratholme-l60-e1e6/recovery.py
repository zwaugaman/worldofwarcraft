"""Recover only this controller's five dead actors through native corpse runs."""
import json,time
from datetime import datetime,timezone
from pathlib import Path
import windows_lab as lab
HERE=Path(__file__).resolve().parent

def restart_drivers(d,record,resume=False):
    owner=json.dumps(record["owner"])
    for actor in d.agents:
        n=actor["Char"]
        prefix='if stratholme_owner~='+owner+' then error("ownership changed") end;'
        d.lua(n,prefix+'task.stop("stratholme_driver");task.stop("chat_interrupts");task.stop("chat_dispels");task.stop("chat_escape");task.stop("chat_crowd_control");task.stop("chat_defensives");task.stop("chat_cloud_avoidance");stratholme_config.resume='+str(resume).lower()+';stratholme_config.target=nil;stratholme_config.cc_guid=nil;stratholme_config.advance=false;'+(HERE/"party.lua").read_text()+';return true')
        files=["escape.lua","defensives.lua"]
        if actor["Class"] in ("warrior","rogue","mage"):files.append("interrupts.lua")
        if actor["Class"] in ("priest","mage","paladin"):files.append("support.lua")
        if actor["Class"]=="priest":files.append("crowd_control.lua")
        for f in files:d.lua(n,prefix+(HERE/f).read_text()+';return true')

def recover_owned_party(d,record):
    count=len(record.get("automatic_recoveries",[]))+1
    if count>30:raise RuntimeError("Repeated recoveries require equipment and tactics inspection")
    owner=json.dumps(record["owner"])
    before=d.each(lambda n:d.lua(n,'return {alive=me.alive(),owner=stratholme_owner,combat=me.in_combat()}'))
    if not all(a["owner"]==record["owner"] for a in before.values()) or any(a["combat"] for a in before.values()):raise RuntimeError("Recovery requires this owned quiet party")
    dead=[n for n,a in before.items() if not a["alive"]]
    if not dead:raise RuntimeError("No dead actors require a corpse run")
    code='if stratholme_owner~='+owner+' then error("ownership changed") end;task.stop("stratholme_driver");task.stop("chat_interrupts");task.stop("chat_dispels");task.stop("chat_escape");task.stop("chat_crowd_control");task.stop("chat_defensives");task.stop("chat_cloud_avoidance");stratholme_recovery_result=nil;task.spawn("owned_corpse_recovery",function() stratholme_recovery_result=act.recover{timeout_s=360,max_attempts=2,rest=false} end);return true'
    for n in dead:d.lua(n,code)
    deadline=time.monotonic()+210
    while time.monotonic()<deadline:
        live=d.each(lambda n:d.lua(n,'return {alive=me.alive(),ghost=me.ghost(),owner=stratholme_owner,pos=me.position(),result=stratholme_recovery_result}'))
        if any(a["owner"]!=record["owner"] for a in live.values()):raise RuntimeError("Ownership changed during corpse run")
        lab.write_json(d.directory/"automatic-recovery-live.json",live)
        failures={n:a["result"] for n,a in live.items() if n in dead and a.get("result") and not a["result"]["ok"]}
        if failures:raise RuntimeError("Native recovery failed: "+json.dumps(failures))
        if all(a["alive"] and not a["ghost"] and (n not in dead or a.get("result",{}).get("ok")) for n,a in live.items()):break
        time.sleep(.8)
    else:raise TimeoutError("Corpse-run real-time watchdog expired")
    receipt={"number":count,"at":datetime.now(timezone.utc).isoformat(),"native_results":live,"recovered_actors":dead}
    record.setdefault("automatic_recoveries",[]).append(receipt)
    lab.write_json(d.directory/("automatic-recovery-"+str(count)+".json"),receipt)
    record["cc_guid"]=None
    restart_drivers(d,record,resume=False)
    record["phase"]="running";lab.write_json(d.directory/"chat-run.json",record)
    print(json.dumps({"native_corpse_runs_completed":list(live),"automatic_recovery":count}),flush=True)

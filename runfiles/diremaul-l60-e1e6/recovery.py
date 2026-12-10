"""Recover only this controller's five dead actors through native corpse runs."""
import json,time,math
from datetime import datetime,timezone
from pathlib import Path
import windows_lab as lab
HERE=Path(__file__).resolve().parent


def known_instance_entry(record,names):
    for receipt in reversed(record.get('native_wing_portals',[])):
        trigger=receipt.get('trigger',{});destination=receipt.get('destination',{})
        if not receipt.get('arrival_observed') or trigger.get('map')!=1 or destination.get('map')!=429:continue
        before=receipt.get('before',{});after=receipt.get('after',{})
        if not all(n in before and n in after and before[n].get('owner')==record['owner'] and after[n].get('owner')==record['owner'] and after[n].get('alive') for n in names):continue
        stage=before[names[0]].get('p',{})
        if stage.get('map')!=1 or not all(isinstance(p.get(k),(int,float)) and math.isfinite(p[k]) for p in [stage,trigger,destination] for k in ('x','y','z')):continue
        return {'stage':stage,'trigger':trigger,'destination':destination}
    raise RuntimeError('No owner-verified native DireMaul entry is available for this corpse run')


def known_full_party_corpse_run(d,record,deadline,original):
    entry=known_instance_entry(record,d.names)
    observed=d.each(lambda n:d.lua(n,'return {owner=diremaul_owner,ghost=me.ghost(),p=me.position()}'))
    if not all(a['owner']==record['owner'] and a['ghost'] and a['p']['map']==1 for a in observed.values()):raise RuntimeError('Known portal fallback requires the full owned ghost party outside')
    point=lambda p:','.join(k+'='+str(p[k]) for k in ('x','y','z','map'))
    code='if diremaul_owner~='+json.dumps(record['owner'])+' then error("owner changed") end;known_instance_corpse_run=nil;task.spawn("owned_known_instance_corpse_run",function() local steps={};local stage=act.go_to{'+point(entry['stage'])+',tries=1,tolerance=3,vertical_tolerance=3};steps[#steps+1]=stage;if not stage.ok then known_instance_corpse_run={steps=steps,error="stage_failed"};return end;local portal=act.go_to{'+point(entry['trigger'])+',tries=1,tolerance=1,vertical_tolerance=2};steps[#steps+1]=portal;local until_ms=now()+90000;while now()<until_ms and not (me.alive() and not me.ghost() and me.position().map==429 and me.health().max>0) do wait(.2) end;known_instance_corpse_run={steps=steps,ready=me.alive() and not me.ghost() and me.position().map==429 and me.health().max>0} end);return true'
    for n in d.names:d.lua(n,code)
    def ready():
        live=d.each(lambda n:d.lua(n,'return {owner=diremaul_owner,alive=me.alive(),ghost=me.ghost(),p=me.position(),hp=me.health(),result=known_instance_corpse_run}'))
        if any(a['owner']!=record['owner'] for a in live.values()):raise RuntimeError('Corpse-run ownership changed')
        failures={n:a['result'] for n,a in live.items() if a.get('result') and (a['result'].get('error') or not a['result'].get('ready'))}
        if failures:raise RuntimeError('Known native portal corpse run failed: '+json.dumps(failures))
        return live if all(a.get('result',{}).get('ready') and a['alive'] and not a['ghost'] and a['p']['map']==429 and a['hp']['max']>0 and math.dist([a['p'][k] for k in ('x','y','z')],[entry['destination'][k] for k in ('x','y','z')])<25 for a in live.values()) else None
    result=d.wait(ready,max(1,min(180,deadline-time.monotonic())),'known native DireMaul portal corpse run')
    receipt={'at':datetime.now(timezone.utc).isoformat(),'entry':entry,'original_refusal':original,'observed':result,'arrival_observed':True,'spirit_healer_used':False,'admin_resurrection':False}
    lab.write_json(d.directory/'known-native-portal-recovery.json',receipt)
    return receipt

def restart_drivers(d,record,resume=False):
    owner=json.dumps(record["owner"])
    for actor in d.agents:
        n=actor["Char"]
        prefix='if diremaul_owner~='+owner+' then error("ownership changed") end;'
        d.lua(n,prefix+'task.stop("diremaul_driver");task.stop("chat_interrupts");task.stop("chat_dispels");task.stop("chat_escape");task.stop("chat_crowd_control");task.stop("chat_defensives");task.stop("chat_cloud_avoidance");diremaul_config.resume='+str(resume).lower()+';diremaul_config.target=nil;diremaul_config.cc_guid=nil;diremaul_config.advance=false;'+(HERE/"party.lua").read_text()+';return true')
        files=["escape.lua","defensives.lua"]
        if actor["Class"] in ("warrior","rogue","mage"):files.append("interrupts.lua")
        if actor["Class"] in ("priest","mage","paladin"):files.append("support.lua")
        if actor["Class"]=="priest":files.append("crowd_control.lua")
        for f in files:d.lua(n,prefix+(HERE/f).read_text()+';return true')

def recover_owned_party(d,record):
    count=len(record.get("automatic_recoveries",[]))+1
    if count>30:raise RuntimeError("Repeated recoveries require equipment and tactics inspection")
    owner=json.dumps(record["owner"])
    before=d.each(lambda n:d.lua(n,'return {alive=me.alive(),owner=diremaul_owner,combat=me.in_combat()}'))
    if not all(a["owner"]==record["owner"] for a in before.values()) or any(a["combat"] for a in before.values()):raise RuntimeError("Recovery requires this owned quiet party")
    dead=[n for n,a in before.items() if not a["alive"]]
    if not dead:raise RuntimeError("No dead actors require a corpse run")
    code='if diremaul_owner~='+owner+' then error("ownership changed") end;task.stop("diremaul_driver");task.stop("chat_interrupts");task.stop("chat_dispels");task.stop("chat_escape");task.stop("chat_crowd_control");task.stop("chat_defensives");task.stop("chat_cloud_avoidance");diremaul_recovery_result=nil;task.spawn("owned_corpse_recovery",function() diremaul_recovery_result=act.recover{timeout_s=360,max_attempts=2,rest=false} end);return true'
    for n in dead:d.lua(n,code)
    deadline=time.monotonic()+210
    while time.monotonic()<deadline:
        live=d.each(lambda n:d.lua(n,'return {alive=me.alive(),ghost=me.ghost(),owner=diremaul_owner,pos=me.position(),result=diremaul_recovery_result}'))
        if any(a["owner"]!=record["owner"] for a in live.values()):raise RuntimeError("Ownership changed during corpse run")
        lab.write_json(d.directory/"automatic-recovery-live.json",live)
        failures={n:a["result"] for n,a in live.items() if n in dead and a.get("result") and not a["result"]["ok"]}
        if failures:
            lab.write_json(d.directory/('automatic-recovery-original-failure-'+str(count)+'.json'),failures)
            if len(dead)==len(d.names) and all(v.get('error',{}).get('code')=='unreachable' and 'no portal is known' in v.get('error',{}).get('message','') for v in failures.values()):
                fallback=known_full_party_corpse_run(d,record,deadline,failures)
                live=fallback['observed'];break
            raise RuntimeError("Native recovery failed: "+json.dumps(failures))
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

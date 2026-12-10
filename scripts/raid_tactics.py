"""Prepare explicit role builds and run bounded, native Anub'Rekhan attempts.

The normal scenario preset leaves talents unspent. This opt-in preparation adds
talents, training and buffs through the scenario's own characters. It never
respecs an existing build, replaces equipment or claims native Playerbots/LLMs.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from threading import Lock
import time
import uuid
from urllib.error import URLError

import windows_lab as lab
from raid_concurrency import Raid, GameDeadline, finish_raid, restore_guard, recover_raid as base_recover_raid, restore as legacy_restore_scenario
from raid_phase_trace import PhaseTrace


def restoration_snapshot(scenario,char,owner,retries):
    """Retry only a read-only guard after one transient Windows buffer refusal."""
    code="local allowed=(function() "+restore_guard(owner or "")+" end)();return {combat=me.in_combat()}"
    for attempt in range(2):
        try:
            return scenario.lua(char,code)
        except (OSError,URLError) as error:
            reason=getattr(error,"reason",error)
            transient=getattr(reason,"winerror",None)==10055
            if not transient or attempt:
                raise
            retries.append({"character":char,"operation":"read-only restoration guard",
                "error":str(error),"winerror":10055,"retry":1})
            time.sleep(.25)


def restore_scenario(name,output,probe_owner=None):
    """Save offline before the existing position/health repair and fresh launch."""
    from scenario import Scenario
    lab.select_instance(name)
    scenario=Scenario("raid")
    if scenario.state.get("event_policy")!="per_launch":
        return legacy_restore_scenario(name,output,probe_owner)
    retries=[]
    with lab.file_lock(lab.LAB/".operation.lock",timeout=15):
        if lab.owned(scenario.service):
            for char in scenario.names:
                quiet=restoration_snapshot(scenario,char,probe_owner,retries)
                if not isinstance(quiet,dict) or quiet.get("combat") is not False:
                    raise RuntimeError(f"{name}: {char} is not confirmed out of combat for restoration")
        elif not scenario.offline():
            raise RuntimeError(f"{name}: actors are still online without the owned scenario SDK")
        # SOAP timeouts do not cancel queued commands. There is no need to
        # enqueue live revives: --restore already repairs saved health/ghost
        # state after every actor's native logout has been confirmed.
        scenario.stop()
        if not scenario.offline():
            raise RuntimeError(f"{name}: native logout/save was not confirmed before restoration")
        scenario.tool("apply",scenario.path,"--hub","--position-only","--restore")
        result=scenario.start()
        if not result["live_verified"] or any(not c["alive"] or c["health"]["current"]!=c["health"]["max"] for c in result["characters"].values()):
            raise RuntimeError(f"{name}: restoration was not verified")
        lab.write_json(Path(output),{"restored":True,"instance":name,"viewer":result["viewer"],
            "recorded_at":result["recorded_at"],"event_stream":scenario.state["event_stream"],
            "observation_retries":retries})


def recover_raid(raid,directory):
    """Keep this trial's SDK version during recovery despite other staged builds."""
    sdk=getattr(raid,"sdk_pin",None)
    if not sdk:
        return base_recover_raid(raid,directory)
    output=directory/(raid.name+"-restored.json")
    with (directory/(raid.name+"-restore.log")).open("w",encoding="utf-8") as log:
        subprocess.run([sys.executable,"-X","utf8",str(Path(__file__).resolve()),"restore","--instance",raid.name,
            "--probe-owner",raid.owner,"--sdk-binary",str(sdk),"--output",str(output)],cwd=lab.ROOT,
            stdout=log,stderr=subprocess.STDOUT,check=True,timeout=180,**lab.hidden_process_options())
    result=lab.read_json(output)
    if result.get("restored") is not True or result.get("instance")!=raid.name:
        raise RuntimeError("Pinned restoration was not confirmed")
    return result


def save_victory(raid,directory,report):
    """Save the earned kill instead of trying to restage a living boss."""
    from scenario import Scenario
    lab.select_instance(raid.name)
    with lab.file_lock(raid.directory/".operation.lock",timeout=15):
        scenario=Scenario("raid")
        record=lab.records().get(scenario.service,{})
        if not lab.record_owned(record) or (raid.sdk_pin and Path(record["exe"]).resolve()!=Path(raid.sdk_pin).resolve()):
            raise RuntimeError("Victory save does not own the recorded raid SDK")
        for char in scenario.names:
            scenario.lua(char,restore_guard(raid.owner))
        scenario.stop()
        if not scenario.offline():
            raise RuntimeError("Victory logout/save was not confirmed")
        result={"saved":True,"characters_offline":True,"world_services_preserved":True,
            "report":str(directory/"report.json"),"kill_evidence":report["kill_evidence"],
            "recorded_at":datetime.now(timezone.utc).isoformat()}
        scenario.state["last_victory"]=result
        scenario.save()
        lab.write_json(directory/"victory-saved.json",result)
        return result


@contextlib.contextmanager
def pin_sdk(binary):
    previous=lab.runtime_binary
    if binary:
        binary=Path(binary).resolve()
        with binary.open("rb") as stream:
            if stream.read(2)!=b"MZ":
                raise ValueError("Pinned SDK is not a native Windows executable")
        lab.runtime_binary=lambda name:binary if name=="azsdk" else previous(name)
    try:
        yield
    finally:
        lab.runtime_binary=previous


def select_sdk_runtime(requested,record):
    """A reconnect preference must not be reported as an already running SDK."""
    active=record if record.get("exe") and lab.record_owned(record) else None
    actual=Path(active["exe"]).resolve() if active else None
    requested=Path(requested).resolve() if requested else None
    if requested and actual and requested!=actual:
        raise ValueError("Active raid SDK differs from --sdk-binary; reconnect the owned scenario on the selected binary before running this attempt")
    return requested or actual,copy.deepcopy(active)


SOURCE_FILES=("raid_tactics.py","raid_concurrency.py","scenario.py","windows_lab.py","raid_readiness.py",
    "raid_prepare.lua","raid_prepare_control.lua","raid_pet_prepare.lua","raid_builds.json",
    "anubrekhan_tactics.lua","anubrekhan_phases.lua")


def freeze_sources(raid,directory):
    """Retain the actual driver inputs before preparation can change actors."""
    if vars(raid).get("source_scripts") is None:
        frozen={name:(lab.ROOT/"scripts"/name).read_bytes() for name in SOURCE_FILES}
        source=directory/"source"
        source.mkdir(exist_ok=True)
        for name,data in frozen.items():
            (source/name).write_bytes(data)
        raid.source_scripts={name:data.decode("utf-8") for name,data in frozen.items()}
        raid.source_sha256={name:hashlib.sha256(data).hexdigest() for name,data in frozen.items()}
    return raid.source_sha256


def source_text(raid,name):
    frozen=vars(raid).get("source_scripts")
    return frozen[name] if frozen is not None else (lab.ROOT/"scripts"/name).read_text(encoding="utf-8")


def opening_protection_check(auras,desired):
    """Require fresh target-self spell/caster/stack/duration evidence."""
    missing=[]
    for name,plan in desired.items():
        for spell,stacks in plan["spells"]:
            present=False
            for aura in auras if isinstance(auras,list) else []:
                if not isinstance(aura,dict):
                    continue
                left=aura.get("seconds_left")
                count=aura.get("stacks",1)
                if (aura.get("spell")==spell and isinstance(aura.get("caster"),dict)
                        and aura["caster"].get("guid")==plan["caster"] and aura.get("harmful") is not True
                        and type(left) in (int,float) and math.isfinite(left) and left>=5
                        and type(count) in (int,float) and math.isfinite(count) and count>=stacks):
                    present=True
                    break
            if not present:
                missing.append({"character":name,"spell":spell,"caster":plan["caster"],"minimum_stacks":stacks,"minimum_remaining_seconds":5})
    return {"passed":not missing,"missing":missing}


def lua_value(value):
    if value is None:
        return "nil"
    if isinstance(value,bool):
        return str(value).lower()
    if isinstance(value,(int,float)):
        if not math.isfinite(value):
            raise ValueError("Nonfinite Lua value")
        return str(value)
    if isinstance(value,str):
        return json.dumps(value,ensure_ascii=False)
    if isinstance(value,list):
        return "{"+",".join(lua_value(v) for v in value)+"}"
    if isinstance(value,dict):
        return "{"+",".join("["+lua_value(k)+"]="+lua_value(v) for k,v in value.items())+"}"
    raise TypeError(type(value))


def talent_plan(observed,policy):
    """Validate every choice before mutation; simulate native row/prerequisite gates."""
    trees={tree["name"]:tree for tree in observed["trees"]}
    ranks={talent["name"]:talent["rank"] for tree in trees.values() for talent in tree["talents"]}
    spent={name:sum(t["rank"] for t in tree["talents"]) for name,tree in trees.items()}
    if sum(spent.values())+observed["points"]!=71 or sum(p["points"] for p in policy)!=71:
        raise ValueError("Tactical build requires a level-80, 71-point talent budget")
    allowed={p["tree"] for p in policy}
    if any(value and name not in allowed for name,value in spent.items()):
        raise ValueError("Existing talents require a respec; this tool never resets them")
    for part in policy:
        if part["tree"] not in trees:
            raise ValueError(f"Unknown talent tree {part['tree']}")
        names={t["name"] for t in trees[part["tree"]]["talents"]}
        unknown=set(part["priority"])-names
        if unknown:
            raise ValueError(f"Unknown policy talents: {sorted(unknown)}")
        if spent[part["tree"]]>part["points"]:
            raise ValueError("Existing build exceeds the selected tree budget; no respec performed")
    actions=[]
    for part in policy:
        tree=part["tree"]
        by_name={t["name"]:t for t in trees[tree]["talents"]}
        while spent[tree]<part["points"]:
            chosen=None
            for name in part["priority"]:
                t=by_name[name]
                if ranks[name]>=t["max_rank"] or spent[tree]<t["row"]*5:
                    continue
                if t.get("requires"):
                    match=re.fullmatch(r"(.+) rank (\d+)",t["requires"])
                    if not match or ranks.get(match[1],0)<int(match[2]):
                        continue
                chosen=t
                break
            if chosen is None:
                raise ValueError(f"Policy cannot fill {tree} at {spent[tree]} points")
            ranks[chosen["name"]]+=1
            spent[tree]+=1
            actions.append(chosen["id"])
    if len(actions)!=observed["points"]:
        raise ValueError("Talent plan did not preserve the observed allocation")
    return {"talents":actions,"trees":spent,"expected_points":0}


def task_active(task):
    return task.get("state") in ("new","running","waiting","paused")


def prepare_phase(raid,configs,directory,label,game_seconds=180,driver="raid_prepare.lua"):
    if type(game_seconds) not in (int,float) or not math.isfinite(game_seconds) or game_seconds<=0:
        raise ValueError("Preparation game-time budget must be positive and finite")
    if driver not in ("raid_prepare.lua","raid_pet_prepare.lua","raid_entrance_clear.lua","raid_consumables.lua"):
        raise ValueError("Unknown code-owned preparation driver")
    script=source_text(raid,driver)
    control=source_text(raid,"raid_prepare_control.lua")
    prefix='local control=(function()\n'+control+'\nend)(); '
    owner=uuid.uuid4().hex
    quoted_owner=lua_value(owner)
    quoted_version=lua_value(hashlib.sha256(control.encode("utf-8")).hexdigest())
    # Match the Go backend's phase-owned cache. Only a successful claim can
    # install it; cleanup remains self-contained when start or its reply is lost.
    cached='local cache=raid_prepare_go_control;'+\
        "if type(cache)~='table' or cache.owner~="+quoted_owner+" or cache.version~="+quoted_version+\
        " or type(cache.control)~='table' or type(cache.control.sample)~='function' then error('preparation helper cache unavailable') end;"
    names=[a["Char"] for a in raid.actors if a["Char"] in configs]
    trace=PhaseTrace(owner,label,game_seconds,names)
    ids,starts,states={},{},{}
    attempted=set()
    window=None
    phase_errors=[]
    lock=Lock()
    phase_wall=time.monotonic()
    scheduling={"rpc_calls":dict.fromkeys(("start","sample","stop"),0),
        "rpc_wall_seconds":dict.fromkeys(("start","sample","stop"),0.0),
        "lua_request_code_bytes":dict.fromkeys(("start","sample","stop"),0),
        "poll_rounds":0,"completed_actor_poll_skips":0,"final_rechecks":0,
        "task_done_observed_game_ms":{},
        "completion_policy":"pending tasks, then fresh full-group verification"}

    def batch(selected,action,fn):
        """Retain all outcomes; the shared pool drains callbacks before returning."""
        if not selected:
            return {},{}
        wanted=set(selected)
        values,errors,entered={},{},set()
        def invoke(actor):
            name=actor["Char"]
            if name not in wanted:
                return
            begin=time.monotonic()
            with lock:
                entered.add(name)
                scheduling["rpc_calls"][action]+=1
                trace.begin(name)
            try:
                value=fn(name)
                with lock:
                    values[name]=value
            except (Exception,KeyboardInterrupt) as error:
                with lock:
                    errors[name]=error
                    trace.record(name,action,error=error)
            finally:
                with lock:
                    scheduling["rpc_wall_seconds"][action]+=time.monotonic()-begin
        try:
            raid.each(invoke)
        except (Exception,KeyboardInterrupt) as error:
            if action!="stop":
                raise
            # Raid.each has drained/cancelled its callbacks. Finish only stops
            # that never entered; never replay a start or a lost stop reply.
            errors[None]=error
            for name in selected:
                if name not in entered:
                    invoke({"Char":name})
        return ({n:values[n] for n in selected if n in values},
                {n:errors[n] for n in [None,*selected] if n in errors})

    def raise_batch(errors,stage):
        if errors:
            rows=[{"character":n,"stage":stage,"error":str(e) or type(e).__name__,
                   "error_type":type(e).__name__} for n,e in errors.items()]
            phase_errors.extend(rows)
            first=next(iter(errors.values()))
            first.preparation_rpc_errors=rows
            raise first

    def evaluate(name,action,code):
        size=len(code.encode("utf-8"))
        with lock:
            scheduling["lua_request_code_bytes"][action]+=size
        return raid.lua(name,code)

    def start(name):
        nonlocal window
        with lock:
            # A start can execute before its reply is lost. Every dispatched
            # actor belongs in cleanup, including invalid or missing replies.
            attempted.add(name)
            deadline=window.wall_deadline if window is not None else time.monotonic()+15
        code=prefix+'local result=control.start('+quoted_owner+','+lua_value(configs[name])+',function()\n'+script+'\nend);\n'+\
            'raid_prepare_go_control={owner='+quoted_owner+',version='+quoted_version+',control=control};return result'
        with lab.deadline_scope(deadline):
            started=evaluate(name,"start",code)
        with lock: trace.record(name,"start",response=started)
        if not isinstance(started,dict):
            raise RuntimeError(f"{label}: preparation start was not acknowledged for {name}")
        task_id=started["task_id"]
        if type(task_id) not in (int,float) or not math.isfinite(task_id) or int(task_id)!=task_id or task_id<=0:
            raise RuntimeError(f"{label}: invalid preparation task ID for {name}")
        with lock:
            ids[name]=int(task_id)
        start_ms=GameDeadline.timestamp(started["started_ms"])
        speed=lab.simulation_speed(started["simulation_speed"])
        with lock:
            starts[name]=start_ms
            if window is None:
                window=GameDeadline(start_ms,game_seconds,speed,label+" preparation")
            elif speed!=window.speed:
                raise RuntimeError(f"{label}: actors disagree about simulation speed")
            else:
                # Replies may arrive in a different order from native starts.
                window.start_ms=window.last_ms=min(window.start_ms,start_ms)
        return started

    def observe(selected):
        def sample(name):
            value=evaluate(name,"sample",cached+'return cache.control.sample('+quoted_owner+')')
            with lock: trace.record(name,"sample",response=value)
            return value
        with lab.deadline_scope(window.wall_deadline):
            observed,errors=batch(selected,"sample",sample)
        states.update(observed)
        try:
            lab.write_json(directory/(label+".json"),states)
        except Exception as error:
            if not errors:
                raise
            next(iter(errors.values())).preparation_evidence_error=str(error)
        raise_batch(errors,"sample")
        if any(not isinstance(v,dict) or v.get("owned") is not True for v in states.values()):
            raise RuntimeError(f"{label}: preparation ownership changed; see {directory}")
        if any(v["state"].get("error") for v in states.values()):
            raise RuntimeError(f"{label}: preparation action failed; see {directory}")
        if any(t.get("state")=="failed" and t.get("id")==ids[name] for name,v in states.items() for t in v["tasks"]):
            raise RuntimeError(f"{label}: Lua preparation task failed")
        if any(lab.simulation_speed(v["simulation_speed"])!=window.speed for v in states.values()):
            raise RuntimeError(f"{label}: simulation speed changed during preparation")
        now_ms=max(GameDeadline.timestamp(v["now_ms"]) for v in states.values())
        if window.expired(now_ms):
            raise TimeoutError(f"{label}: preparation exceeded {game_seconds:g} game seconds")

    def stop(name):
        with lab.deadline_scope(time.monotonic()+12):
            code=prefix+'local result=control.stop('+quoted_owner+');local cache=raid_prepare_go_control;'+\
                "if result.stopped and type(cache)=='table' and cache.owner=="+quoted_owner+' then raid_prepare_go_control=nil end;return result'
            acknowledged=evaluate(name,"stop",code)
        with lock: trace.record(name,"stop",response=acknowledged)
        if not isinstance(acknowledged,dict) or acknowledged.get("owner")!=owner or acknowledged.get("stopped") is not True:
            raise RuntimeError("Preparation task stop was not acknowledged: "+repr(acknowledged))
        return acknowledged

    # Start, observation and independent cleanup share the existing bounded
    # per-realm workers. Failed batches finish before cleanup or the next phase.
    with raid.actor_workers():
        try:
            lab.write_json(directory/(label+"-ownership.json"),{"owner":owner,"phase":label,
                "game_budget_s":game_seconds,"characters":names})
            _,errors=batch(names,"start",start)
            raise_batch(errors,"start")
            if window is None:
                return {}
            pending=list(names)
            while True:
                completed=[n for n in names if n not in pending]
                scheduling["poll_rounds"]+=1
                scheduling["completed_actor_poll_skips"]+=len(completed)
                observe(pending)
                for name in pending:
                    if states[name]["state"].get("done") is True:
                        scheduling["task_done_observed_game_ms"].setdefault(name,states[name]["now_ms"])
                pending=[n for n in names if states[n]["state"].get("done") is not True]
                if not pending:
                    # A cached done reply is not current ownership or readiness.
                    # Recheck completed actors once before releasing the phase.
                    if completed:
                        scheduling["final_rechecks"]+=len(completed)
                        observe(completed)
                        if any(states[n]["state"].get("done") is not True for n in names):
                            raise RuntimeError(f"{label}: preparation completion changed; see {directory}")
                    return states
                time.sleep(min(1,.5/window.speed))
        finally:
            primary_error=sys.exc_info()[1]
            cleanup={"phase":label,"owner":owner,"task_ids":ids,"attempted":[],
                "remote_task_ids":{},"acknowledged":[],"errors":[],"phase_errors":phase_errors}
            if window is not None:
                cleanup["timing"]=window.evidence()
            cleanup_begin=time.monotonic()
            selected=[n for n in names if n in attempted]
            stopped,errors=batch(selected,"stop",stop)
            cleanup["attempted"]=selected
            cleanup["acknowledged"]=list(stopped)
            cleanup["remote_task_ids"]={n:v.get("task_ids",[]) for n,v in stopped.items()}
            cleanup["errors"]=[{"character":n,"stage":"stop_task" if n is not None else "dispatch_stop_tasks","task_id":ids.get(n),
                "error":str(e) or type(e).__name__,"error_type":type(e).__name__} for n,e in errors.items()]
            cleanup["outcome"]="failed" if primary_error is not None or errors else "completed"
            cleanup["replay"]=trace.finish(cleanup["outcome"],scheduling["rpc_calls"],primary_error)
            if primary_error is not None:
                cleanup["phase_failure"]={"error":str(primary_error) or type(primary_error).__name__,
                    "error_type":type(primary_error).__name__}
            scheduling.update(cleanup_wall_seconds=time.monotonic()-cleanup_begin,
                total_wall_seconds=time.monotonic()-phase_wall,actor_start_game_ms=starts)
            cleanup["scheduling"]=scheduling
            first_error=next(iter(errors.values()),None)
            try:
                lab.write_json(directory/(label+"-cleanup.json"),cleanup)
            except (Exception,KeyboardInterrupt) as error:
                first_error=first_error or error
                cleanup["errors"].append({"stage":"write_cleanup_evidence",
                    "error":str(error) or type(error).__name__,"error_type":type(error).__name__})
            if cleanup["errors"]:
                detail=f"{label}: preparation cleanup errors: "+json.dumps(cleanup["errors"])
                retained=primary_error if primary_error is not None else first_error
                retained.preparation_cleanup_errors=cleanup["errors"]
                add_note=getattr(retained,"add_note",None)
                if callable(add_note):
                    add_note(detail)
                else:
                    print(detail,file=sys.stderr)
                if primary_error is None:
                    if isinstance(first_error,KeyboardInterrupt):
                        raise first_error
                    raise RuntimeError(detail) from first_error


def build_preflight(raid):
    return raid.each(lambda a:raid.lua(a["Char"],
        "return {level=me.level(),class=me.class(),alive=me.alive(),combat=me.in_combat(),"
        "health=me.health(),power=me.power(),position=me.position(),talents=talents.list(),stats=me.stats(),"
        "auras=me.auras(),pet=me.pet(),items=items.list(),tasks=task.list()}"))


def prepare_builds(raid,directory):
    from scenario import Scenario
    before=build_preflight(raid)
    policies=json.loads(source_text(raid,"raid_builds.json"))
    plans={}
    for actor in raid.actors:
        name=actor["Char"]; state=before[name]
        if state["level"]!=80 or state["class"]!=actor["Class"] or not state["alive"] or state["combat"] or any(task_active(t) for t in state["tasks"]):
            raise RuntimeError(f"{name}: tactical preparation requires an idle, matching level-80 actor")
        plans[name]=talent_plan(state["talents"],policies[actor["Spec"]])
    lab.write_json(directory/"build-before.json",before)
    lab.write_json(directory/"build-plan.json",plans)
    configs={name:{"phase":"talents","talents":plan["talents"]} for name,plan in plans.items() if plan["talents"]}
    if configs:
        print("Learning explicit role builds through native talent requests.",flush=True)
        prepare_phase(raid,configs,directory,"talent-actions")
        # Talent abilities can unlock additional trainer ranks. Save first; add
        # those ranks with the training-only transaction, never reapply a kit.
        scenario=Scenario("raid")
        scenario.stop()
        tool=lab.runtime_binary("aztrain")
        for apply in (False,True):
            completed=subprocess.run([str(tool),*(["--apply"] if apply else []),*scenario.names],
                cwd=lab.ROOT,env=lab.environment(),capture_output=True,text=True,encoding="utf-8",check=True,timeout=60,
                **lab.hidden_process_options())
            lab.write_json(directory/("talent-training-applied.json" if apply else "talent-training-preview.json"),json.loads(completed.stdout))
        scenario.start()
        if scenario.state.get("event_policy")!="per_launch":
            scenario.stage_raid()
    after=build_preflight(raid)
    for actor in raid.actors:
        name=actor["Char"]
        if talent_plan(after[name]["talents"],policies[actor["Spec"]])["talents"]:
            raise RuntimeError(f"{name}: native talent allocation was not confirmed")
    lab.write_json(directory/"build-after.json",after)
    print("All ten native role builds verified; equipment was preserved.",flush=True)
    return after


def prepare_pets(raid,directory,label="pet-actions"):
    """Recover required permanent pets through ordinary observed native actions."""
    configs={}
    for actor in raid.actors:
        kind=actor["Class"]
        if kind not in ("hunter","warlock"):
            continue
        kit=actor["Kit"]
        if kind=="hunter":
            pet=kit.get("Pet") or {}
            if type(pet.get("Entry")) is not int or pet["Entry"]<=0:
                raise RuntimeError(actor["Char"]+": required hunter kit pet is missing; no pet was manufactured")
            entry=pet["Entry"]
        else:
            entry=417  # The explicit affliction policy uses a Felhunter.
        configs[actor["Char"]]={"phase":"pets","kind":kind,"level":kit["Level"],"entry":entry}
    if not configs:
        return {}
    prepare_phase(raid,configs,directory,label,game_seconds=120,driver="raid_pet_prepare.lua")
    observed={name:raid.lua(name,"return pet.info()") for name in configs}
    lab.write_json(directory/("pets-ready.json" if label=="pet-actions" else label+"-ready.json"),observed)
    # A food/stat update can arrive after the driver's stable full-health
    # snapshot. Reconcile only a positively observed max-health increase on the
    # same living pet, once, through ordinary pet healing in a fresh owned phase.
    late={}
    try:
        phase=lab.read_json(directory/(label+".json"))
    except (OSError,ValueError):
        phase={}  # Missing prior proof cannot authorize another healing phase.
    if not isinstance(phase,dict):phase={}
    for name,pet in observed.items():
        previous=((phase.get(name) or {}).get("state") or {}).get("after") or {}
        hp=(pet or {}).get("health") or {};old=previous.get("health") or {}
        if (pet and pet.get("guid")==previous.get("guid") and pet.get("level")==configs[name]["level"]
                and pet.get("spells") and type(hp.get("max")) is int and type(old.get("max")) is int
                and type(hp.get("current")) is int and 0<hp["current"]<hp["max"] and hp["max"]>old["max"]):
            late[name]=configs[name]
    if late:
        retry_label=label+"-late-stat"
        prepare_phase(raid,late,directory,retry_label,game_seconds=120,driver="raid_pet_prepare.lua")
        observed={name:raid.lua(name,"return pet.info()") for name in configs}
        lab.write_json(directory/(retry_label+"-ready.json"),observed)
    for name,pet in observed.items():
        health=(pet or {}).get("health") or {}
        if (not pet or not pet.get("guid") or pet.get("level")!=configs[name]["level"]
                or health.get("max",0)<=0 or health.get("current")!=health.get("max") or not pet.get("spells")):
            raise RuntimeError(name+": permanent pet readiness was not observed after preparation")
    return observed


def _buff_roster(raid):
    """Read each target's own aura list; another actor's cached view is advisory."""
    roster=raid.each(lambda a:raid.lua(a["Char"],
        "return {guid=me.guid(),class=me.class(),auras=me.auras(),now_ms=now(),simulation_speed=simulation_speed()}"))
    guids=set()
    for actor in raid.actors:
        name=actor["Char"]
        value=roster.get(name) or {}
        guid=value.get("guid")
        if not isinstance(guid,str) or not guid or guid in guids:
            raise RuntimeError(name+": target-self buff identity was not observed")
        guids.add(guid)
        auras=value.get("auras")
        # Empty Lua arrays may cross the RPC boundary as an empty object.
        if auras=={}:
            value["auras"]=[]
        elif not isinstance(auras,list):
            raise RuntimeError(name+": target-self auras were not observed")
    return roster


def _buff_present(buff,roster):
    target=next((v for v in roster.values() if v["guid"]==buff["target"]),None)
    if target is None:
        raise RuntimeError("Buff target identity changed: "+buff["target"])
    for aura in target["auras"]:
        if not isinstance(aura,dict) or aura.get("spell")!=buff["spell"] or aura.get("harmful") is not False:
            continue
        caster=aura.get("caster") or {}
        if not isinstance(caster,dict) or caster.get("guid")!=buff["caster"]:
            continue
        left=aura.get("seconds_left")
        minimum=buff.get("minimum_remaining_seconds",0)
        if minimum:
            if type(left) in (int,float) and math.isfinite(left) and left>=minimum:
                return True
            continue
        if (left is None and aura.get("duration") is None or
                type(left) in (int,float) and math.isfinite(left) and left>0):
            return True
    return False


BUFF_PLANNING_LIFETIME_MARGIN=210 # one180-game-second phase plus observation allowance


def _missing_buffs(configs,roster,*,remaining_margin=0):
    if type(remaining_margin) not in (int,float) or not math.isfinite(remaining_margin) or remaining_margin<0:
        raise ValueError("Buff planning margin must be finite and nonnegative")
    missing={}
    for name,config in configs.items():
        buffs=[]
        for buff in config["buffs"]:
            if name not in roster or roster[name]["guid"]!=buff["caster"]:
                raise RuntimeError(name+": buff caster identity changed")
            minimum=buff.get("minimum_remaining_seconds",0)
            planned={**buff,"minimum_remaining_seconds":minimum+remaining_margin} if minimum and remaining_margin else buff
            if not _buff_present(planned,roster):
                # A caster's old view must not cancel a fresh recipient-side
                # absence after resurrection. Final recipient proof remains
                # mandatory, including for group spells cast at another member.
                if (remaining_margin and _buff_present(buff,roster) or buff['name'] in ('Prayer of Fortitude','Prayer of Spirit','Prayer of Shadow Protection','Gift of the Wild','Arcane Brilliance') and buff['target']!=buff['caster']):
                    buffs.append({**buff,'force_refresh':True})
                else:
                    buffs.append(buff)
        # A class-wide Wisdom can replace the protection paladin's current
        # single-target Sanctuary. Restore it last even if it was present at
        # planning time; the Lua driver must not skip that dependent refresh.
        if any(b["name"]=="Greater Blessing of Wisdom" and b["target"] in config.get("class_wisdom_targets",[]) for b in buffs):
            restore=next(b for b in config["buffs"] if b["name"]=="Blessing of Sanctuary" and b["target"]==b["caster"])
            buffs=[b for b in buffs if b is not restore]+[{**restore,"force_refresh":True}]
        if buffs:
            missing[name]={**config,"buffs":buffs}
    return missing


def buff_configs(raid,*,evidence=None,long_blessings=False):
    minimum=getattr(raid,"minimum_long_buff_seconds",900)
    if type(minimum) not in (int,float) or not math.isfinite(minimum) or not 0<=minimum<=1500:
        raise ValueError("Long-buff remaining lifetime must be finite and between0 and1500 seconds")
    long_buffs={"Prayer of Fortitude","Prayer of Spirit","Gift of the Wild","Arcane Brilliance",
                "Inner Fire","Mage Armor","Molten Armor","Ice Armor","Fel Armor","Demon Armor",
                "Seal of Vengeance","Seal of Wisdom"}
    roster=_buff_roster(raid)
    configs={}
    for actor in raid.actors:
        name=actor["Char"]; spec=actor["Spec"]; own=roster[name]["guid"]
        buffs=[]
        def add(spell,targets):
            extra={"minimum_remaining_seconds":minimum} if spell.startswith("Greater Blessing") or spell in long_buffs else {}
            if spell=="Prayer of Shadow Protection":extra={"minimum_remaining_seconds":min(minimum,900)}
            # A still-present Water Shield can expire during other actors'
            # preparation. Its ten-minute duration needs its own short floor,
            # plus the ordinary planning margin, rather than the long-buff floor.
            if spell=="Water Shield":extra={"minimum_remaining_seconds":30}
            buffs.extend({"name":spell,"target":target,**extra} for target in targets)
        if spec=="protwarrior":
            add("Defensive Stance",[own])
        elif spec=="protpaladin":
            for spell in ("Righteous Fury","Devotion Aura","Seal of Vengeance"):
                add(spell,[own])
            for target,info in roster.items():
                if long_blessings and target==name:
                    continue
                spell="Blessing of Sanctuary" if raid.roles[target]=="Tank" else "Blessing of Wisdom" if info["class"] in ("priest","paladin","druid","mage","warlock","shaman") else "Blessing of Might"
                add("Greater "+spell if long_blessings else spell,[info["guid"]])
            if long_blessings:
                add("Blessing of Sanctuary",[own])
                buffs[-1]["minimum_remaining_seconds"]=30
        elif spec=="holypaladin":
            add("Concentration Aura",[own]); add("Seal of Wisdom",[own]); add("Greater Blessing of Kings" if long_blessings else "Blessing of Kings",[r["guid"] for r in roster.values()])
        elif spec=="holy":
            add("Inner Fire",[own])
            for spell in ("Prayer of Fortitude","Prayer of Spirit"):
                add(spell,[r["guid"] for r in roster.values()])
            if getattr(raid,"include_shadow_protection",False):
                add("Prayer of Shadow Protection",[r["guid"] for r in roster.values()])
        elif spec=="restodruid":
            add("Gift of the Wild",[r["guid"] for r in roster.values()]); add("Tree of Life",[own])
        elif spec=="frost":
            add("Ice Armor",[own]); add("Arcane Brilliance",[r["guid"] for r in roster.values()])
        elif spec=="affliction":
            add("Fel Armor",[own])
        elif spec=="marksmanship":
            add("Aspect of the Dragonhawk",[own]); add("Trueshot Aura",[own])
        elif spec=="elemental":
            add("Water Shield",[own])
        if buffs:
            configs[name]={"phase":"buffs","buffs":buffs}
            if long_blessings and spec=="protpaladin":
                configs[name]["class_wisdom_targets"]=[r["guid"] for n,r in roster.items() if n!=name and r["class"]=="paladin" and raid.roles[n]!="Tank"]
    for name,config in configs.items():
        requested=list(dict.fromkeys(b["name"] for b in config["buffs"]))
        known=raid.lua(name,'local known={} for _,name in ipairs('+lua_value(requested)+') do '
            'local s=spells.find(name); if s then known[name]=s.id end end; '
            'return {guid=me.guid(),spells=known}')
        if not isinstance(known,dict) or known.get("guid")!=roster[name]["guid"]:
            raise RuntimeError(name+": buff caster identity changed during spell lookup")
        for buff in config["buffs"]:
            spell=(known.get("spells") or {}).get(buff["name"])
            if type(spell) not in (int,float) or not math.isfinite(spell) or spell<=0 or int(spell)!=spell:
                raise RuntimeError(name+": required buff spell not observed: "+buff["name"])
            buff.update(spell=int(spell),caster=roster[name]["guid"])
    missing=_missing_buffs(configs,roster,remaining_margin=BUFF_PLANNING_LIFETIME_MARGIN)
    if evidence is not None:
        evidence.update(roster=roster,desired=configs,missing=missing,planning_lifetime_margin_seconds=BUFF_PLANNING_LIFETIME_MARGIN)
    return missing


def _buff_timeouts(directory,configs,error=None):
    """Read exact timeout results from a current, cleanly ended owned phase."""
    if error is not None and (not isinstance(error,RuntimeError) or str(error)!=f"buff-actions: preparation action failed; see {directory}"):
        return []
    try:
        states=lab.read_json(directory/"buff-actions.json")
        intent=lab.read_json(directory/"buff-actions-ownership.json")
        cleanup=lab.read_json(directory/"buff-actions-cleanup.json")
        owner=intent["owner"]
        if (not owner or cleanup["owner"]!=owner or cleanup["errors"] or
                set(intent["characters"])!=set(configs) or set(cleanup["acknowledged"])!=set(configs)
                or set(states)!=set(configs)):
            return []
        failures=[]
        for name,value in states.items():
            state=value["state"]
            if state["owner"]!=owner or state.get("error") not in (None,"required_buff_refused"):
                return []
            if error is None and (state.get("error") or state.get("done") is not True):
                return []
            for task in value.get("tasks") or []:
                if task.get("id")==value.get("task_id") and task.get("state")=="failed":
                    return []
            for row in state.get("results") or []:
                result=row["result"]
                if result.get("ok") is True:
                    continue
                if result.get("ok") is not False or result.get("op")!="act.cast" or (result.get("error") or {}).get("code")!="timeout":
                    return []
                matches=[b for b in configs[name]["buffs"] if b["name"]==row["name"] and b["target"]==row["target"]]
                if len(matches)!=1:
                    return []
                failures.append({"character":name,"buff":matches[0],"result":result})
        return failures
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return []


def _settle_buff_timeouts(raid,timeouts,observed,report):
    """Observe unresolved effects before permitting any remaining buff actions."""
    trace={"budget_game_seconds":15,"polls":[]}
    report["timeout_settling"]=trace
    window=None
    try:
        while True:
            checks=[{**row,"aura_present":_buff_present(row["buff"],observed)} for row in timeouts]
            report["timeout_postconditions"]=checks
            unresolved=[row for row in checks if not row["aura_present"]]
            if not unresolved and window is None:
                return observed
            speeds={lab.simulation_speed(value["simulation_speed"]) for value in observed.values()}
            if len(speeds)!=1:
                raise RuntimeError("Buff settling actors disagree about simulation speed")
            speed=speeds.pop()
            now_ms=max(GameDeadline.timestamp(value["now_ms"]) for value in observed.values())
            if window is None:
                window=GameDeadline(now_ms,15,speed,"buff timeout postconditions")
            elif speed!=window.speed:
                raise RuntimeError("Simulation speed changed during buff settling")
            trace["polls"].append({"now_ms":now_ms,"unresolved":len(unresolved)})
            if window.expired(now_ms) and unresolved:
                raise RuntimeError("Timed-out buff effects remain unresolved after 15 game seconds")
            if not unresolved:
                return observed
            time.sleep(min(.5,.25/speed))
            with lab.deadline_scope(window.wall_deadline):
                observed=_buff_roster(raid)
    finally:
        report["after_timeout_settled"]=observed
        if window is not None:
            trace["timing"]=window.evidence()


def prepare_buffs(raid,directory,*,long_blessings=False):
    """Keep request outcomes separate from independently observed aura state."""
    report={"timed_out_requests_relabelled":False}
    try:
        planning={}
        configs=buff_configs(raid,evidence=planning,long_blessings=long_blessings)
        report["initial"]=planning
        if not configs:
            report["state"]="already_observed"
            return report
        try:
            prepare_phase(raid,configs,directory,"buff-actions")
        except Exception as original:
            report["first_failure"]={"type":type(original).__name__,"message":str(original)}
            timeouts=_buff_timeouts(directory,configs,original)
            if not timeouts:
                raise
            report["timeout_results"]=timeouts
            try:
                with lab.deadline_scope(time.monotonic()+15):
                    observed=_buff_roster(raid)
                report["after_timeout"]=observed
                observed=_settle_buff_timeouts(raid,timeouts,observed,report)
                retry=_missing_buffs(planning["desired"],observed,remaining_margin=BUFF_PLANNING_LIFETIME_MARGIN)
                report["retry_plan"]=retry
                if retry:
                    prepare_phase(raid,retry,directory,"buff-retry-actions")
                    observed=_buff_roster(raid)
                report["final_observation"]=observed
                if _missing_buffs(planning["desired"],observed):
                    raise RuntimeError("Required target-self buff postconditions remain unobserved")
                report["state"]="postconditions_observed_after_timeout"
                return report
            except Exception as recovery:
                report["recovery_failure"]={"type":type(recovery).__name__,"message":str(recovery)}
                original.buff_recovery_failure=report["recovery_failure"]
                if callable(getattr(original,"add_note",None)):
                    original.add_note("Buff postcondition recovery failed: "+str(recovery))
                else:
                    print("Buff postcondition recovery failed: "+str(recovery),file=sys.stderr)
                raise original from recovery
        timeouts=_buff_timeouts(directory,configs)
        with lab.deadline_scope(time.monotonic()+15):
            observed=_buff_roster(raid)
        if timeouts:
            report["timeout_results"]=timeouts
            report["after_timeout"]=observed
            observed=_settle_buff_timeouts(raid,timeouts,observed,report)
        report["final_observation"]=observed
        if _missing_buffs(planning["desired"],observed):
            raise RuntimeError("Required target-self buff postconditions were not observed")
        report["state"]="postconditions_observed_after_timeout" if timeouts else "postconditions_observed"
        return report
    finally:
        primary=sys.exc_info()[1]
        try:
            lab.write_json(directory/"buff-postconditions.json",report)
        except Exception as error:
            if primary is None:
                raise
            primary.buff_evidence_error={"type":type(error).__name__,"message":str(error)}
            if callable(getattr(primary,"add_note",None)):
                primary.add_note("Buff postcondition evidence could not be saved: "+str(error))
            else:
                print("Buff postcondition evidence could not be saved: "+str(error),file=sys.stderr)


def broken_equipment(roster):
    """The SDK can omit zero durability while explicitly reporting broken=true."""
    return {name:[item.get('name',str(item.get('entry'))) for item in value.get('items',[])
                  if item.get('equipped') and (item.get('broken') is True or
                      item.get('max_durability',0)>0 and item.get('durability')==0)]
            for name,value in roster.items()}


def prepare(raid,directory):
    prepare_builds(raid,directory)
    # Resurrection can leave too little mana even to revive a saved pet. Rest
    # before companion actions as well as after buffs/pet healing.
    prepare_phase(raid,{a["Char"]:{"phase":"rest"} for a in raid.actors},directory,"initial-rest-actions")
    prepare_pets(raid,directory)
    print("Applying raid buffs with native casts, then eating/drinking.",flush=True)
    prepare_buffs(raid,directory,long_blessings=True)
    # Stamina buffs can increase a companion's maximum health without healing
    # it. Verify/heal again, then restore mana spent on that ordinary healing.
    prepare_pets(raid,directory,label="post-buff-pet-actions")
    prepare_phase(raid,{a["Char"]:{"phase":"rest"} for a in raid.actors},directory,"rest-actions")
    result=build_preflight(raid)
    lab.write_json(directory/"prepared.json",result)
    broken=broken_equipment(result)
    broken={name:items for name,items in broken.items() if items}
    if broken:
        raise RuntimeError('Equipped items require repair: '+json.dumps(broken))
    if any(not v["alive"] or v["combat"] or v["health"]["current"]!=v["health"]["max"] or (v["power"]["type"]=="mana" and v["power"]["current"]<v["power"]["max"]*.98) for v in result.values()):
        raise RuntimeError("Raid did not finish resting healthy with full mana")
    print("Raid preparation verified.",flush=True)
    return result


def encounter_kill(directory,begin,end):
    """Native archive events use Unix wall milliseconds, including at changed speed."""
    if any(type(t) not in (int,float) or not math.isfinite(t) for t in (begin,end)) or end<begin:
        raise ValueError("Invalid wall-time encounter evidence window")
    for path in sorted(directory.glob("*.events.jsonl")):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    event=json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event,dict) or event.get("type") not in ("kill","party_kill"):
                    continue
                data=event.get("data")
                if not isinstance(data,dict) or not isinstance(data.get("victim"),dict):
                    continue
                timestamp=event.get("t")
                if type(timestamp) not in (int,float) or not math.isfinite(timestamp):
                    continue
                if data["victim"].get("entry")==15956 and begin<=timestamp<=end:
                    return {"file":str(path),"event":event}
    return None


def active_event_stream(raid):
    """Read after preparation: a native training reconnect can change the SDK."""
    state_path=raid.path/"state.json"
    stream=lab.read_json(state_path).get("event_stream") if state_path.exists() else None
    if not stream:
        return {"policy":"legacy","directory":str(raid.path/"events"),"source":"legacy scenario archive"}
    directory=Path(stream["directory"]).resolve()
    if not directory.is_relative_to(raid.path.resolve()):
        raise ValueError("Scenario event archive is outside its owned directory")
    record=lab.read_json(raid.directory/"processes.json").get("scenario-raid",{})
    if any(record.get(k)!=stream.get("process",{}).get(k) for k in ("pid","created","exe")) or not lab.record_owned(record):
        raise RuntimeError("Scenario event archive does not match the active SDK process")
    return {**stream,"directory":str(directory),"source":"scenario launch record matched to owned SDK"}


def role_positions(actors,roles,boss):
    healer_index=ranged_index=0
    result={}
    for actor in actors:
        name=actor["Char"]
        if roles[name]=="Healer":
            dy=(-10,0,10)[healer_index]; healer_index+=1; dx=5
        elif roles[name]=="Tank":
            dx,dy=32,0
        elif actor["Class"]=="rogue":
            dx,dy=17,4
        elif actor["Class"]=="hunter":
            # Begin inside Pack's40yd party radius of the eastern tank.
            # A hunter left at room center cannot reach the tank in time
            # to provide speed during the three-second Swarm windup.
            dx,dy=30*math.cos(math.pi/6),30*math.sin(math.pi/6)
            ranged_index+=1
        else:
            dy=(-20,-7,7,20)[ranged_index]; ranged_index+=1; dx=-3
        result[name]={"x":3273.376709+dx,"y":-3475.876709+dy}
    return result


def stationary_positions(actors,roles):
    """Keep Anub central and the guard tank within northern healer support."""
    result={}
    healers={"priest":(-7,29),"paladin":(9,32),"druid":(24,28)}
    ranged={"mage":(20,32),"warlock":(15,33),"hunter":(-20,24),"shaman":(-15,24)}
    for index,actor in enumerate(actors):
        name=actor["Char"]
        if index==0:dx,dy=0,0
        elif roles[name]=="Tank":dx,dy=0,36
        elif roles[name]=="Healer":dx,dy=healers[actor["Class"]]
        elif actor["Class"]=="rogue":dx,dy=0,4
        else:dx,dy=ranged[actor["Class"]]
        result[name]={"x":3273.376709+dx,"y":-3475.876709+dy}
    return result


def validate_guard_support(navigation,configs):
    """Require two planned healers after native anchor projection, before GO."""
    for name,c in configs.items():
        if not (c.get("stationary") and c.get("role")=="Tank" and not c.get("main")):
            continue
        point=navigation[name]["chosen"][0]
        support=[]
        for hname,hconfig in configs.items():
            if hconfig.get("role")!="Healer":continue
            other=navigation[hname]["chosen"][0]
            distance=math.dist([point[k] for k in ("x","y","z")],[other[k] for k in ("x","y","z")])
            support.append({"character":hname,"distance":distance,"within_planned_range":distance<=38})
        navigation[name]["healer_support"]={"source":"native-verified planned anchors; not live spell eligibility",
            "maximum_distance":38,"required_healers":2,"healers":support}
        if sum(row["within_planned_range"] for row in support)<2:
            raise ValueError(f"{name}: fewer than two healer anchors support the guard point")
        coverage=[]
        for other,policy in configs.items():
            required=policy.get("guard_support_required",policy.get("role")=="Healer")
            if not required:continue
            for phase,chosen in enumerate(navigation[other]["chosen"]):
                distance=math.dist([point[k] for k in ("x","y","z")],[chosen[k] for k in ("x","y","z")])
                coverage.append({"character":other,"anchor_index":phase,"distance":distance,"passed":distance<=30})
        navigation[name]["guard_acquisition_coverage"]={"source":"native projected anchor geometry; actual taunt eligibility remains separate",
            "maximum_planned_distance":30,"actors":coverage}
        if any(not row["passed"] for row in coverage):
            raise ValueError(f"{name}: a supported ranged/healer anchor is outside the guard acquisition area")


def outer_ledge_route():
    """Adjacent WMO ledge vertices, inset 0.15 yd, beginning on the east bridge.

    The R40 platform is too small for the kite, and R50 crosses the trench.
    These follow Stratholme_Raid.wmo collision edges around the actual ledge.
    Static native route and floor checks still run independently before GO.
    """
    return [{"x":x,"y":y} for x,y in (
        (3329.10,-3476.17),(3324.44,-3455.17),(3312.39,-3437.57),(3294.74,-3425.46),
        (3273.75,-3421.54),(3252.73,-3425.46),(3235.08,-3437.57),(3223.02,-3455.17),
        (3218.37,-3476.17),(3223.02,-3497.18),(3235.08,-3514.77),(3252.73,-3526.88),
        (3273.70,-3530.80),(3294.74,-3526.88),(3312.34,-3514.83),(3324.44,-3497.18))]


def compact_sample(sample):
    """Keep time-series state linear in length; retain full action traces at end."""
    result={k:v for k,v in sample.items() if k!="actors"}
    result["actors"]={}
    for name,actor in sample["actors"].items():
        current={k:v for k,v in actor.items() if k!="probe"}
        if actor.get("probe"):
            current["probe"]={k:v for k,v in actor["probe"].items() if k not in ("attempts","spellbook","initial")}
        result["actors"][name]=current
    return copy.deepcopy(result)


def projected_anchor(requested,route):
    """A short reachable prefix may propose a NEW anchor; it still needs recheck."""
    data=route.get("data") or {}
    if route.get("ok") and data.get("status")=="verified":
        return dict(requested),False
    if route.get("ok") or data.get("status")!="partial" or data.get("reason")!="route_unreachable":
        raise ValueError("Route is not a verified path or a projectable navmesh boundary")
    legs=data.get("legs") or []
    waypoints=data.get("waypoints") or []
    if not legs or not waypoints or not legs[-1].get("floor_valid") or legs[-1].get("gap",math.inf)>5 or legs[-1].get("vertical_gap",math.inf)>3:
        raise ValueError("Anchor is too far from verified reachable floor")
    point=waypoints[-1]
    if point.get("map")!=533 or any(not isinstance(point.get(k),(int,float)) or not math.isfinite(point[k]) for k in ("x","y","z")):
        raise ValueError("Projection has no valid native map position")
    if math.dist([requested[k] for k in ("x","y","z")],[point[k] for k in ("x","y","z")])>5:
        raise ValueError("Projection exceeds the explicit five-yard policy")
    return {k:point[k] for k in ("x","y","z")},True


def platform_deviation(route,floor_z):
    points=(route.get("data") or {}).get("waypoints") or []
    if not points:
        raise ValueError("Route has no observed platform floor")
    heights=[p.get("z") for p in points]
    if any(type(z) not in (int,float) or not math.isfinite(z) for z in heights):
        raise ValueError("Route platform height is unknown")
    deviation=max(abs(z-floor_z) for z in heights)
    if deviation>1.25:
        raise ValueError("Route leaves the flat raid platform (slime trench risk)")
    return deviation


def confirmed_native_kill(actor,boss_guid):
    """A local death/visibility observation never substitutes for kill credit."""
    probe=actor.get("probe") or {}
    proof=probe.get("native_kill") or {}
    event=proof.get("event") or {}
    if not isinstance(event,dict) or not isinstance(event.get("data"),dict):
        return False
    victim=event["data"].get("victim")
    if not isinstance(victim,dict):
        return False
    timestamp=event.get("t")
    started=probe.get("started_ms")
    sequence=event.get("seq")
    since=proof.get("since_seq")
    return bool(boss_guid and proof.get("clock")=="game_ms" and event.get("type") in ("kill","party_kill") and
        victim.get("guid")==boss_guid and victim.get("entry")==15956 and
        type(timestamp) in (int,float) and math.isfinite(timestamp) and
        type(started) in (int,float) and math.isfinite(started) and timestamp>=started and
        type(sequence) is int and type(since) is int and sequence>since)


def tank_engagement_proof(raid,sample):
    """A completed owned startup phase, distinct from a current threat table."""
    name=raid.actors[0]["Char"]
    actor=sample.get("actors",{}).get(name,{})
    probe=actor.get("probe") or {}
    seed=probe.get("pull_threat") or {}
    ready=(probe.get("engagement") or {}).get("ready") or {}
    control=ready.get("control") or {}
    timestamps=[probe.get("started_ms"),seed.get("ended_ms"),ready.get("at_ms"),control.get("t"),actor.get("now_ms")]
    if (any(type(t) not in (int,float) or not math.isfinite(t) for t in timestamps)
            or actor.get("probe_owner")!=raid.owner or probe.get("owner")!=raid.owner
            or not actor.get("guid") or actor.get("alive") is not True
            or type(seed.get("landed")) not in (int,float) or not math.isfinite(seed["landed"]) or seed["landed"]<2
            or type(seed.get("heavy_landed")) not in (int,float) or not math.isfinite(seed["heavy_landed"]) or seed["heavy_landed"]<1
            or control.get("target")!=actor["guid"] or control.get("boss")!=raid.boss
            or not timestamps[0]<=timestamps[1]<=timestamps[3]<=timestamps[2]<=timestamps[4]):
        return None
    return {"owner":raid.owner,"main_guid":actor["guid"],"boss_guid":raid.boss,
            "source":"owned_mt_seed_and_melee","clock":"game_ms","landed":seed["landed"],"heavy_landed":seed["heavy_landed"],
            "seed_completed_ms":seed["ended_ms"],"ready_ms":ready["at_ms"],"control":control,
            "observed_ms":actor["now_ms"],"meaning":"completed startup phase; not a current threat-victim claim"}


def early_healer_seed_proof(raid,sample):
    """A fresh during-seed MT melee may release only the three healers."""
    def number(value):
        return type(value) in (int,float) and math.isfinite(value)
    if (not isinstance(sample,dict) or sample.get("errors") or not raid.actors
            or not isinstance(raid.owner,str) or not raid.owner or not isinstance(raid.boss,str) or not raid.boss):
        return None
    actors=sample.get("actors")
    if not isinstance(actors,dict):
        return None
    actor=actors.get(raid.actors[0]["Char"],{})
    if not isinstance(actor,dict) or not isinstance(actor.get("probe"),dict):
        return None
    probe=actor.get("probe") or {}
    seed=probe.get("pull_threat") or {}
    captured=probe.get("early_healer_seed") or {}
    if not isinstance(seed,dict) or not isinstance(captured,dict):
        return None
    control=captured.get("control") or {}
    if not isinstance(control,dict):
        return None
    times=[probe.get("started_ms"),seed.get("started_ms"),seed.get("ended_ms"),
           captured.get("captured_ms"),control.get("t"),actor.get("now_ms")]
    health=actor.get("health") or {}
    if (any(not number(t) for t in times) or not number(vars(raid).get("start_ms")) or raid.start_ms>times[0]
            or not isinstance(health,dict) or not isinstance(actor.get("guid"),str) or not actor["guid"]
            or actor.get("alive") is not True or actor.get("probe_owner")!=raid.owner or probe.get("owner")!=raid.owner
            or probe.get("done") is True or not number(health.get("current")) or not number(health.get("max"))
            or not 0<health["current"]<=health["max"]
            or any(not number(seed.get(k)) or int(seed[k])!=seed[k] for k in ("landed","heavy_landed"))
            or any(not number(captured.get(k)) for k in ("landed","heavy_landed"))
            or seed["landed"]<2 or seed["heavy_landed"]<1
            or captured.get("owner")!=raid.owner or captured.get("main_guid")!=actor["guid"]
            or captured.get("boss_guid")!=raid.boss or captured.get("scope")!="healer_only_startup"
            or captured.get("source")!="owned_mt_during_seed_melee" or captured.get("clock")!="game_ms"
            or captured.get("started_ms")!=times[0] or captured.get("seed_started_ms")!=times[1]
            or captured.get("seed_completed_ms")!=times[2]
            or captured.get("landed")!=seed["landed"] or captured.get("heavy_landed")!=seed["heavy_landed"]
            or control.get("boss")!=raid.boss or control.get("entry")!=15956 or control.get("target")!=actor["guid"]
            or control.get("source")!="native combat.log melee; game_ms"
            or not times[0]<=times[1]<=times[4]<=times[2]<=times[3]<=times[5]<=times[2]+2500
            or times[2]-times[4]>2500):
        return None
    return {"owner":raid.owner,"main_guid":actor["guid"],"boss_guid":raid.boss,
            "scope":"healer_only_startup","source":"owned_mt_during_seed_melee","clock":"game_ms",
            "started_ms":times[0],"seed_started_ms":times[1],"seed_completed_ms":times[2],
            "captured_ms":times[3],"landed":seed["landed"],"heavy_landed":seed["heavy_landed"],
            "control":control,"observed_ms":times[5],"expires_ms":times[2]+2500,
            "meaning":"bounded healer startup release; not a current threat-victim claim"}


def publish_early_healer_seed(raid,sample):
    """Publish the optional early fact to owned healer roles, preserving main_ready."""
    if (not vars(raid).get("armed") or vars(raid).get("strategy")!="stationary"
            or vars(raid).get("start_ms") is None):
        return None
    proof=early_healer_seed_proof(raid,sample)
    if not proof:
        return None
    roles=vars(raid).get("roles") or {}
    targets={a["Char"] for a in raid.actors if roles.get(a["Char"])=="Healer"}
    if len(targets)!=3:
        return {"state":"healer_roster_unconfirmed","proof":proof}
    previous=vars(raid).get("early_healer_publication") or {}
    previous_proof=previous.get("proof") or {}
    same=all(previous_proof.get(k)==proof[k] for k in ("owner","main_guid","boss_guid","started_ms","seed_completed_ms"))
    acknowledged=set(previous.get("acknowledged",[]))&targets if same else set()
    if acknowledged==targets:
        return previous
    code=('local c,s=concurrency_probe_config,concurrency_probe_state; '
          'if concurrency_probe_owner~='+lua_value(raid.owner)+' or not c or c.owner~='+lua_value(raid.owner)+
          ' or c.role~="Healer" or c.main_guid~='+lua_value(proof["main_guid"])+
          ' or c.boss~='+lua_value(raid.boss)+' or not c.require_tank_ready or not c.stationary '
          'or not s or s.owner~='+lua_value(raid.owner)+' or type(s.started_ms)~="number" '
          'or math.abs(s.started_ms-'+lua_value(proof["started_ms"])+')>2000 '
          'or now()<'+lua_value(proof["observed_ms"])+' or now()>'+lua_value(proof["expires_ms"])+
          ' then return false end; c.healer_seed_ready='+lua_value(proof)+';return true')
    try:
        with lab.deadline_scope(time.monotonic()+2):
            receipts,failures=raid.collect(lambda a:raid.lua(a["Char"],code)
                if a["Char"] in targets-acknowledged else None,"early_healer_seed_publication")
    except Exception as error:
        return {"state":"publication_unconfirmed","proof":proof,"error":str(error)}
    acknowledged.update(n for n in targets if receipts.get(n) is True)
    receipt={"state":"published" if acknowledged==targets else "publication_partial","proof":proof,
             "acknowledged":sorted(acknowledged),"refused":sorted(targets-acknowledged),"errors":failures}
    raid.early_healer_publication=receipt
    return receipt


def publish_mt_recovery(raid,sample):
    """Publish short-lived, settled MT-self aura evidence after owned battle-res."""
    def number(value):
        return type(value) in (int,float) and math.isfinite(value)
    def healthy(value):
        return (isinstance(value,dict) and number(value.get("current")) and number(value.get("max"))
                and 0<value["current"]<=value["max"])
    if not vars(raid).get("armed") or not number(vars(raid).get("start_ms")) or sample.get("errors"):
        return None
    actors=vars(raid).get("actors") or []
    if not actors:
        return None
    name=actors[0]["Char"]
    actor=sample.get("actors",{}).get(name,{})
    probe=actor.get("probe") or {}
    count=probe.get("battle_resurrections")
    started,stamp=probe.get("started_ms"),actor.get("now_ms")
    owner=vars(raid).get("owner")
    guid=actor.get("guid")
    if (not owner or actor.get("probe_owner")!=owner or probe.get("owner")!=owner
            or not isinstance(guid,str) or not guid or actor.get("alive") is not True
            or not healthy(actor.get("health")) or probe.get("done") is True
            or not number(count) or count<1 or int(count)!=count
            or not number(started) or not number(stamp) or not raid.start_ms<=started<=stamp):
        return None
    key=(owner,guid,started,int(count))
    state=vars(raid).get("mt_recovery_publication")
    if isinstance(state,dict) and state.get("key",())[:3]==key[:3] and state["key"][3]>count:
        return {"state":"stale_recovery_snapshot","recovery":int(count)}
    if not isinstance(state,dict) or state.get("key")!=key:
        state={"key":key,"absent_since":{},"absent_reads":{}}
    if number(state.get("first_observed_ms")) and stamp>state["first_observed_ms"]+35000:
        return {"state":"recovery_window_expired","recovery":int(count)}
    if number(state.get("last_query_ms")) and stamp-state["last_query_ms"]<1000:
        return {"state":"throttled","recovery":int(count)}
    state["last_query_ms"]=stamp
    query=('local c,p=concurrency_probe_config,concurrency_probe_state; '
           'if concurrency_probe_owner~='+lua_value(owner)+' or not c or c.owner~='+lua_value(owner)+
           ' or not p or p.owner~='+lua_value(owner)+' or c.main_guid~='+lua_value(guid)+
           ' or me.guid()~='+lua_value(guid)+' or p.started_ms~='+lua_value(started)+
           ' or p.battle_resurrections~='+lua_value(int(count))+
           ' or p.waiting_for_resurrection or not me.alive() then return nil end; '
           'local a=me.auras();return {owner=concurrency_probe_owner,guid=me.guid(),alive=me.alive(),'
           'health=me.health(),position=me.position(),observed_ms=now(),started_ms=p.started_ms,'
           'recovery=p.battle_resurrections,auras=a,source="owned_mt_self_auras"}')
    try:
        with lab.deadline_scope(time.monotonic()+2):
            observed=raid.lua(name,query)
    except Exception as error:
        return {"state":"self_observation_unknown","error":str(error),"recovery":int(count)}
    if (not isinstance(observed,dict) or observed.get("owner")!=owner or observed.get("guid")!=guid
            or observed.get("started_ms")!=started or observed.get("recovery")!=count
            or observed.get("alive") is not True or not healthy(observed.get("health"))
            or observed.get("source")!="owned_mt_self_auras"
            or not number(observed.get("observed_ms")) or observed["observed_ms"]<stamp
            or not isinstance(observed.get("position"),dict)
            or any(not number(observed["position"].get(k)) for k in ("x","y","z"))):
        return {"state":"self_observation_rejected","recovery":int(count)}
    raid.mt_recovery_publication=state
    at=observed["observed_ms"]
    if "first_observed_ms" not in state:
        state["first_observed_ms"]=at
    first=state["first_observed_ms"]
    if at>first+35000:
        return {"state":"recovery_window_expired","recovery":int(count)}
    raw=observed.get("auras")
    if not isinstance(raw,list) or not raw or len(raw)>128:
        state["absent_since"].clear();state["absent_reads"].clear()
        return {"state":"self_aura_observation_unknown","recovery":int(count)}
    auras=[]
    for aura in raw:
        if (not isinstance(aura,dict) or type(aura.get("spell")) is not int or aura["spell"]<=0
                or type(aura.get("harmful")) is not bool
                or not isinstance(aura.get("caster",{}),dict)
                or aura.get("caster",{}).get("guid") is not None and not isinstance(aura["caster"]["guid"],str)):
            state["absent_since"].clear();state["absent_reads"].clear()
            return {"state":"self_aura_observation_unknown","recovery":int(count)}
        left=aura.get("seconds_left")
        if left is not None and (not number(left) or left<=0):
            continue
        if aura["harmful"] is False:
            auras.append({k:aura[k] for k in ("spell","harmful","caster","seconds_left","duration") if k in aura})
    if not auras:
        state["absent_since"].clear();state["absent_reads"].clear()
        return {"state":"self_beneficial_aura_observation_unknown","recovery":int(count)}
    # Installed Spell.dbc class-family buff/greater-buff IDs; no proc-only components.
    groups={'fortitude': [1243, 1244, 1245, 2791, 10937, 10938, 21562, 21564, 23947, 23948, 25389, 25392, 39231, 43939, 48161, 48162], 'mark': [1126, 5232, 5234, 6756, 8907, 9884, 9885, 21849, 21850, 24752, 26990, 26991, 39233, 48469, 48470], 'kings': [20217, 25898, 43223, 56525, 58054], 'sanctuary': [20911, 25899]}
    present={a["spell"] for a in auras}
    missing={}
    for group,ids in groups.items():
        if present.intersection(ids):
            missing[group]=False
            state["absent_since"].pop(group,None);state["absent_reads"].pop(group,None)
        else:
            state["absent_since"].setdefault(group,at)
            state["absent_reads"][group]=state["absent_reads"].get(group,0)+1
            missing[group]=True if state["absent_reads"][group]>=2 and at-state["absent_since"][group]>=1000 else None
    fact={"schema":1,"owner":owner,"realm":raid.name,"main_guid":guid,"started_ms":started,
          "recovery":int(count),"recovery_id":f"{owner}:{guid}:{started}:{int(count)}",
          "source":"owned_mt_self_auras","clock":"game_ms","alive":True,
          "health":observed["health"],"position":observed["position"],"auras":auras,
          "observed_ms":at,"first_observed_ms":first,"request_until_ms":first+20000,
          "window_until_ms":first+35000,"expires_ms":min(at+2500,first+35000),
          "missing":missing,"equivalents":groups,
          "absence_policy":"two nonempty MT-self beneficial-aura observations separated by >=1 game second"}
    code=('if concurrency_probe_owner~='+lua_value(owner)+' or not concurrency_probe_config '
          'or concurrency_probe_config.owner~='+lua_value(owner)+' or concurrency_probe_config.main_guid~='+lua_value(guid)+
          ' then return false end; concurrency_probe_config.mt_recovery='+lua_value(fact)+';return true')
    try:
        with lab.deadline_scope(time.monotonic()+2):
            receipts,failures=raid.collect(lambda a:raid.lua(a["Char"],code),"mt_recovery_publication")
    except Exception as error:
        return {"state":"publication_unconfirmed","fact":fact,"error":str(error)}
    receipt={"state":"published" if not failures and all(receipts.get(a["Char"]) is True for a in actors) else "publication_partial","fact":fact,"acknowledged":[n for n,v in receipts.items() if v is True],"errors":failures}
    sample["recovery_publication"]=receipt
    return receipt


class TacticalRaid(Raid):
    def window_complete(self,sample):
        complete=super().window_complete(sample)
        actors=vars(self).get("actors",[])
        killed=any(confirmed_native_kill(sample["actors"].get(a["Char"],{}),vars(self).get("boss")) for a in actors)
        if killed:
            return True
        boss=sample.get("boss") or {}
        floor=vars(self).get("arena_floor")
        if floor is not None and type(boss.get("z")) in (int,float) and abs(boss["z"]-floor)>8:
            self.encounter_anomaly={"kind":"boss_vertical_observation","observed_z":boss["z"],"floor_z":floor,
                "wall_time":sample.get("wall_time"),"interpretation":"server movement versus SDK decoding remains unclassified"}
            self.capture_packets(force=True)
            raise RuntimeError("Boss observation left the encounter floor; ending for movement diagnostics")
        for actor in actors:
            observed=sample["actors"].get(actor["Char"],{})
            probe=observed.get("probe") or {}
            if probe.get("engagement_error") or (probe.get("done") and probe.get("reason")=="tank_not_established"):
                self.engagement_failure={"character":actor["Char"],"reason":probe.get("reason"),
                    "error":probe.get("engagement_error"),"observed_ms":observed.get("now_ms"),"clock":"game_ms"}
                raise RuntimeError(f"{actor['Char']}: initial engagement failed; ending the owned encounter")
            problem=probe.get("phase_observation_error")
            if problem:
                raise RuntimeError(f"{actor['Char']}: unsafe phase observation: {problem}")
            if probe.get("movement_error"):
                self.movement_failure={"character":actor["Char"],"error":probe["movement_error"]}
                raise RuntimeError(f"{actor['Char']}: unsafe movement policy; ending the owned encounter")
        # Dead actors retain their task to receive ordinary battle resurrection.
        # A verified full wipe still closes immediately instead of waiting out
        # the encounter budget with ten dormant corpse controllers.
        return complete or bool(actors and all(sample["actors"].get(a["Char"],{}).get("alive") is False for a in actors))

    def begin_packet_trace(self,directory):
        self.packet_path=directory/"monster-move-packets.jsonl"
        self.packet_trace_errors=[]
        self.packet_last=0
        owner=lua_value(self.owner)
        self.packet_actor=self.actors[0]["Char"]
        self.packet_attempted=True
        try:
            enabled=self.lua(self.packet_actor,'if concurrency_probe_owner~='+owner+' then error("probe ownership changed") end; '
                'raid_packet_watch_owner='+owner+';client.watch(0x0DD,true);return true')
            if enabled is not True:
                raise RuntimeError("Packet observer enable was not acknowledged")
        except Exception as error:
            self.packet_trace_errors.append({"stage":"enable","error":str(error)})

    def capture_packets(self,force=False):
        if not vars(self).get("packet_attempted") or (not force and time.monotonic()-self.packet_last<2):
            return
        self.packet_last=time.monotonic()
        try:
            packets=self.lua(self.packet_actor,'if raid_packet_watch_owner~='+lua_value(self.owner)+' then return nil end;return client.packets()')
            if packets is None:
                raise RuntimeError("Packet observer ownership changed")
            entry={"clock":"sdk_packet_hook_unix_wall_ms","observer":self.packet_actor,"opcode":0x0DD,
                "polled_wall_ms":int(time.time()*1000),"count":len(packets),"at_capture_cap":len(packets)>=1000,"packets":packets}
            with self.packet_path.open("a",encoding="utf-8") as stream:
                stream.write(json.dumps(entry)+"\n")
        except Exception as error:
            self.packet_trace_errors.append({"stage":"capture","error":str(error)})

    def snapshot(self,allow_partial=False):
        known=getattr(self,"boss",None) or self.state.get("boss_guid")
        if not known:
            sample=super().snapshot(allow_partial)
            if sample.get("boss"):
                self.boss=sample["boss"]["guid"]
            return sample
        boss_query='local boss=units.get('+lua_value(known)+'); if boss and boss.entry~=15956 then boss=nil end; '
        cached_query=('local boss=nil;local ok,observed=pcall(function() return units.observe('+lua_value(known)+') end); '
                      'local boss_present=ok and observed and observed.health~=nil and observed.max_health~=nil; ')
        code=('local p=concurrency_probe_state; local probe=nil; if p then probe={}; '
              'for k,v in pairs(p) do if k~="attempts" and k~="spellbook" and k~="initial" then probe[k]=v end end end; '
              'return {now_ms=now(),simulation_speed=simulation_speed(),guid=me.guid(),alive=me.alive(),'
              'health=me.health(),power=me.power(),position=me.position(),in_combat=me.in_combat(),'
              'boss=boss,boss_known=(boss~=nil or boss_present==true),probe=probe,probe_owner=concurrency_probe_owner}')
        leader=self.actors[0]["Char"]
        actors,errors=self.collect(lambda a:self.lua(a["Char"],(boss_query if a["Char"]==leader else cached_query)+code),"snapshot")
        sample={"realm":self.name,"wall_time":time.time(),"boss":next((a["boss"] for a in actors.values() if a.get("boss")),None),
                "actors":actors,"errors":errors}
        if not sample["boss"]:
            for name,actor in actors.items():
                if name!=leader and actor.get("boss_known"):
                    try:
                        sample["boss"]=self.lua(name,boss_query+'return boss')
                        sample["boss_observer"]=name
                    except Exception as error:
                        errors.append({"stage":"boss_fallback","character":name,"error":str(error)})
                    if sample["boss"]:
                        break
        sample["observation_strategy"]="one preferred rich boss query; cached presence on peers; direct fallback only when needed"
        if not sample["boss"] and not self.armed and not errors:
            sample=super().snapshot(allow_partial)
            if sample.get("boss"):
                self.boss=sample["boss"]["guid"]
        self.last_snapshot=sample
        if errors and not allow_partial:
            raise RuntimeError(f"{self.name}: snapshot failed: {errors}")
        if self.armed and vars(self).get("start_ms") is not None:
            if not allow_partial:
                sample["early_healer_publication"]=publish_early_healer_seed(self,sample)
            if not allow_partial and getattr(self,"strategy","kite")=="stationary" and not vars(self).get("engagement_publication"):
                proof=tank_engagement_proof(self,sample)
                if proof:
                    code=('if concurrency_probe_owner~='+lua_value(self.owner)+' or not concurrency_probe_config '
                          'or concurrency_probe_config.owner~='+lua_value(self.owner)+' then return false end; '
                          'concurrency_probe_config.main_ready='+lua_value(proof)+';return true')
                    receipts,failures=self.collect(lambda a:self.lua(a["Char"],code),"initial_engagement_publication")
                    self.engagement_publication={"proof":proof,"acknowledged":[n for n,v in receipts.items() if v is True],
                        "refused":[a["Char"] for a in self.actors if receipts.get(a["Char"]) is not True],"errors":failures}
                    if failures or any(receipts.get(a["Char"]) is not True for a in self.actors):
                        raise RuntimeError("Owned tank engagement phase could not be published to every role")
                    sample["engagement_publication"]=self.engagement_publication
            dead={}
            for actor in actors.values():
                health=actor.get("health") or {}
                if actor.get("alive") is False and health.get("current")==0 and health.get("max",0)>0:
                    dead[actor["guid"]]={"owner":self.owner,"source":"owned_player_self_snapshot",
                        "observed_ms":actor["now_ms"],"alive":False,"health":health,
                        "position":actor["position"],"in_combat":actor["in_combat"]}
            if dead:
                code=('if concurrency_probe_owner~='+lua_value(self.owner)+' then return false end; '
                      'concurrency_probe_config.friend_states='+lua_value(dead)+';return true')
                receipts,failures=self.collect(lambda a:self.lua(a["Char"],code),"self_death_observation")
                sample["friend_observations"]={"source":"owned actor self snapshots; game_ms; 2s freshness",
                    "dead_guids":list(dead),"acknowledged":[n for n,v in receipts.items() if v is True],"errors":failures}
        if not allow_partial:
            sample["recovery_publication"]=publish_mt_recovery(self,sample)
        self.capture_packets()
        return sample

    def finish(self,sample=None):
        super().finish(sample)
        self.capture_packets(force=True)
        if vars(self).get("packet_attempted"):
            try:
                disabled=self.lua(self.packet_actor,'if raid_packet_watch_owner~='+lua_value(self.owner)+' then return false end; '
                    'client.watch(0x0DD,false);raid_packet_watch_owner=nil;return true')
                if disabled is not True:
                    raise RuntimeError("Packet observer ownership changed; left untouched")
            except Exception as error:
                self.packet_trace_errors.append({"stage":"disable","error":str(error)})
        # Keep frequent RPC samples small. Read detailed traces once the owned
        # controllers are stopped and actors extracted, with the measured
        # endpoint unchanged. Late completions do not enter its action trace.
        previous=self.io_deadline
        self.io_deadline=time.monotonic()+30
        try:
            code=('local p=concurrency_probe_state; if not p or p.owner~='+lua_value(self.owner)+
                ' then error("controller trace owner changed") end; '
                'return {attempts=p.attempts,spellbook=p.spellbook,initial=p.initial}')
            traces,self.trace_errors=self.collect(lambda a:self.lua(a["Char"],code),"controller_trace")
            for name,trace in traces.items():
                actor=self.end["actors"].get(name)
                if not actor or not actor.get("probe"):
                    continue
                end_ms=actor["now_ms"]
                if actor["probe"].get("started_ms") is not None:
                    end_ms=min(end_ms,actor["probe"]["started_ms"]+self.seconds*1000)
                rows=trace.get("attempts") or []
                within=[r for r in rows if r.get("completed_ms",r.get("at_ms",math.inf)+r.get("elapsed_ms",0))<=end_ms]
                actor["probe"].update(attempts=within,spellbook=trace.get("spellbook"),initial=trace.get("initial"))
                actor["controller_trace"]={"collected":"after owned stop and extraction","measured_end_ms":end_ms,
                    "excluded_late_entries":len(rows)-len(within)}
        finally:
            self.io_deadline=previous

    def validate_anchors(self,configs):
        self.navigation={}
        for actor in self.actors:
            name=actor["Char"]
            c=configs[name]
            points=[{**(c["tank_anchor"] if c["main"] else c["anchor"]),"z":c["floor_z"]}]
            if c["main"]:
                points.extend({**p,"z":c["floor_z"]} for p in c["kite"])
                points.append({**c["kite"][0],"z":c["floor_z"]})
            elif c.get("swarm_anchor"):
                points.append({**c["swarm_anchor"],"z":c["floor_z"]})
            self.navigation[name]={"requested":copy.deepcopy(points),"checks":[],"projected":[]}
            for attempt in range(len(points)+1):
                code=('raid_route_result=nil; local id=task.spawn("concurrency_route",function() '
                      'raid_route_result=await(world.route('+lua_value(points)+',{map=533}),35); end); '
                      'concurrency_probe_owned_tasks[id]=true; return true')
                self.lua(name,code)
                timeout=GameDeadline(self.game_ms(self.snapshot()),40,self.speed,f"{name} route preflight")
                while True:
                    value=self.lua(name,"return {now_ms=now(),result=raid_route_result}")
                    if timeout.expired(value["now_ms"]):
                        raise TimeoutError(f"{name}: route preflight expired")
                    route=value.get("result")
                    if route:
                        break
                    self.pause()
                self.navigation[name]["checks"].append(route)
                # Static traversability does not establish hazard safety. The
                # lower trench applied native Slime 28801 in the R50 trial.
                deviation=platform_deviation(route,c["floor_z"])
                self.navigation[name].setdefault("floor_checks",[]).append({"max_deviation":deviation,"allowed":1.25})
                if route.get("ok") and (route.get("data") or {}).get("status")=="verified":
                    break
                blocked=(route.get("data") or {}).get("blocked_leg",0)-1
                if not 0<=blocked<len(points):
                    raise RuntimeError(f"{name}: no confirmed blocked route leg")
                point,changed=projected_anchor(points[blocked],route)
                if not changed or math.dist([point[k] for k in ("x","y","z")],[points[blocked][k] for k in ("x","y","z")])<.05:
                    raise RuntimeError(f"{name}: projection made no progress")
                self.navigation[name]["projected"].append({"index":blocked,"requested":points[blocked],"chosen":point})
                points[blocked]=point
            else:
                raise RuntimeError(f"{name}: route projections never verified")
            self.navigation[name]["chosen"]=points
            key="tank_anchor" if c["main"] else "anchor"
            c[key]={k:points[0][k] for k in ("x","y")}
            if c["main"]:
                c["kite"]=[{k:p[k] for k in ("x","y")} for p in points[1:-1]]
            elif c.get("swarm_anchor"):
                c["swarm_anchor"]={k:points[1][k] for k in ("x","y")}
        validate_guard_support(self.navigation,configs)

    def prepare(self,seconds):
        baseline=super().prepare(seconds)
        boss=baseline["boss"]
        self.arena_floor=boss["z"]
        stationary=getattr(self,"strategy","kite")=="stationary"
        anchors=stationary_positions(self.actors,self.roles) if stationary else role_positions(self.actors,self.roles,boss)
        main=self.actors[0]["Char"]; off=self.actors[1]["Char"]
        # The native instance boundary is centered here, west of the boss spawn.
        # Every requested leg is still independently checked on this realm.
        room_x,room_y=3273.376709,-3475.876709
        kite=[anchors[main],anchors[main]] if stationary else outer_ledge_route()
        phase_script=source_text(self,"anubrekhan_phases.lua")
        script=source_text(self,"anubrekhan_tactics.lua")
        configs={}
        for index,actor in enumerate(self.actors):
            name=actor["Char"]
            config={"role":self.roles[name],"boss":self.boss,"main":name==main,"stationary":stationary,
                    "prepull_protection":stationary and self.roles[name]=="Healer",
                    "require_tank_ready":stationary,"seconds":seconds,"go":False,"owner":self.owner,
                    "guard_support_required":stationary and (self.roles[name]=="Healer" or self.roles[name]=="DPS" and actor["Class"]!="rogue"),
                    "maintain_sanctuary":actor["Spec"]=="protpaladin",
                    "main_guid":baseline["actors"][main]["guid"],"off_guid":baseline["actors"][off]["guid"],
                    "roster":[baseline["actors"][a["Char"]]["guid"] for a in self.actors],
                     "anchor":anchors[name],"tank_anchor":copy.deepcopy(kite[0]),"floor_z":boss["z"],
                     "arena_center":{"x":room_x,"y":room_y} if stationary else None,
                     "swarm_anchor":({"x":room_x-3,"y":room_y+34} if actor["Class"]=="rogue" else anchors[name]) if stationary else
                         {"x":room_x+(-4 if index%2==0 else 4),"y":room_y+(index//2-2)*4},
                    "kite":copy.deepcopy(kite)}
            if actor["Class"]=="hunter":
                config["pack_escort"]={"enabled":False,"center":{"x":room_x,"y":room_y}}
            if stationary and actor["Class"]=="shaman" and actor.get("Race")=="draenei":
                config["raid_haste_spell"]=32182
            configs[name]=config
        self.validate_anchors(configs)
        for actor in self.actors:
            name=actor["Char"]; config=configs[name]
            owner=lua_value(self.owner)
            code=('if concurrency_probe_owner~='+owner+' then error("probe ownership changed") end; '
                  'local previous={} for _,t in ipairs(task.list()) do previous[t.id]=true end; '
                  'concurrency_probe_config='+lua_value(config)+'; anubrekhan_phase_policy=(function() '+phase_script+' end)(); '+script+
                  '; for _,t in ipairs(task.list()) do if not previous[t.id] then concurrency_probe_owned_tasks[t.id]=true end end; '
                  'concurrency_probe_state.owner='+owner+'; return true')
            self.lua(name,code)
        if stationary:
            self.wait_opening_protection(baseline)
        return baseline

    def wait_opening_protection(self,baseline):
        spells={"priest":[(48066,1),(48068,1)],"paladin":[(53563,1)],
                "druid":[(48443,1),(48441,1),(48451,3)]}
        healers=[a for a in self.actors if self.roles[a["Char"]]=="Healer"]
        if len(healers)!=3 or {a["Class"] for a in healers}!=set(spells):
            raise RuntimeError("Opening protection requires the verified three-healer roster")
        desired={a["Char"]:{"caster":baseline["actors"][a["Char"]]["guid"],"spells":spells[a["Class"]]} for a in healers}
        main=self.actors[0]["Char"]
        owner=lua_value(self.owner)
        guard='if concurrency_probe_owner~='+owner+' then error("opening protection ownership changed") end; '
        self.opening_protection={"desired":desired,"source":"fresh main-tank me.auras; before GO","clock":"game_ms"}
        previous=self.io_deadline
        window=None
        try:
            self.io_deadline=time.monotonic()+75
            while True:
                states,errors=self.collect(lambda a:self.lua(a["Char"],guard+'return concurrency_probe_state.prepull_protection')
                    if a["Char"] in desired else None,"opening_protection")
                target=self.lua(main,guard+'return {now_ms=now(),alive=me.alive(),combat=me.in_combat(),auras=me.auras()}')
                if window is None:
                    window=GameDeadline(target["now_ms"],25,self.speed,"opening protection")
                    self.io_deadline=window.wall_deadline
                expired=window.expired(target["now_ms"])
                check=opening_protection_check(target.get("auras"),desired)
                self.opening_protection.update(states=states,target_self=target,check=check,errors=errors,timing=window.evidence())
                if errors or target.get("alive") is not True or target.get("combat") is not False:
                    raise RuntimeError("Opening protection observation or idle state failed")
                if any(isinstance(states.get(n),dict) and states[n].get("error") for n in desired):
                    raise RuntimeError("Opening protection readiness failed")
                if expired:
                    raise TimeoutError("Opening protection was not observed before GO")
                if all(isinstance(states.get(n),dict) and states[n].get("done") is True for n in desired) and check["passed"]:
                    self.opening_protection["passed"]=True
                    return
                self.pause()
        finally:
            self.io_deadline=previous


def publish_attempt_report(directory,report):
    """Keep diagnostic publication contention separate from gameplay failure."""
    primary=directory/"report.json"
    publication=report.get("report_publication")
    path=Path(publication["path"]) if publication else primary
    try:
        lab.write_json(path,report)
    except PermissionError as error:
        # A Windows reader may deny delete-sharing beyond write_json's bounded
        # retry. Keep the stale primary and publish the complete result at a
        # fresh name. Later writes retain this destination for the same run.
        path=directory/("report-recovered-"+uuid.uuid4().hex+".json")
        report["report_publication"]={"path":str(path),"primary":str(primary),
            "primary_may_be_stale":True,"error":str(error),"type":type(error).__name__}
        lab.write_json(path,report)
    return path


def run_attempt(raid,seconds,directory,prepared=False,readiness=None):
    report={"instance":raid.name,"seconds_limit":seconds,"duration_unit":"game_seconds",
            "controller":{"kind":"sdk_lua","autonomous":False,"name":"Anub'Rekhan role tactics v23",
                "strategy":getattr(raid,"strategy","kite")},
            "samples":[],"kill_confirmed":False,"preparation_completed":False,"combat_started":False,
            "cleanup":"administrative extraction after measurement; native save/logout on victory, owned restoration otherwise"}
    if getattr(raid,"sdk_pin",None):
        report["sdk_reconnect_pin"]={"path":str(raid.sdk_pin),"sha256":hashlib.sha256(Path(raid.sdk_pin).read_bytes()).hexdigest()}
    if getattr(raid,"sdk_process",None):
        runtime=raid.sdk_process
        report["sdk_runtime"]={"path":runtime["exe"],"sha256":hashlib.sha256(Path(runtime["exe"]).read_bytes()).hexdigest(),
            "process":runtime,"source":"owned scenario process at attempt entry"}
    report["source_sha256"]=freeze_sources(raid,directory)
    report["source_snapshot"]={"path":str(directory/"source"),"captured":"before preparation",
        "lua_and_build_policy":"read from retained snapshot throughout this attempt"}
    stage="preparation"
    try:
        if not prepared:
            prepare(raid,directory)
        else:
            state=build_preflight(raid)
            if any(v["talents"]["points"] or v["combat"] or not v["alive"] for v in state.values()):
                raise RuntimeError("Prepared attempt requires allocated, idle, living characters")
            lab.write_json(directory/"prepared.json",state)
        report["preparation_completed"]=True
        stage="readiness"
        if readiness is not None:
            audit,raw=readiness(raid)
            lab.write_json(directory/"readiness.json",audit)
            lab.write_json(directory/"readiness-snapshot.json",raw)
            report["readiness"]={"passed":audit["passed"],"evidence":str(directory/"readiness.json")}
            if not audit["passed"]:
                raise RuntimeError("Observed raid readiness requirements did not pass; see readiness.json")
        stage="navigation_and_controller_setup"
        report["baseline"]=raid.prepare(seconds)
        report["navigation"]=raid.navigation
        report["opening_protection"]=getattr(raid,"opening_protection",None)
        packet_start=getattr(type(raid),"begin_packet_trace",None)
        if packet_start is not None:
            packet_start(raid,directory)
        # JSONL event timestamps come from time.Now(), while Lua now() and
        # raid.start_ms follow the simulation clock. Preserve both domains.
        report["event_stream"]=active_event_stream(raid)
        report["event_window"]={"clock":"unix_wall_ms","start_ms":int(time.time()*1000),
            "start_source":"before_go_request"}
        stage="go"
        raid.go()
        report["combat_started"]=True
        stage="combat"
        print(f"Tactical encounter running for at most {seconds} game seconds.",flush=True)
        while True:
            sample=raid.snapshot()
            report["samples"].append(compact_sample(sample))
            publish_attempt_report(directory,report)
            if raid.window_complete(sample):
                report["event_window"].update(end_ms=GameDeadline.timestamp(sample["wall_time"])*1000,
                    end_source="final_snapshot.wall_time")
                raid.finish(sample)
                break
            time.sleep(.75)
    except (Exception,KeyboardInterrupt) as error:
        report["error"]=str(error) or type(error).__name__
        report["error_type"]=type(error).__name__
        report["failure_stage"]=stage
    finally:
        event_window=report.get("event_window")
        if event_window is not None and "end_ms" not in event_window:
            event_window.update(end_ms=int(time.time()*1000),end_source="before_cleanup_after_error")
        finish_raid(raid)
        report.update(combat_end=raid.end,metrics=raid.metrics,cleanup_errors=raid.cleanup_errors,timing=raid.timing,
            controller_trace_errors=getattr(raid,"trace_errors",[]))
        report["navigation"]=getattr(raid,"navigation",{})
        report["opening_protection"]=getattr(raid,"opening_protection",None)
        report["encounter_anomaly"]=vars(raid).get("encounter_anomaly")
        report["engagement_failure"]=vars(raid).get("engagement_failure")
        report["engagement_publication"]=vars(raid).get("engagement_publication")
        report["movement_failure"]=vars(raid).get("movement_failure")
        report["packet_observation"]={"path":str(vars(raid).get("packet_path","")),
            "errors":vars(raid).get("packet_trace_errors",[]),"clock":"SDK packet hook wall time; not wire arrival time"}
        if event_window is not None:
            try:
                evidence=encounter_kill(Path(report["event_stream"]["directory"]),event_window["start_ms"],event_window["end_ms"])
                report["kill_confirmed"]=evidence is not None
                if evidence:
                    report["kill_evidence"]=evidence
            except (Exception,KeyboardInterrupt) as error:
                report["kill_evidence_error"]={"type":type(error).__name__,"message":str(error)}
                report.setdefault("error","Native kill evidence could not be verified")
                report.setdefault("error_type",type(error).__name__)
        try:
            publish_attempt_report(directory,report)
        except (Exception,KeyboardInterrupt) as error:
            # Return the report so main can still run the owned restoration.
            report["report_write_error"]={"type":type(error).__name__,"message":str(error)}
            report.setdefault("error","Final attempt report could not be saved")
            report.setdefault("error_type",type(error).__name__)
            print(f"Final attempt report write failed: {error}",file=sys.stderr)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("prepare","run","restore"))
    parser.add_argument("--instance",default="default",type=lab.instance_name)
    parser.add_argument("--seconds",default=600,type=int)
    parser.add_argument("--strategy",choices=("kite","stationary"),default="kite",help="stationary keeps the boss on the inner platform and uses normal defensive support")
    parser.add_argument("--prepared",action="store_true",help="verify and use already prepared actors")
    parser.add_argument("--check-readiness",action="store_true",help="audit exact live fixture capabilities, gear, supplies and pets before pulling")
    parser.add_argument("--min-tank-defense-rating",type=int,help="optional raw rating planning floor; does not establish crit protection")
    parser.add_argument("--min-item-durability-fraction",type=float,default=1.0,help="readiness durability floor; default1.0 requires full repair")
    parser.add_argument("--sdk-binary",type=Path,help="pin an explicitly selected SDK candidate for owned reconnects")
    parser.add_argument("--output",help=argparse.SUPPRESS)
    parser.add_argument("--probe-owner",help=argparse.SUPPRESS)
    args=parser.parse_args()
    if not 30<=args.seconds<=900:
        parser.error("encounter limit must be30..900 game seconds")
    if args.min_tank_defense_rating is not None and not (args.check_readiness and 1<=args.min_tank_defense_rating<=0xFFFFFFFF):
        parser.error("--min-tank-defense-rating requires --check-readiness and a positive uint32 threshold")
    if not math.isfinite(args.min_item_durability_fraction) or not 0<args.min_item_durability_fraction<=1 or (args.min_item_durability_fraction!=1 and not args.check_readiness):
        parser.error("--min-item-durability-fraction requires a finite0..1 fraction and --check-readiness when changed")
    lab.select_instance(args.instance)
    if args.action=="restore":
        if not args.output:
            parser.error("restore requires --output")
        with pin_sdk(args.sdk_binary):
            restore_scenario(args.instance,args.output,args.probe_owner)
        return
    directory=lab.LAB/"raid-attempts"/datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    directory.mkdir(parents=True)
    raid=TacticalRaid(args.instance)
    raid.strategy=args.strategy
    record=lab.records().get("scenario-raid",{})
    # Existing verified runtime is the default pin, not the mutable global build.
    sdk,raid.sdk_process=select_sdk_runtime(args.sdk_binary,record)
    raid.sdk_pin=sdk
    freeze_sources(raid,directory)
    if args.action=="prepare":
        with lab.file_lock(lab.LAB/".operation.lock",timeout=15),pin_sdk(sdk):
            prepare(raid,directory)
        print(json.dumps({"prepared":True,"evidence":str(directory)},indent=2))
        return
    with lab.file_lock(lab.LAB/".operation.lock",timeout=15),pin_sdk(sdk):
        checker=None
        if args.check_readiness:
            from raid_readiness import check_raid
            checker=lambda active:check_raid(active,min_tank_defense_rating=args.min_tank_defense_rating,
                min_item_durability_fraction=args.min_item_durability_fraction)
        report=run_attempt(raid,args.seconds,directory,args.prepared,readiness=checker)
    if raid.cleanup_needed:
        try:
            if report["kill_confirmed"]:
                report["victory_save"]=save_victory(raid,directory,report)
            else:
                report["restored"]=recover_raid(raid,directory)
        except Exception as error:
            if report["kill_confirmed"]:
                report["victory_save"]={"saved":False,"error":str(error)}
            else:
                report["restored"]={"restored":False,"error":str(error)}
    closed=(report.get("victory_save",{}).get("saved") is True if report["kill_confirmed"] else
            report.get("restored",{}).get("restored") is True)
    report["infrastructure_passed"]=("error" not in report and not raid.cleanup_errors and closed)
    report["raid_won"]=report["kill_confirmed"]
    report_path=publish_attempt_report(directory,report)
    print(json.dumps({"infrastructure_passed":report["infrastructure_passed"],"raid_won":report["raid_won"],"report":str(report_path)},indent=2))
    if not report["infrastructure_passed"]:
        reason=report.get("error") or ("owned cleanup failed" if raid.cleanup_errors else "normal ending was not verified")
        raise RuntimeError("Tactical attempt failed: "+reason)


if __name__=="__main__":
    main()

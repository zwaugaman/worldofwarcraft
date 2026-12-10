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
import time
import uuid

import windows_lab as lab
from raid_concurrency import Raid, GameDeadline, finish_raid, restore_guard, recover_raid as base_recover_raid, restore as legacy_restore_scenario


def restore_scenario(name,output,probe_owner=None):
    """Fresh archives let start stage once without a second hub/instance trip."""
    from scenario import Scenario
    lab.select_instance(name)
    scenario=Scenario("raid")
    if scenario.state.get("event_policy")!="per_launch":
        return legacy_restore_scenario(name,output,probe_owner)
    with lab.file_lock(lab.LAB/".operation.lock",timeout=15):
        if probe_owner is not None:
            for char in scenario.names:
                scenario.lua(char,restore_guard(probe_owner))
        for char in scenario.names:
            lab.soap(f"revive {char}")
        scenario.stop()
        scenario.tool("apply",scenario.path,"--hub","--position-only","--restore")
        result=scenario.start()
        if not result["live_verified"] or any(not c["alive"] or c["health"]["current"]!=c["health"]["max"] for c in result["characters"].values()):
            raise RuntimeError(f"{name}: restoration was not verified")
        lab.write_json(Path(output),{"restored":True,"instance":name,"viewer":result["viewer"],
            "recorded_at":result["recorded_at"],"event_stream":scenario.state["event_stream"]})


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
    if driver not in ("raid_prepare.lua","raid_pet_prepare.lua","raid_entrance_clear.lua"):
        raise ValueError("Unknown code-owned preparation driver")
    script=source_text(raid,driver)
    control=source_text(raid,"raid_prepare_control.lua")
    prefix='local control=(function()\n'+control+'\nend)(); '
    owner=uuid.uuid4().hex
    quoted_owner=lua_value(owner)
    ids={}
    attempted=[]
    window=None
    try:
        lab.write_json(directory/(label+"-ownership.json"),{"owner":owner,"phase":label,"game_budget_s":game_seconds,
            "characters":[a["Char"] for a in raid.actors if a["Char"] in configs]})
        for actor in raid.actors:
            name=actor["Char"]
            if name not in configs:
                continue
            # The remote claim records spawned task IDs before the RPC can lose
            # its reply. Cleanup must include this actor even without a local ID.
            attempted.append(name)
            code=prefix+'return control.start('+quoted_owner+','+lua_value(configs[name])+',function()\n'+script+'\nend)'
            with lab.deadline_scope(window.wall_deadline if window is not None else time.monotonic()+15):
                started=raid.lua(name,code)
            if not isinstance(started,dict):
                raise RuntimeError(f"{label}: preparation start was not acknowledged for {name}")
            task_id=started["task_id"]
            if type(task_id) not in (int,float) or not math.isfinite(task_id) or int(task_id)!=task_id or task_id<=0:
                raise RuntimeError(f"{label}: invalid preparation task ID for {name}")
            ids[name]=int(task_id)
            start_ms=GameDeadline.timestamp(started["started_ms"])
            speed=lab.simulation_speed(started["simulation_speed"])
            if window is None:
                window=GameDeadline(start_ms,game_seconds,speed,label+" preparation")
            elif speed!=window.speed:
                raise RuntimeError(f"{label}: actors disagree about simulation speed")
        if window is None:
            return {}
        while True:
            with lab.deadline_scope(window.wall_deadline):
                states={name:raid.lua(name,prefix+'return control.sample('+quoted_owner+')') for name in ids}
            lab.write_json(directory/(label+".json"),states)
            if any(v.get("owned") is not True for v in states.values()):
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
            if all(v["state"].get("done") for v in states.values()):
                return states
            time.sleep(min(1,.5/window.speed))
    finally:
        primary_error=sys.exc_info()[1]
        cleanup={"phase":label,"owner":owner,"task_ids":ids,"attempted":[],
            "remote_task_ids":{},"acknowledged":[],"errors":[]}
        if window is not None:
            cleanup["timing"]=window.evidence()
        first_error=None
        for name in attempted:
            task_id=ids.get(name)
            cleanup["attempted"].append(name)
            try:
                # A failed stop must not skip another actor. Give each
                # request its own wall budget, including on interruption.
                with lab.deadline_scope(time.monotonic()+12):
                    acknowledged=raid.lua(name,prefix+'return control.stop('+quoted_owner+')')
                if not isinstance(acknowledged,dict) or acknowledged.get("owner")!=owner or acknowledged.get("stopped") is not True:
                    raise RuntimeError("Preparation task stop was not acknowledged: "+repr(acknowledged))
                cleanup["remote_task_ids"][name]=acknowledged.get("task_ids",[])
                cleanup["acknowledged"].append(name)
            except (Exception,KeyboardInterrupt) as error:
                first_error=first_error or error
                cleanup["errors"].append({"character":name,"stage":"stop_task",
                    "task_id":task_id,"error":str(error) or type(error).__name__,
                    "error_type":type(error).__name__})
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
            # Keep Python 3.10 support while retaining the original exception.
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
        if (left is None and aura.get("duration") is None or
                type(left) in (int,float) and math.isfinite(left) and left>0):
            return True
    return False


def _missing_buffs(configs,roster):
    missing={}
    for name,config in configs.items():
        buffs=[]
        for buff in config["buffs"]:
            if name not in roster or roster[name]["guid"]!=buff["caster"]:
                raise RuntimeError(name+": buff caster identity changed")
            if not _buff_present(buff,roster):
                buffs.append(buff)
        if buffs:
            missing[name]={**config,"buffs":buffs}
    return missing


def buff_configs(raid,*,evidence=None):
    roster=_buff_roster(raid)
    configs={}
    for actor in raid.actors:
        name=actor["Char"]; spec=actor["Spec"]; own=roster[name]["guid"]
        buffs=[]
        def add(spell,targets):
            buffs.extend({"name":spell,"target":target} for target in targets)
        if spec=="protwarrior":
            add("Defensive Stance",[own])
        elif spec=="protpaladin":
            for spell in ("Righteous Fury","Devotion Aura","Seal of Vengeance"):
                add(spell,[own])
            for target,info in roster.items():
                add("Blessing of Sanctuary" if raid.roles[target]=="Tank" else "Blessing of Wisdom" if info["class"] in ("priest","paladin","druid","mage","warlock","shaman") else "Blessing of Might",[info["guid"]])
        elif spec=="holypaladin":
            add("Concentration Aura",[own]); add("Seal of Wisdom",[own]); add("Blessing of Kings",[r["guid"] for r in roster.values()])
        elif spec=="holy":
            add("Inner Fire",[own])
            for spell in ("Prayer of Fortitude","Prayer of Spirit","Prayer of Shadow Protection"):
                add(spell,[own])
        elif spec=="restodruid":
            add("Gift of the Wild",[own]); add("Tree of Life",[own])
        elif spec=="frost":
            add("Ice Armor",[own]); add("Arcane Brilliance",[own])
        elif spec=="affliction":
            add("Fel Armor",[own])
        elif spec=="marksmanship":
            add("Aspect of the Dragonhawk",[own]); add("Trueshot Aura",[own])
        elif spec=="elemental":
            add("Water Shield",[own])
        if buffs:
            configs[name]={"phase":"buffs","buffs":buffs}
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
    missing=_missing_buffs(configs,roster)
    if evidence is not None:
        evidence.update(roster=roster,desired=configs,missing=missing)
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


def prepare_buffs(raid,directory):
    """Keep request outcomes separate from independently observed aura state."""
    report={"timed_out_requests_relabelled":False}
    try:
        planning={}
        configs=buff_configs(raid,evidence=planning)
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
                retry=_missing_buffs(planning["desired"],observed)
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


def prepare(raid,directory):
    prepare_builds(raid,directory)
    prepare_pets(raid,directory)
    print("Applying raid buffs with native casts, then eating/drinking.",flush=True)
    prepare_buffs(raid,directory)
    # Stamina buffs can increase a companion's maximum health without healing
    # it. Verify/heal again, then restore mana spent on that ordinary healing.
    prepare_pets(raid,directory,label="post-buff-pet-actions")
    prepare_phase(raid,{a["Char"]:{"phase":"rest"} for a in raid.actors},directory,"rest-actions")
    result=build_preflight(raid)
    lab.write_json(directory/"prepared.json",result)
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


class TacticalRaid(Raid):
    def window_complete(self,sample):
        complete=super().window_complete(sample)
        boss=sample.get("boss") or {}
        floor=vars(self).get("arena_floor")
        if floor is not None and type(boss.get("z")) in (int,float) and abs(boss["z"]-floor)>8:
            self.encounter_anomaly={"kind":"boss_vertical_observation","observed_z":boss["z"],"floor_z":floor,
                "wall_time":sample.get("wall_time"),"interpretation":"server movement versus SDK decoding remains unclassified"}
            self.capture_packets(force=True)
            raise RuntimeError("Boss observation left the encounter floor; ending for movement diagnostics")
        # Dead actors retain their task to receive ordinary battle resurrection.
        # A verified full wipe still closes immediately instead of waiting out
        # the encounter budget with ten dormant corpse controllers.
        killed=any(confirmed_native_kill(sample["actors"].get(a["Char"],{}),vars(self).get("boss")) for a in self.actors)
        return complete or killed or all(sample["actors"].get(a["Char"],{}).get("alive") is False for a in self.actors)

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
        code=('local boss=units.get('+lua_value(known)+'); if boss and boss.entry~=15956 then boss=nil end; '
              'local p=concurrency_probe_state; local probe=nil; if p then probe={}; '
              'for k,v in pairs(p) do if k~="attempts" and k~="spellbook" and k~="initial" then probe[k]=v end end end; '
              'return {now_ms=now(),simulation_speed=simulation_speed(),guid=me.guid(),alive=me.alive(),'
              'health=me.health(),power=me.power(),position=me.position(),in_combat=me.in_combat(),'
              'boss=boss,probe=probe,probe_owner=concurrency_probe_owner}')
        actors,errors=self.collect(lambda a:self.lua(a["Char"],code),"snapshot")
        sample={"realm":self.name,"wall_time":time.time(),"boss":next((a["boss"] for a in actors.values() if a.get("boss")),None),
                "actors":actors,"errors":errors}
        if not sample["boss"] and not self.armed and not errors:
            sample=super().snapshot(allow_partial)
            if sample.get("boss"):
                self.boss=sample["boss"]["guid"]
        self.last_snapshot=sample
        if errors and not allow_partial:
            raise RuntimeError(f"{self.name}: snapshot failed: {errors}")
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

    def prepare(self,seconds):
        baseline=super().prepare(seconds)
        boss=baseline["boss"]
        self.arena_floor=boss["z"]
        anchors=role_positions(self.actors,self.roles,boss)
        main=self.actors[0]["Char"]; off=self.actors[1]["Char"]
        # The native instance boundary is centered here, west of the boss spawn.
        # Every requested leg is still independently checked on this realm.
        room_x,room_y=3273.376709,-3475.876709
        kite=outer_ledge_route()
        phase_script=source_text(self,"anubrekhan_phases.lua")
        script=source_text(self,"anubrekhan_tactics.lua")
        configs={}
        for index,actor in enumerate(self.actors):
            name=actor["Char"]
            config={"role":self.roles[name],"boss":self.boss,"main":name==main,"seconds":seconds,"go":False,
                    "main_guid":baseline["actors"][main]["guid"],"off_guid":baseline["actors"][off]["guid"],
                    "roster":[baseline["actors"][a["Char"]]["guid"] for a in self.actors],
                    "anchor":anchors[name],"tank_anchor":copy.deepcopy(kite[0]),"floor_z":boss["z"],
                    "swarm_anchor":{"x":room_x+(-4 if index%2==0 else 4),"y":room_y+(index//2-2)*4},
                    "kite":copy.deepcopy(kite)}
            if actor["Class"]=="hunter":
                config["pack_escort"]={"center":{"x":room_x,"y":room_y}}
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
        return baseline


def run_attempt(raid,seconds,directory,prepared=False,readiness=None):
    report={"instance":raid.name,"seconds_limit":seconds,"duration_unit":"game_seconds",
            "controller":{"kind":"sdk_lua","autonomous":False,"name":"Anub'Rekhan role tactics v7"},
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
            lab.write_json(directory/"report.json",report)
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
        report["encounter_anomaly"]=vars(raid).get("encounter_anomaly")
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
            lab.write_json(directory/"report.json",report)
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
    parser.add_argument("--prepared",action="store_true",help="verify and use already prepared actors")
    parser.add_argument("--check-readiness",action="store_true",help="audit exact live fixture capabilities, gear, supplies and pets before pulling")
    parser.add_argument("--min-tank-defense-rating",type=int,help="optional raw rating planning floor; does not establish crit protection")
    parser.add_argument("--sdk-binary",type=Path,help="pin an explicitly selected SDK candidate for owned reconnects")
    parser.add_argument("--output",help=argparse.SUPPRESS)
    parser.add_argument("--probe-owner",help=argparse.SUPPRESS)
    args=parser.parse_args()
    if not 30<=args.seconds<=660:
        parser.error("encounter limit must be30..660 game seconds")
    if args.min_tank_defense_rating is not None and not (args.check_readiness and 1<=args.min_tank_defense_rating<=0xFFFFFFFF):
        parser.error("--min-tank-defense-rating requires --check-readiness and a positive uint32 threshold")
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
            checker=lambda active:check_raid(active,min_tank_defense_rating=args.min_tank_defense_rating)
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
    lab.write_json(directory/"report.json",report)
    print(json.dumps({"infrastructure_passed":report["infrastructure_passed"],"raid_won":report["raid_won"],"report":str(directory/"report.json")},indent=2))
    if not report["infrastructure_passed"]:
        raise RuntimeError("Tactical attempt did not finish with verified cleanup/restoration")


if __name__=="__main__":
    main()

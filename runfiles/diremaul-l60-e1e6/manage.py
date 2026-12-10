"""Chat-owned, quadruple-speed level-60 DireMaul run. Never targets another realm."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import windows_lab as lab
import exercise_base as base
from focus import choose_focus, NativeKills, caster_priority, anchored_melee_focus, prison_combat_scope
from recovery import recover_owned_party

INSTANCE = "diremaul-l60-e1e6"
CHAT = "01a24900-e1e6-7a10-8fd9-20614801fdc8"
MAIN_BOSSES = {14354, 11486, 11487, 13280, 11489, 11490, 11488, 11492, 11496, 11501, 14321, 14322, 14323, 14324, 14325, 14326, 14327}



def literal(v):
    if v is None:
        return "nil"
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, list):
        return "{" + ",".join(literal(x) for x in v) + "}"
    return "{" + ",".join("[" + literal(k) + "]=" + literal(x) for k, x in v.items()) + "}"


class Dungeon(base.DireMaul):
    def __init__(self):
        # Child-only defaults keep the five-player SDK and preparation tools modest.
        os.environ.setdefault("GOMEMLIMIT","384MiB")
        os.environ.setdefault("GOGC","50")
        os.environ.setdefault("GOMAXPROCS","2")
        pin=lab.read_json(HERE/"private-client.json") if (HERE/"private-client.json").exists() else None
        super().__init__(sdk_binary=base.verified_sdk(pin["path"],pin["sha256"]) if pin else None)

    def rpc(self, method, params=None):
        for attempt in range(4):
            try:return super().rpc(method,params)
            except RuntimeError as error:
                if "not running on their owned RPC port" not in str(error) or attempt==3:raise
                time.sleep(.15)

    def tool(self, *args):
        result = super().tool(*args)
        if args and args[0] == "apply":
            names = ",".join("'" + n + "'" for n in self.names)
            if not self.offline():
                raise RuntimeError("XP lock requires offline owned characters")
            # Native PLAYER_FLAGS_NO_XP_GAIN; retain every other flag.
            lab.sql(f"UPDATE acore_characters.characters SET playerFlags=playerFlags|33554432 WHERE name IN ({names}) AND online=0 AND level=60;")
            rows = lab.sql(f"SELECT name,level,(playerFlags&33554432)<>0 FROM acore_characters.characters WHERE name IN ({names});")
            if len(rows.splitlines()) != 5 or any(row.split("\t")[1:] != ["60", "1"] for row in rows.splitlines()):
                raise RuntimeError("Level-60 native XP lock was not confirmed")
            lab.write_json(self.directory / "level-lock.json", {"source": "native PLAYER_FLAGS_NO_XP_GAIN", "rows": rows.splitlines()})
        return result

    def status(self):
        with redirect_stdout(io.StringIO()):
            result = super().status()
        result["live_verified"] = result["live_verified"] and all(a["level"] == 60 for a in result.get("characters", {}).values())
        lab.write_json(self.directory / "status.json", result)
        return result


def compact(actors):
    return {n: {"level": a["level"], "alive": a["alive"], "hp": a["health"], "power": a["power"],
                "combat": a["in_combat"], "position": a["position"], "phase": (a.get("driver") or {}).get("phase"),
                "failures": (a.get("driver") or {}).get("failures"), "now_ms": a["now_ms"]}
            for n, a in actors.items()}


def owner_state(d):
    p = d.directory / "chat-run.json"
    return lab.read_json(p) if p.exists() else None


def arm(d):
    if lab.clock_state()["speed"] != 4:
        raise RuntimeError("This run is configured for speed 4")
    before = d.status()
    old = owner_state(d)
    if old and len(before.get("characters",{}))==5 and len({a["position"]["map"] for a in before["characters"].values()})==1 and all(a.get("owner") == old["owner"] and a["level"]==60 and a["position"]["map"] in (1,429) and not a.get("group",{}).get("raid") and len(a["group"]["members"])==4 for a in before["characters"].values()):
        return old
    if not before["live_verified"]:
        raise RuntimeError("The five living level-60 players must share the dungeon and have their trained spells")
    for n, a in before["characters"].items():
        if a.get("owner") or any(t["state"] not in ("done", "stopped", "failed") for t in a["tasks"]):
            raise RuntimeError(f"{n} is already controlled")
        if a["gear"]["broken"] or not a["gear"].get("weapon"):
            raise RuntimeError(f"{n} needs equipment repair")
    owner = uuid.uuid4().hex
    record = {"owner": owner, "chat": CHAT, "instance": INSTANCE, "speed": 4,
              "started_at": datetime.now(timezone.utc).isoformat(), "started_wall_ms": time.time() * 1000,
              "started_game_ms": before["characters"][d.names[0]]["now_ms"], "before": before,
              "controller_kind": "SDK Lua supervised by this chat", "native_ai": False,
              "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (HERE / "manage.py", HERE / "party.lua", HERE / "exercise_base.py", HERE / "focus.py", HERE / "interrupts.lua", HERE / "support.lua")},
              "client_process": lab.records()[d.service], "checkpoints": {}, "phase": "running", "observations": []}
    record["client_sha256"] = hashlib.sha256(Path(record["client_process"]["exe"]).read_bytes()).hexdigest()
    lab.write_json(d.directory / "chat-run.json", record)
    text = (HERE / "party.lua").read_text(encoding="utf-8")
    for n in d.names:
        c = {"owner": owner, "leader": before["characters"][d.names[0]]["guid"],
             "healer": before["characters"][d.names[1]]["guid"], "role": d.plan["roles"][n], "tank_guids": [before["characters"][d.names[i]]["guid"] for i in (0,)], "healer_guids": [before["characters"][d.names[i]]["guid"] for i in (1,)],
             "end_at_ms": record["started_game_ms"] + 28800000, "closing_seconds": 600,
             "target": None, "advance": False, "hold": True}
        d.lua(n, 'if diremaul_owner then error("already owned") end; diremaul_config=' + literal(c) + ";" + text + ";return true")
    for n in d.names: d.lua(n,(HERE/"defensives.lua").read_text()+";return true")
    support=(HERE/"interrupts.lua").read_text(encoding="utf-8")
    for actor in d.agents:
        if actor["Class"] in ("warrior","rogue","mage"):
            d.lua(actor["Char"],support+";return true")
    dispels=(HERE/"support.lua").read_text(encoding="utf-8")
    for actor in d.agents:
        if actor["Class"] in ("priest","mage","paladin"):
            d.lua(actor["Char"],dispels+";return true")
    escape=(HERE/"escape.lua").read_text(encoding="utf-8")
    for n in d.names:d.lua(n,escape+";return true")
    d.lua(d.names[1],(HERE/"crowd_control.lua").read_text()+";return true")
    print(json.dumps({"armed": owner, "characters": d.names, "viewer": before["viewer"]}), flush=True)
    return record


def native_key_counts(d,refresh=False):
    cached=getattr(d,"_native_keys",None)
    if cached and not refresh and time.monotonic()-cached[0]<2:return cached[1]
    names=",".join("'"+n+"'" for n in d.names)
    result={n:{"crescent_key":0,"inner_key":0,"courtyard_key":0} for n in d.names}
    entries={18249:"crescent_key",18268:"inner_key",18266:"courtyard_key"}
    # This client's inventory API omits keyring slots. Read the native saved
    # keyring without changing inventory or substituting an interaction ACK.
    rows=lab.sql("SELECT c.name,i.itemEntry,SUM(i.count) FROM acore_characters.character_inventory ci JOIN acore_characters.item_instance i ON i.guid=ci.item JOIN acore_characters.characters c ON c.guid=ci.guid WHERE c.name IN ("+names+") AND ci.bag=0 AND ci.slot BETWEEN 86 AND 117 AND i.itemEntry IN (18249,18268,18266) GROUP BY c.name,i.itemEntry;")
    for row in rows.splitlines():
        name,entry,count=row.split("\t");result[name][entries[int(entry)]]=int(count)
    d._native_keys=(time.monotonic(),result)
    return result


def observe(d):
    actors = d.each(lambda n: d.sample(n, detailed=False))
    lead = d.names[0]
    actors[lead]["objects"] = d.lua(lead, "return {objects=objects.nearby(90),tasks=task.list(),items=items.list(),quests=quests.log(),keys={crescent_key=items.count(18249),inner_key=items.count(18268),courtyard_key=items.count(18266)}}")
    actors[lead]["objects"]["client_key_counts"]=actors[lead]["objects"]["keys"]
    actors[lead]["objects"]["keys"]=native_key_counts(d)[lead]
    lab.write_json(d.directory / "chat-live.json", actors)
    return actors


def route(d, record, tank):
    layout=lab.read_json(HERE / "layout.json")
    kills={int(k) for k in record["checkpoints"]}
    game=tank["now_ms"]
    if game-record.get("native_state_checked_ms",0)>6000:
        saved=lab.sql("SELECT id,data FROM acore_characters.instance WHERE map=429 ORDER BY id DESC LIMIT 1;",timeout=6)
        if saved:
            ident,data=saved.split("\t",1)
            parts=[int(v) for v in data.split() if v.lstrip("-").isdigit()]
            record["native_instance_state"]={"instance_id":int(ident),"raw":data,"states":parts[:23],"observed_game_ms":game}
        record["native_state_checked_ms"]=game
    states=record.get("native_instance_state",{}).get("states",[])
    objects=tank.get("objects",{}).get("objects",[])
    for phase in layout["phases"]:
        key=phase["name"]
        if phase.get("kill") in kills or key in record.get("route_passed",[]):continue
        keys=tank.get("objects",{}).get("keys",{})
        if phase.get("skip_with_key") and keys.get(phase["skip_with_key"],0)>0:continue
        if phase.get("pylon_bit") and len(states)>2 and states[2]&phase["pylon_bit"]:
            record.setdefault("native_pylons",{})[str(phase["pylon_bit"])]=dict(saved=record["native_instance_state"],observed_game_ms=game)
            record.setdefault("route_passed",[]).append(key);continue
        if "state" in phase and len(states)>phase["state"] and states[phase["state"]]>=phase.get("state_min",1):continue
        if phase.get("owned_item") and any(i.get("entry")==phase["owned_item"] and i.get("count",0)>0 for i in tank.get("objects",{}).get("items",[])):
            record.setdefault("route_passed",[]).append(key);continue
        if phase.get("owned_key") and tank.get("objects",{}).get("keys",{}).get(phase["owned_key"],0)>0:
            record.setdefault("native_keys",{})[phase["owned_key"]]={"observed_game_ms":game,"count":tank["objects"]["keys"][phase["owned_key"]]}
            record.setdefault("route_passed",[]).append(key);continue
        if phase.get("started_by") and not phase.get("owned_key"):
            last=(tank.get("driver") or {}).get("interaction") or {}
            if last.get("key")==phase["started_by"] and (last.get("result") or {}).get("ok"):
                record.setdefault("route_passed",[]).append(key);continue
        point=phase["point"]
        if phase.get("pylon_bit"):
            guards=[u for u in tank["nearby"] if u.get("entry") in (11480,11483) and u.get("alive") and u.get("attackable") and all(k in u for k in ("x","y","z")) and math.dist([u[k] for k in ("x","y","z")],[point[k] for k in ("x","y","z")])<70]
            if guards:
                guard=min(guards,key=lambda u:(u.get("reachable") is not True,u.get("path_distance",u.get("distance",999))))
                point={k:guard[k] for k in ("x","y","z")}
                record["pylon_guard_observed"]={"bit":phase["pylon_bit"],"guid":guard["guid"],"entry":guard["entry"],"at_game_ms":game}
        interaction=phase.get("interaction") or {}
        entry=phase.get("kill") or (interaction.get("entry") if interaction.get("kind") in ("loot","gossip_or_loot") else None)
        observed=next((u for u in tank["nearby"] if u.get("entry")==entry and (u.get("alive") if phase.get("kill") else interaction.get("kind")=="gossip_or_loot" or not u.get("alive"))),None) if entry else None
        if observed and all(k in observed for k in ("x","y","z")):
            point={k:observed[k] for k in ("x","y","z")}
        distance=math.dist([point[k] for k in ("x","y","z")],[tank["position"][k] for k in ("x","y","z")])
        if phase.get("optional_loot") and entry in kills and not observed and distance<9 and not tank["in_combat"]:
            missing=record.setdefault("optional_loot_missing_since",{}).setdefault(key,game)
            if game-missing>=10000:
                record.setdefault("unavailable_optional_loot",[]).append({"phase":key,"entry":entry,"at_game_ms":game,"reason":"No corpse observed at the verified boss landing after native kill"})
                record.setdefault("route_passed",[]).append(key);continue
        elif observed:
            record.get("optional_loot_missing_since",{}).pop(key,None)
        if phase.get("reach") and distance<6 and not tank["in_combat"] and not any(u.get("alive") and u.get("attackable") and u.get("reaction")=="hostile" and u.get("distance",999)<16 and abs(u.get("z",-999)-tank["position"]["z"])<4 and u.get("in_sight") is True and u.get("reachable") is True for u in tank["nearby"]):
            record.setdefault("route_passed",[]).append(key);continue
        if phase.get("door") and any(o.get("entry")==phase["door"] and o.get("state")=="open" for o in objects):
            record.setdefault("route_passed",[]).append(key);continue
        record["current_phase_kill"]=phase.get("kill")
        record["current_phase_pylon_bit"]=phase.get("pylon_bit")
        return key,point,phase.get("interaction")
    record["current_phase_kill"]=None
    record["current_phase_pylon_bit"]=None
    if not MAIN_BOSSES.issubset(kills):
        if set(layout.get("required_bosses",[])).issubset(kills):return "travel_complete" if layout.get("kind")=="travel" else "wing_complete",tank["position"],None
        raise RuntimeError("Route exhausted without the wing's planned native boss kills")
    return "complete",tank["position"],None


def update(d, owner, values):
    body = ";".join("diremaul_config[" + literal(k) + "]=" + literal(v) for k, v in values.items())
    return d.each(lambda n: d.lua(n, 'if diremaul_owner~=' + literal(owner) + ' then error("ownership changed") end;' + body + ";return true"))


def resume_watchdog_tasks(d, record):
    snapshots = d.each(lambda n: d.rpc("script.eval", {"char":n,"code":"return {owner=diremaul_owner,alive=me.alive(),combat=me.in_combat(),tasks=task.list(),now_ms=now()}"}))
    restarted = []
    source = (HERE / "party.lua").read_text(encoding="utf-8")
    for name, response in snapshots.items():
        actor = response.get("result") or {}
        if actor.get("owner") != record["owner"]:
            raise RuntimeError("Ownership changed while recovering a watchdog")
        drivers = [t for t in actor["tasks"] if t["name"] == "diremaul_driver"]
        latest = max(drivers, key=lambda t:t["id"]) if drivers else None
        if not latest or latest["state"] != "failed":
            continue
        if "ran 3s without waiting" not in latest.get("error", ""):
            raise RuntimeError(f"{name} has a non-watchdog driver failure: {latest}")
        prior = [e for e in record.get("watchdog_restarts", []) if e["character"] == name and actor["now_ms"]-e["game_ms"] < 600000]
        if len(prior) >= 3:
            raise RuntimeError(f"Repeated watchdogs for {name} need a different repair")
        result = d.rpc("script.eval", {"char":name,"code":'if diremaul_owner~='+literal(record["owner"])+' then error("ownership changed") end;diremaul_config.resume=true;'+source+';return true'})
        if result.get("result") is not True:
            raise RuntimeError(f"{name} watchdog restart was not acknowledged: {result}")
        record.setdefault("watchdog_restarts", []).append({"character":name,"game_ms":actor["now_ms"],"original_task":latest,"source_sha256":hashlib.sha256(source.encode()).hexdigest()})
        restarted.append(name)
    lab.write_json(d.directory / "chat-run.json", record)
    return restarted


def loop(d, seconds):
    record = arm(d)
    if record.get("supervisor_active") and lab.record_owned(record.get("supervisor_process")):
        raise RuntimeError("This run already has an active owned supervisor")
    window=lab.read_json(HERE/"runtime-window.json")
    if window.get("instance")!=INSTANCE or window.get("chat")!=CHAT:
        raise RuntimeError("Runtime window belongs to another task")
    safe_close=datetime.fromisoformat(window["safe_closure_at"])
    record["supervisor_process"]={"pid":os.getpid(),**lab.process_identity(os.getpid())}
    record["supervisor_active"]=True
    lab.write_json(d.directory/"chat-run.json",record)
    wall_end = time.monotonic() + seconds / 4 + 90
    start = None
    next_kills = 0
    next_print = 0
    target = None
    recovering_since = None
    quiet_recovery_since = None
    seen_engaged = set()
    ledger = NativeKills(d.directory / "events", record["started_wall_ms"], base.BOSSES)
    control_path = d.directory / "chat-control.json"
    stop_reason = "bounded_supervision_window"
    try:
        while time.monotonic() < wall_end:
            try:
                actors = observe(d)
            except RuntimeError as error:
                if "ran 3s without waiting" not in str(error):
                    raise
                record.setdefault("watchdog_observations", []).append({"error":str(error),"observed_at":datetime.now(timezone.utc).isoformat()})
                restarted = resume_watchdog_tasks(d, record)
                print(json.dumps({"watchdog_recovered":restarted}), flush=True)
                continue
            if all(not a["alive"] for a in actors.values()):
                recover_owned_party(d,record)
                target=None;seen_engaged.clear();recovering_since=None
                continue
            tank = actors[d.names[0]]
            game = tank["now_ms"]
            if start is None:
                start = game
            elapsed = (game - start) / 1000
            if any(a["level"] != 60 or a.get("owner") != record["owner"] for a in actors.values()):
                raise RuntimeError("Level or controller ownership changed")
            if game >= next_kills:
                record["checkpoints"] = ledger.poll()
                next_kills = game + 1500
            goal, point, interaction = route(d, record, tank)
            control = lab.read_json(control_path) if control_path.exists() else {}
            if datetime.now(timezone.utc)>=safe_close:
                # This only ends our new pulls. It never releases another
                # owner's runtime or interrupts a fight to meet a timer.
                if not control.get("hold"):
                    control["hold"]=True
                    lab.write_json(control_path,control)
                record["runtime_window_closure"]={"safe_closure_at":window["safe_closure_at"],"observed_at":datetime.now(timezone.utc).isoformat()}
            if control.get("point"):
                point, goal = control["point"], control.get("label", "chat waypoint")
            if control.get("interaction"):
                interaction = control["interaction"]
            threats = {u["guid"]: u for a in actors.values() for u in a.get("threats", []) if u.get("alive")}
            if record.get("escort_guid"):
                threats.update({u["guid"]:u for u in tank["nearby"] if u.get("alive") and u.get("target")==record["escort_guid"] and u.get("reaction")=="hostile"})
            living = {u["guid"]: u for u in tank["nearby"] if u.get("alive") and u.get("attackable") and (u.get("reaction") == "hostile" or (u.get("entry")==record.get("current_phase_kill") and u.get("entry")!=14354 and u.get("reaction")=="neutral"))}
            observed = {u["guid"]: u for u in tank["nearby"]}
            for g,u in living.items():
                if u.get("in_combat") and u.get("distance",999)<30 and any(a["in_combat"] for a in actors.values()):threats.setdefault(g,u)
            seen_engaged.update(threats)
            if target:
                seen_engaged.add(target)
            dead = [n for n, a in actors.items() if not a["alive"]]
            if dead:
                recovering_since = recovering_since or game
                record.setdefault("recovery_episodes", []).append({"at_game_ms": game, "dead": dead}) if not record.get("recovery_episodes") or record["recovery_episodes"][-1]["dead"] != dead else None
            else:
                recovering_since = None
            rescue_active=False
            formation_actors=actors
            healthy = all(a["alive"] and (a.get("driver") or {}).get("phase") not in ("preparing","resurrecting","awaiting_resurrection") and not (a.get("driver") or {}).get("rest_active") and a["health"]["current"] / max(1, a["health"]["max"]) >= .95 and
                (a["power"]["type"].lower() != "mana" or a["power"]["current"] / max(1, a["power"]["max"]) >= .95) for a in formation_actors.values())
            together = all(math.dist([a["position"][k] for k in ("x", "y", "z")], [tank["position"][k] for k in ("x", "y", "z")]) < (18 if n == d.names[1] else 15)
                           and abs(a["position"]["z"] - tank["position"]["z"]) <= 4 for n, a in formation_actors.items())
            cc_guid=record.get("cc_guid")
            if cc_guid not in threats or len(threats)<=1:
                cc_guid=None
            if not cc_guid and len(threats)>=3:
                cc_candidates=[u for g,u in threats.items() if g!=target and u.get("entry") not in MAIN_BOSSES and u.get("type")=="undead" and u.get("in_sight") is True and u.get("distance",100)<28 and u.get("health",0)>2000]
                if cc_candidates:cc_guid=min(cc_candidates,key=lambda u:(caster_priority(u),-u.get("health",0)))["guid"]
            record["cc_guid"]=cc_guid
            if target==cc_guid:target=None
            combat_observed={g:u for g,u in observed.items() if g!=cc_guid}
            combat_threats={g:u for g,u in threats.items() if g!=cc_guid}
            held_boss=next((u for u in living.values() if u.get("entry")==11501 and u.get("in_combat")),None)
            guards=[u for u in living.values() if u.get("entry")==14324 and u.get("in_combat")]
            held_add=min(guards,key=lambda u:u.get("health",999999)) if guards else None
            if held_boss and held_add:
                if target==held_boss["guid"]:target=None
                combat_observed={g:u for g,u in combat_observed.items() if g!=held_boss["guid"]}
                combat_threats={g:u for g,u in combat_threats.items() if g!=held_boss["guid"]}
            target = choose_focus(target, combat_observed, combat_threats, seen_engaged, ledger.guids)
            if not target and not threats and healthy and together and elapsed > 18 and not control.get("hold"):
                candidates = [u for u in living.values() if u.get("distance", 100) <= control.get("pull_range", 12) and
                              u.get("in_sight") is True and u.get("reachable") is True and
                              u.get("path_distance", 999) < 42 and abs(u["z"] - tank["position"]["z"]) < 7]
                if candidates:
                    target = min(candidates, key=lambda u: (u.get("path_distance", u["distance"]),caster_priority(u)))["guid"]
            quiet = (all(not a["in_combat"] and not a.get("threats") for a in formation_actors.values()) if rescue_active else base.quiet_party(actors)) and not target
            conservative,anchor=prison_combat_scope(record,record.get("current_phase_pylon_bit") in (8,16) or control.get("conservative",False),quiet,tank["position"])
            melee_focus=anchored_melee_focus(target,combat_observed,combat_threats,anchor) if conservative and anchor else None
            if goal == "complete" and quiet:
                record["phase"] = "bosses_cleared"
                stop_reason = "all_main_boss_kills_confirmed"
                break
            if goal in ("wing_complete","travel_complete") and quiet:
                record["phase"]="wing_cleared" if goal=="wing_complete" else "between_wings"
                stop_reason=goal
                break
            if dead and not any(a["in_combat"] for a in actors.values()):
                quiet_recovery_since=quiet_recovery_since or game
            else:quiet_recovery_since=None
            if quiet_recovery_since and game - quiet_recovery_since > 90000 and not rescue_active:
                recover_owned_party(d,record)
                target=None;seen_engaged.clear();recovering_since=None
                continue
            if elapsed >= seconds or control.get("hold"):
                if quiet:
                    stop_reason = "chat_hold" if control.get("hold") else "bounded_supervision_window"
                    break
                target = choose_focus(target, observed, threats, seen_engaged, ledger.guids)
            dist = math.dist([point[k] for k in ("x", "y", "z")], [tank["position"][k] for k in ("x", "y", "z")])
            ordinary_doors={177211,177212,177215,177219,177221,177217,179549,179550}
            nearby_closed=[o for o in tank.get("objects",{}).get("objects",[]) if (o.get("entry") in ordinary_doors or (o.get("type")=="door" and o.get("entry") not in {176907,179503})) and o.get("state")=="closed" and o.get("distance",999)<7 and abs(o.get("z",0)-tank["position"]["z"])<4]
            if quiet and healthy and together and nearby_closed:
                door=min(nearby_closed,key=lambda o:o["distance"])
                interaction={"kind":"object","entry":door["entry"],"key":"ordinary_door_"+str(door["entry"])}
                dist=min(dist,door["distance"])
            urgent_loot=bool(interaction and interaction.get("urgent_loot") and any(not u.get("alive") and u.get("entry")==interaction.get("entry") for u in tank["nearby"]))
            interaction_ready = interaction if interaction and quiet and (healthy or urgent_loot) and together and dist < 9 else None
            if interaction_ready:
                # Retry only after observing the previous outcome; commands carry unique IDs.
                last = (tank.get("driver") or {}).get("interaction") or {}
                if last.get("key") == interaction_ready["key"] and game - last.get("at_ms", 0) < 15000:
                    interaction_ready = None
                else:
                    interaction_ready = dict(interaction_ready, id=uuid.uuid4().hex)
            advance = quiet and healthy and together and not target and not control.get("hold") and elapsed > 18 and dist > 4
            if interaction_ready:
                advance = False
            focus = observed.get(target, threats.get(target, {}))
            finishing = bool(focus.get("fleeing") or (focus.get("alive") and focus.get("health", 1) / max(1, focus.get("max_health", 1)) <= .25))
            update(d, record["owner"], {"conservative_pull":conservative,"combat_anchor":anchor,"melee_leash":15,"melee_focus":melee_focus,"melee_hold":bool(conservative and anchor and not melee_focus),"held_boss":held_boss["guid"] if held_boss else None,"held_add":held_add["guid"] if held_add else None,"cc_guid":cc_guid, "target": target, "escort_guid":record.get("escort_guid"), "escort_travel":record.get("escort_travel",False), "finish_runner": finishing, "advance": advance, "point": point, "ending": False, "interaction": interaction_ready})
            record["current_goal"] = goal
            record["latest"] = compact(actors)
            record["last_observed_game_ms"] = game
            record["last_observed_at"] = datetime.now(timezone.utc).isoformat()
            trail=record.setdefault("movement_trail",[])
            if not trail or tank["position"]["map"]!=trail[-1]["point"]["map"] or math.dist([tank["position"][k] for k in ("x","y","z")],[trail[-1]["point"][k] for k in ("x","y","z")])>=5:
                trail.append({"game_ms":game,"point":tank["position"],"goal":goal,"combat":tank["in_combat"]})
                record["movement_trail"]=trail[-1600:]
            record["observations"].append({"game_ms": game, "goal": goal, "target": target, "actors": compact(actors)})
            record["observations"] = record["observations"][-160:]
            lab.write_json(d.directory / "chat-run.json", record)
            if elapsed >= next_print:
                print(json.dumps({"elapsed": round(elapsed, 1), "goal": goal, "target": target, "healthy": healthy, "together": together, "distance": round(dist, 1),
                                  "checkpoints": list(record["checkpoints"]), "native":record.get("native_instance_state"), "party": {n: {"hp": a["health"]["current"], "max": a["health"]["max"], "phase": (a.get("driver") or {}).get("phase")} for n, a in actors.items()}}), flush=True)
                next_print = elapsed + 15
            time.sleep(.4)
        else:
            raise TimeoutError("Supervisor real-time watchdog expired")
    except Exception as error:
        stop_reason = "supervisor_error"
        record.setdefault("supervisor_errors", []).append({"type": type(error).__name__, "message": str(error), "observed_at": datetime.now(timezone.utc).isoformat()})
        raise
    finally:
        # Drivers continue defending/healing until explicitly stopped. A window boundary never abandons a pull.
        cleanup_error=None
        try:update(d, record["owner"], {"target": None, "advance": False, "interaction": None})
        except Exception as error:
            cleanup_error=error
            record.setdefault("supervisor_cleanup_errors",[]).append({"type":type(error).__name__,"message":str(error),"at":datetime.now(timezone.utc).isoformat()})
        record["last_window_reason"] = stop_reason
        record["supervisor_active"]=False
        lab.write_json(d.directory / "chat-run.json", record)
        print(json.dumps({"window_end": stop_reason, "report": str(d.directory / "chat-run.json")}), flush=True)
        if cleanup_error and stop_reason!="supervisor_error":raise cleanup_error


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=("setup", "status", "observe", "arm", "loop", "eval", "logout", "resume"))
    p.add_argument("--seconds", type=float, default=600)
    p.add_argument("--char")
    p.add_argument("--payload", type=Path)
    args = p.parse_args()
    lab.select_instance(INSTANCE)
    plan=lab.LAB/"scenarios/diremaul/plan.json"
    if not plan.exists():
        plan.parent.mkdir(parents=True,exist_ok=True)
        lab.write_json(plan,lab.read_json(HERE/"plan-template.json"))
    d = Dungeon()
    if args.action == "setup":
        d.setup()
        print(json.dumps({"ready": True, "names": d.names, "viewer": d.status()["viewer"]}))
    elif args.action == "status":
        s = d.status()
        print(json.dumps({k: v for k, v in s.items() if k != "characters"}, indent=2))
        print(json.dumps(compact(s.get("characters", {})), indent=2))
    elif args.action == "observe":
        print(json.dumps(compact(observe(d)), indent=2))
    elif args.action == "arm":
        arm(d)
    elif args.action == "resume":
        print(json.dumps({"restarted":resume_watchdog_tasks(d,owner_state(d))}))
    elif args.action == "loop":
        loop(d, args.seconds)
    elif args.action == "eval":
        payload = lab.read_json(args.payload)
        print(json.dumps(d.lua(args.char or d.names[0], payload["code"]), indent=2))
    elif args.action == "logout":
        record = owner_state(d)
        actors = observe(d)
        if not base.quiet_party(actors) or any(a.get("owner") != record["owner"] for a in actors.values()):
            raise RuntimeError("Only the quiet chat-owned party may log out")
        d.each(lambda n: d.lua(n, 'task.stop("diremaul_driver");task.stop("chat_interrupts");task.stop("chat_dispels");task.stop("chat_escape");task.stop("chat_crowd_control");task.stop("chat_defensives");task.stop("chat_cloud_avoidance");combat.stop();spells.stop_casting();spells.stop_auto_repeat();return true'))
        d.disconnect_party(record["owner"])
        record["logout_confirmed"] = d.offline()
        original_names=",".join("'"+n+"'" for n in d.names)
        record["saved_characters"] = lab.sql("SELECT name,level,health,map,position_x,position_y,position_z,online FROM acore_characters.characters WHERE name IN ("+original_names+") ORDER BY guid;").splitlines()
        record["saved_achievements"] = lab.sql("SELECT c.name,a.achievement FROM acore_characters.character_achievement a JOIN acore_characters.characters c ON c.guid=a.guid WHERE a.achievement=644;").splitlines()
        record["checkpoints"] = base.confirmed_kills(d.directory / "events", record["started_wall_ms"])
        required = MAIN_BOSSES
        record["phase"] = "complete" if len(record["saved_achievements"]) == 5 and required.issubset({int(k) for k in record["checkpoints"]}) else "saved"
        lab.write_json(d.directory / "chat-run.json", record)
        print(json.dumps({"logout_confirmed": record["logout_confirmed"], "phase": record["phase"], "achievements": record["saved_achievements"]}, indent=2))


if __name__ == "__main__":
    main()

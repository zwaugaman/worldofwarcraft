"""Chat-owned, 4x-speed level-38 Razorfen run. Never targets another realm."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import windows_lab as lab
import exercise_base as base
from ports import reserve_scenario_ports
base.scenario.reserve_scenario_ports = reserve_scenario_ports
from focus import choose_focus, NativeKills, caster_priority

INSTANCE = "deadmines"
CHAT = "01a24805-2b15-74b2-a785-719504c0b8ea"
MAIN_BOSSES = {7355,7357,7356,8567,7358}
ESCORT_PATH = [{'x': 2603.31, 'y': 724.335, 'z': 54.608}, {'x': 2593.38, 'y': 726.272, 'z': 55.112}, {'x': 2588.5, 'y': 733.195, 'z': 55.3959}, {'x': 2572.57, 'y': 752.516, 'z': 54.7182}, {'x': 2558.07, 'y': 748.301, 'z': 54.3559}, {'x': 2539.68, 'y': 777.136, 'z': 46.9515}, {'x': 2527.83, 'y': 800.84, 'z': 44.7471}, {'x': 2496.0, 'y': 785.754, 'z': 39.512}, {'x': 2484.36, 'y': 814.891, 'z': 43.5779}, {'x': 2501.13, 'y': 847.961, 'z': 47.5574}, {'x': 2537.36, 'y': 874.471, 'z': 47.678}, {'x': 2548.49, 'y': 894.651, 'z': 47.6931}, {'x': 2541.48, 'y': 910.51, 'z': 46.1722}, {'x': 2519.4, 'y': 925.633, 'z': 46.515}, {'x': 2527.24, 'y': 951.461, 'z': 49.2807}, {'x': 2541.68, 'y': 976.589, 'z': 50.4122}, {'x': 2554.08, 'y': 973.867, 'z': 50.3616}, {'x': 2575.6, 'y': 950.138, 'z': 52.8459}]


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


class Dungeon(base.Razorfen):
    def tool(self, *args):
        result = super().tool(*args)
        if args and args[0] == "apply":
            names = ",".join("'" + n + "'" for n in self.names)
            if not self.offline():
                raise RuntimeError("XP lock requires offline owned characters")
            # Native PLAYER_FLAGS_NO_XP_GAIN; retain every other flag.
            lab.sql(f"UPDATE acore_characters.characters SET playerFlags=playerFlags|33554432 WHERE name IN ({names}) AND online=0 AND level=38;")
            rows = lab.sql(f"SELECT name,level,(playerFlags&33554432)<>0 FROM acore_characters.characters WHERE name IN ({names});")
            if len(rows.splitlines()) != 5 or any(row.split("\t")[1:] != ["38", "1"] for row in rows.splitlines()):
                raise RuntimeError("Level-38 native XP lock was not confirmed")
            lab.write_json(self.directory / "level-lock.json", {"source": "native PLAYER_FLAGS_NO_XP_GAIN", "rows": rows.splitlines()})
        return result

    def status(self):
        with redirect_stdout(io.StringIO()):
            result = super().status()
        result["live_verified"] = result["live_verified"] and all(a["level"] == 38 for a in result.get("characters", {}).values())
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
        raise RuntimeError("This owned controller is configured for speed 4")
    before = d.status()
    if not before["live_verified"]:
        raise RuntimeError("The five living level-38 players must share the dungeon and have their trained spells")
    old = owner_state(d)
    if old and all(a.get("owner") == old["owner"] for a in before["characters"].values()):
        return old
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
              "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (HERE / "manage.py", HERE / "party.lua", HERE / "exercise_base.py", HERE / "focus.py", HERE / "interrupts.lua")},
              "client_process": lab.records()[d.service], "checkpoints": {}, "phase": "running", "observations": []}
    record["client_sha256"] = hashlib.sha256(Path(record["client_process"]["exe"]).read_bytes()).hexdigest()
    lab.write_json(d.directory / "chat-run.json", record)
    text = (HERE / "party.lua").read_text(encoding="utf-8")
    for n in d.names:
        c = {"owner": owner, "leader": before["characters"][d.names[0]]["guid"],
             "healer": before["characters"][d.names[1]]["guid"], "role": d.plan["roles"][n],
             "end_at_ms": record["started_game_ms"] + 14400000, "closing_seconds": 600,
             "target": None, "advance": False, "hold": True}
        d.lua(n, 'if razorfen_owner then error("already owned") end; razorfen_config=' + literal(c) + ";" + text + ";return true")
    support=(HERE/"interrupts.lua").read_text(encoding="utf-8")
    for actor in d.agents:
        if actor["Class"] in ("warrior","rogue","mage"):
            d.lua(actor["Char"],support+";return true")
    print(json.dumps({"armed": owner, "characters": d.names, "viewer": before["viewer"]}), flush=True)
    return record


def observe(d):
    actors = d.each(lambda n: d.sample(n, detailed=False))
    lead = d.names[0]
    actors[lead]["objects"] = d.lua(lead, "return {objects=objects.nearby(90),tasks=task.list(),items=items.list(),quests=quests.log(),escort=razorfen_config.escort_guid and units.get(razorfen_config.escort_guid)}")
    lab.write_json(d.directory / "chat-live.json", actors)
    return actors


def route(d, record, tank):
    kills = {int(k) for k in record["checkpoints"]}
    if 7355 not in kills:
        boss=next((u for u in tank["nearby"] if u.get("entry")==7355 and u.get("alive")),None)
        if boss:
            return "Tuten'kash",{k:boss[k] for k in ("x","y","z")},None
        points=[{"x":2543.29,"y":911.245,"z":46.3279},{"x":2525.0,"y":832.0,"z":48.2},{"x":2487.94,"y":804.222,"z":43.1073}]
        index=record.get("gong_preclear_index",0)
        if index<len(points):
            point=points[index]
            close=math.dist([tank["position"][k] for k in ("x","y","z")],list(point.values()))<10
            guards=[u for u in tank["nearby"] if u.get("alive") and u.get("attackable") and u.get("reaction")=="hostile" and u.get("reachable") is True and u.get("in_sight") is True and math.dist([u[k] for k in ("x","y","z")],list(point.values()))<38]
            if close and not guards and not tank["threats"]:
                record["gong_preclear_index"]=index+1
                if index+1<len(points):
                    return "Clear every gong-wave approach",points[index+1],None
            else:
                if close and guards:
                    point={k:min(guards,key=lambda u:u.get("path_distance",u["distance"]))[k] for k in ("x","y","z")}
                return "Clear every gong-wave approach",point,None
        return "Gong and Tuten'kash", {"x":2552.44,"y":856.984,"z":51.495}, {"kind":"object","entry":148917,"key":"gong"}
    if 7357 not in kills:
        return "Mordresh Fire Eye", {"x":2466.62,"y":671.443,"z":63.4694}, None
    idol={"x":2577.196,"y":947.0781,"z":53.16757}
    npc_start={"x":2610.66,"y":730.583,"z":54.6521}
    state=tank.get("driver") or {}
    last=state.get("interaction") or {}
    if last.get("key")=="q3523_turnin" and (last.get("result") or {}).get("ok"):
        record["escort_prerequisite_turned_in"]=True
    log=tank["objects"].get("quests") or []
    quest=lambda qid: next((q for q in log if q.get("id")==qid),None)
    q=quest(3525)
    if q and (q.get("complete") or q.get("status") in ("complete","completed")):
        record["escort_quest_complete"]=True
    if not record.get("escort_quest_complete"):
        if not record.get("escort_route_precleared"):
            index=record.get("escort_preclear_index",0)
            if index<len(ESCORT_PATH):
                point=ESCORT_PATH[index]
                close=math.dist([tank["position"][k] for k in ("x","y","z")],list(point.values()))<8
                guards=[u for u in tank["nearby"] if u.get("alive") and u.get("attackable") and u.get("reaction")=="hostile" and u.get("reachable") is True and u.get("in_sight") is True and abs(u["z"]-point["z"])<8 and math.dist([u[k] for k in ("x","y","z")],list(point.values()))<26]
                if close and not guards and not tank["threats"]:
                    record["escort_preclear_index"]=index+1
                    if index+1<len(ESCORT_PATH):
                        return "Clear Belnistrasz's full native route",ESCORT_PATH[index+1],None
                    record["escort_route_precleared"]=True
                else:
                    if close and guards:
                        point={k:min(guards,key=lambda u:(caster_priority(u),u.get("path_distance",u["distance"])))[k] for k in ("x","y","z")}
                    return "Clear Belnistrasz's full native route",point,None
            else:
                record["escort_route_precleared"]=True
        if not record.get("escort_prerequisite_turned_in"):
            if not quest(3523):
                return "Belnistrasz: Scourge of the Downs",npc_start,{"kind":"quest_accept","entry":8516,"quest":3523,"key":"q3523_accept"}
            return "Return Belnistrasz's Oathstone",npc_start,{"kind":"quest_turnin","entry":8516,"quest":3523,"key":"q3523_turnin"}
        npc=tank["objects"].get("escort") or next((u for u in tank["nearby"] if u.get("entry")==8516 and u.get("alive")),None)
        if not q:
            return "Begin Extinguishing the Idol",npc_start,{"kind":"quest_accept","entry":8516,"quest":3525,"key":"q3525_accept"}
        record.setdefault("escort_started_game_ms",tank["now_ms"])
        if npc:
            record["escort_guid"]=npc["guid"]
            record["escort_last_position"]={k:npc[k] for k in ("x","y","z")}
            record["escort_travel"]=math.dist([npc[k] for k in ("x","y","z")],list(idol.values()))>10
        if tank["now_ms"]-record["escort_started_game_ms"]>900000:
            raise RuntimeError("Escort progress needs inspection; its native quest has not completed")
        return "Protect Belnistrasz and defeat Plaguemaw",({k:npc[k] for k in ("x","y","z")} if npc and npc.get("alive") else idol),None
    if 7356 not in kills:
        # The native ritual completes on a timer, independently of boss death.
        boss=next((u for u in tank["nearby"] if u.get("entry")==7356 and u.get("alive")),None)
        since=record.setdefault("plaguemaw_confirmation_game_ms",tank["now_ms"])
        if tank["now_ms"]-since>120000:
            raise RuntimeError("Plaguemaw still lacks a native kill confirmation after the ritual")
        return "Finish Plaguemaw and confirm his native kill",({k:boss[k] for k in ("x","y","z")} if boss else idol),None
    if 8567 not in kills:
        return "Glutton",{"x":2468.71,"y":1006.83,"z":23.7573},None
    rare={"x":2364.75,"y":904.524,"z":28.7671}
    if 7354 not in kills and not record.get("ragglesnout_absent"):
        seen=any(u.get("entry")==7354 and u.get("alive") for u in tank["nearby"])
        if seen: record["ragglesnout_seen"]=True
        if math.dist([tank["position"][k] for k in ("x","y","z")],list(rare.values()))<12 and not seen and not tank["threats"]:
            since=record.setdefault("rare_observation_game_ms",tank["now_ms"])
            if tank["now_ms"]-since>=3000: record["ragglesnout_absent"]=True
        if not record.get("ragglesnout_absent"):
            return "Ragglesnout spawn check",rare,None
    if 7358 not in kills:
        return "Amnennar the Coldbringer",{"x":2403.37,"y":960.93,"z":55.1437},None
    return "complete",tank["position"],None


def update(d, owner, values):
    body = ";".join("razorfen_config[" + literal(k) + "]=" + literal(v) for k, v in values.items())
    return d.each(lambda n: d.lua(n, 'if razorfen_owner~=' + literal(owner) + ' then error("ownership changed") end;' + body + ";return true"))


def resume_watchdog_tasks(d, record):
    snapshots = d.each(lambda n: d.rpc("script.eval", {"char":n,"code":"return {owner=razorfen_owner,alive=me.alive(),combat=me.in_combat(),tasks=task.list(),now_ms=now()}"}))
    restarted = []
    source = (HERE / "party.lua").read_text(encoding="utf-8")
    for name, response in snapshots.items():
        actor = response.get("result") or {}
        if actor.get("owner") != record["owner"]:
            raise RuntimeError("Ownership changed while recovering a watchdog")
        drivers = [t for t in actor["tasks"] if t["name"] == "razorfen_driver"]
        latest = max(drivers, key=lambda t:t["id"]) if drivers else None
        if not latest or latest["state"] != "failed":
            continue
        if "ran 3s without waiting" not in latest.get("error", ""):
            raise RuntimeError(f"{name} has a non-watchdog driver failure: {latest}")
        prior = [e for e in record.get("watchdog_restarts", []) if e["character"] == name and actor["now_ms"]-e["game_ms"] < 600000]
        if len(prior) >= 3:
            raise RuntimeError(f"Repeated watchdogs for {name} need a different repair")
        result = d.rpc("script.eval", {"char":name,"code":'if razorfen_owner~='+literal(record["owner"])+' then error("ownership changed") end;razorfen_config.resume=true;'+source+';return true'})
        if result.get("result") is not True:
            raise RuntimeError(f"{name} watchdog restart was not acknowledged: {result}")
        record.setdefault("watchdog_restarts", []).append({"character":name,"game_ms":actor["now_ms"],"original_task":latest,"source_sha256":hashlib.sha256(source.encode()).hexdigest()})
        restarted.append(name)
    lab.write_json(d.directory / "chat-run.json", record)
    return restarted


def loop(d, seconds):
    record = arm(d)
    wall_end = time.monotonic() + seconds + 40
    start = None
    next_kills = 0
    next_print = 0
    target = None
    recovering_since = None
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
            failed=[]
            for name,actor in actors.items():
                drivers=[t for t in actor.get("tasks",[]) if t["name"]=="razorfen_driver"]
                latest=max(drivers,key=lambda t:t["id"]) if drivers else None
                if latest and latest["state"]=="failed":
                    failed.append((name,latest))
            if failed:
                for name,latest in failed:
                    if "ran 3s without waiting" not in latest.get("error",""):
                        raise RuntimeError(f"{name} has a non-watchdog driver failure: {latest}")
                restarted=resume_watchdog_tasks(d,record)
                print(json.dumps({"observed_failed_tasks_recovered":restarted}),flush=True)
                continue
            tank = actors[d.names[0]]
            game = tank["now_ms"]
            if start is None:
                start = game
            elapsed = (game - start) / 1000
            if any(a["level"] != 38 or a.get("owner") != record["owner"] for a in actors.values()):
                raise RuntimeError("Level or controller ownership changed")
            if game >= next_kills:
                record["checkpoints"] = ledger.poll()
                next_kills = game + 1500
            goal, point, interaction = route(d, record, tank)
            control = lab.read_json(control_path) if control_path.exists() else {}
            if control.get("point"):
                point, goal = control["point"], control.get("label", "chat waypoint")
            if control.get("interaction"):
                interaction = control["interaction"]
            threats = {u["guid"]: u for a in actors.values() for u in a.get("threats", []) if u.get("alive")}
            if record.get("escort_guid"):
                threats.update({u["guid"]:u for u in tank["nearby"] if u.get("alive") and u.get("target")==record["escort_guid"] and u.get("reaction")=="hostile"})
            living = {u["guid"]: u for u in tank["nearby"] if u.get("alive") and u.get("attackable") and u.get("reaction") == "hostile"}
            observed = {u["guid"]: u for u in tank["nearby"]}
            seen_engaged.update(threats)
            if target:
                seen_engaged.add(target)
            dead = [n for n, a in actors.items() if not a["alive"]]
            if dead:
                recovering_since = recovering_since or game
                record.setdefault("recovery_episodes", []).append({"at_game_ms": game, "dead": dead}) if not record.get("recovery_episodes") or record["recovery_episodes"][-1]["dead"] != dead else None
            else:
                recovering_since = None
            healthy = all(a["alive"] and (a.get("driver") or {}).get("phase") not in ("preparing","resurrecting","awaiting_resurrection") and not (a.get("driver") or {}).get("rest_active") and a["health"]["current"] / max(1, a["health"]["max"]) >= .95 and
                (a["power"]["type"].lower() != "mana" or a["power"]["current"] / max(1, a["power"]["max"]) >= .95) for a in actors.values())
            together = all(math.dist([a["position"][k] for k in ("x", "y", "z")], [tank["position"][k] for k in ("x", "y", "z")]) < (24 if n == d.names[1] else 19)
                           and abs(a["position"]["z"] - tank["position"]["z"]) <= 4 for n, a in actors.items())
            target = choose_focus(target, observed, threats, seen_engaged, ledger.guids)
            if not target and not threats and healthy and together and elapsed > 18 and not control.get("hold"):
                candidates = [u for u in living.values() if u.get("distance", 100) <= control.get("pull_range", 24) and
                              u.get("in_sight") is True and u.get("reachable") is True and
                              u.get("path_distance", 999) < 42 and abs(u["z"] - tank["position"]["z"]) < 12]
                if candidates:
                    target = min(candidates, key=lambda u: (caster_priority(u),u.get("path_distance", u["distance"])))["guid"]
            quiet = base.quiet_party(actors) and not target
            if goal == "complete" and quiet:
                record["phase"] = "bosses_cleared"
                stop_reason = "all_five_main_boss_kills_confirmed"
                break
            if recovering_since and game - recovering_since > 180000 and quiet:
                stop_reason = "recovery_needs_attention"
                break
            if elapsed >= seconds or control.get("hold"):
                if quiet:
                    stop_reason = "chat_hold" if control.get("hold") else "bounded_supervision_window"
                    break
                target = choose_focus(target, observed, threats, seen_engaged, ledger.guids)
            dist = math.dist([point[k] for k in ("x", "y", "z")], [tank["position"][k] for k in ("x", "y", "z")])
            interaction_ready = interaction if interaction and quiet and healthy and together and dist < 9 else None
            if interaction_ready:
                # Retry only after observing the previous outcome; commands carry unique IDs.
                last = (tank.get("driver") or {}).get("interaction") or {}
                if last.get("key") == interaction_ready["key"] and game - last.get("at_ms", 0) < 15000:
                    interaction_ready = None
                else:
                    interaction_ready = dict(interaction_ready, id=uuid.uuid4().hex)
            advance = healthy and together and not target and not control.get("hold") and elapsed > 18 and dist > 4
            if interaction_ready:
                advance = False
            focus = observed.get(target, threats.get(target, {}))
            finishing = bool(focus.get("fleeing") or (focus.get("alive") and focus.get("health", 1) / max(1, focus.get("max_health", 1)) <= .25))
            update(d, record["owner"], {"target": target, "escort_guid":record.get("escort_guid"), "escort_travel":record.get("escort_travel",False), "finish_runner": finishing, "advance": advance, "point": point, "ending": False, "interaction": interaction_ready})
            record["current_goal"] = goal
            record["latest"] = compact(actors)
            record["last_observed_game_ms"] = game
            record["last_observed_at"] = datetime.now(timezone.utc).isoformat()
            record["observations"].append({"game_ms": game, "goal": goal, "target": target, "actors": compact(actors)})
            record["observations"] = record["observations"][-160:]
            lab.write_json(d.directory / "chat-run.json", record)
            if elapsed >= next_print:
                print(json.dumps({"elapsed": round(elapsed, 1), "goal": goal, "target": target, "healthy": healthy, "together": together, "distance": round(dist, 1),
                                  "checkpoints": list(record["checkpoints"]), "party": {n: {"hp": a["health"]["current"], "max": a["health"]["max"], "phase": (a.get("driver") or {}).get("phase")} for n, a in actors.items()}}), flush=True)
                next_print = elapsed + 15
            time.sleep(1.5)
        else:
            raise TimeoutError("Supervisor real-time watchdog expired")
    except Exception as error:
        stop_reason = "supervisor_error"
        record.setdefault("supervisor_errors", []).append({"type": type(error).__name__, "message": str(error), "observed_at": datetime.now(timezone.utc).isoformat()})
        raise
    finally:
        # Drivers continue defending/healing until explicitly stopped. A window boundary never abandons a pull.
        update(d, record["owner"], {"target": None, "advance": False, "interaction": None})
        record["last_window_reason"] = stop_reason
        lab.write_json(d.directory / "chat-run.json", record)
        print(json.dumps({"window_end": stop_reason, "report": str(d.directory / "chat-run.json")}), flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=("setup", "status", "observe", "arm", "loop", "eval", "logout", "resume"))
    p.add_argument("--seconds", type=float, default=600)
    p.add_argument("--char")
    p.add_argument("--payload", type=Path)
    args = p.parse_args()
    lab.select_instance(INSTANCE)
    plan=lab.LAB/"scenarios/razorfen38/plan.json"
    if not plan.exists():
        plan.parent.mkdir(parents=True,exist_ok=True)
        lab.write_json(plan,lab.read_json(HERE/"plan-template.json"))
    d = Dungeon(sdk_binary=base.verified_sdk(ROOT / "var/local/compatibility/unit-observation/candidate/azsdk.exe", "13782b3fbf7c5783bcae9610d3e3869d523b35861b241d4596e2c06d0db870bc"))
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
        d.each(lambda n: d.lua(n, 'task.stop("razorfen_driver");task.stop("chat_interrupts");combat.stop();spells.stop_casting();spells.stop_auto_repeat();return true'))
        d.disconnect_party(record["owner"])
        record["logout_confirmed"] = d.offline()
        record["saved_characters"] = lab.sql("SELECT name,level,health,map,position_x,position_y,position_z,online FROM acore_characters.characters WHERE name IN ('Bromley','Catrin','Dunstan','Eadric','Fenella') ORDER BY guid;").splitlines()
        record["saved_achievements"] = lab.sql("SELECT c.name,a.achievement FROM acore_characters.character_achievement a JOIN acore_characters.characters c ON c.guid=a.guid WHERE a.achievement=636 AND c.name IN (\'Bromley\',\'Catrin\',\'Dunstan\',\'Eadric\',\'Fenella\');").splitlines()
        record["checkpoints"] = base.confirmed_kills(d.directory / "events", record["started_wall_ms"])
        required = MAIN_BOSSES
        record["phase"] = "complete" if len(record["saved_achievements"]) == 5 and required.issubset({int(k) for k in record["checkpoints"]}) else "saved"
        lab.write_json(d.directory / "chat-run.json", record)
        print(json.dumps({"logout_confirmed": record["logout_confirmed"], "phase": record["phase"], "achievements": record["saved_achievements"]}, indent=2))


if __name__ == "__main__":
    main()

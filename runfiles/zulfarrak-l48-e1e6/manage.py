"""Chat-owned, double-speed level-48 Zulfarrak run. Never targets another realm."""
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
from focus import choose_focus, NativeKills, caster_priority

INSTANCE = "zulfarrak-l48-e1e6"
CHAT = "01a24900-e1e6-7a10-8fd9-20614801fdc8"
MAIN_BOSSES = {7273,8127,7272,7271,7274,7275,7796,7267,7797}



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


class Dungeon(base.Zulfarrak):
    def tool(self, *args):
        result = super().tool(*args)
        if args and args[0] == "apply":
            names = ",".join("'" + n + "'" for n in self.names)
            if not self.offline():
                raise RuntimeError("XP lock requires offline owned characters")
            # Native PLAYER_FLAGS_NO_XP_GAIN; retain every other flag.
            lab.sql(f"UPDATE acore_characters.characters SET playerFlags=playerFlags|33554432 WHERE name IN ({names}) AND online=0 AND level=48;")
            rows = lab.sql(f"SELECT name,level,(playerFlags&33554432)<>0 FROM acore_characters.characters WHERE name IN ({names});")
            if len(rows.splitlines()) != 5 or any(row.split("\t")[1:] != ["48", "1"] for row in rows.splitlines()):
                raise RuntimeError("Level-48 native XP lock was not confirmed")
            lab.write_json(self.directory / "level-lock.json", {"source": "native PLAYER_FLAGS_NO_XP_GAIN", "rows": rows.splitlines()})
        return result

    def status(self):
        with redirect_stdout(io.StringIO()):
            result = super().status()
        result["live_verified"] = result["live_verified"] and all(a["level"] == 48 for a in result.get("characters", {}).values())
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
    if lab.clock_state()["speed"] != 2:
        raise RuntimeError("This chat's user requires speed 2")
    before = d.status()
    if not before["live_verified"]:
        raise RuntimeError("The five living level-48 players must share the dungeon and have their trained spells")
    old = owner_state(d)
    if old and all(a.get("owner") == old["owner"] for a in before["characters"].values()):
        return old
    for n, a in before["characters"].items():
        if a.get("owner") or any(t["state"] not in ("done", "stopped", "failed") for t in a["tasks"]):
            raise RuntimeError(f"{n} is already controlled")
        if a["gear"]["broken"] or not a["gear"].get("weapon"):
            raise RuntimeError(f"{n} needs equipment repair")
    owner = uuid.uuid4().hex
    record = {"owner": owner, "chat": CHAT, "instance": INSTANCE, "speed": 2,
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
        d.lua(n, 'if zulfarrak_owner then error("already owned") end; zulfarrak_config=' + literal(c) + ";" + text + ";return true")
    support=(HERE/"interrupts.lua").read_text(encoding="utf-8")
    for actor in d.agents:
        if actor["Class"] in ("warrior","rogue","mage"):
            d.lua(actor["Char"],support+";return true")
    print(json.dumps({"armed": owner, "characters": d.names, "viewer": before["viewer"]}), flush=True)
    return record


def observe(d):
    actors = d.each(lambda n: d.sample(n, detailed=False))
    lead = d.names[0]
    actors[lead]["objects"] = d.lua(lead, "return {objects=objects.nearby(90),tasks=task.list(),items=items.list(),quests=quests.log(),escort=zulfarrak_config.escort_guid and units.get(zulfarrak_config.escort_guid)}")
    lab.write_json(d.directory / "chat-live.json", actors)
    return actors


def route(d, record, tank):
    layout=lab.read_json(HERE / "layout.json")
    kills={int(k) for k in record["checkpoints"]}
    game=tank["now_ms"]
    if game-record.get("native_state_checked_ms",0)>5000:
        saved=lab.sql("SELECT id,data FROM acore_characters.instance WHERE map=209 ORDER BY id DESC LIMIT 1;",timeout=6)
        if saved:
            ident,data=saved.split("\t",1)
            parts=[int(v) for v in data.split() if v.isdigit()]
            if len(parts)>=2:
                state={"instance_id":int(ident),"raw":data,"pyramid":parts[0],"gahzrilla":parts[1],"gate":parts[2] if len(parts)>2 else None,"observed_game_ms":game}
                record["native_instance_state"]=state
                record["cages_open"]=state["pyramid"]>=1
                record["pyramid_complete"]=state["pyramid"]>=8 and {7275,7796}.issubset(kills)
                record["gate_open"]=state["gate"]==3 or (state["gate"] is None and state["pyramid"]>=11)
        record["native_state_checked_ms"]=game
    for phase in layout["phases"]:
        if phase.get("kill") in kills:
            continue
        if phase.get("flag") and record.get(phase["flag"]):
            continue
        point=phase["point"]
        if phase.get("flag")=="pyramid_complete" and record.get("native_instance_state",{}).get("pyramid",0)>=7:
            point={"x":1887.92,"y":1228.179,"z":9.98}
        if phase.get("flag")=="gate_open":
            npc=next((u for u in tank["nearby"] if u.get("entry")==7607 and u.get("alive")),None)
            if npc:
                point={k:npc[k] for k in ("x","y","z")}
        return phase["name"],point,phase.get("interaction")
    if not MAIN_BOSSES.issubset(kills):
        raise RuntimeError("Route exhausted without every main boss native kill")
    return "complete",tank["position"],None


def update(d, owner, values):
    body = ";".join("zulfarrak_config[" + literal(k) + "]=" + literal(v) for k, v in values.items())
    return d.each(lambda n: d.lua(n, 'if zulfarrak_owner~=' + literal(owner) + ' then error("ownership changed") end;' + body + ";return true"))


def resume_watchdog_tasks(d, record):
    snapshots = d.each(lambda n: d.rpc("script.eval", {"char":n,"code":"return {owner=zulfarrak_owner,alive=me.alive(),combat=me.in_combat(),tasks=task.list(),now_ms=now()}"}))
    restarted = []
    source = (HERE / "party.lua").read_text(encoding="utf-8")
    for name, response in snapshots.items():
        actor = response.get("result") or {}
        if actor.get("owner") != record["owner"]:
            raise RuntimeError("Ownership changed while recovering a watchdog")
        drivers = [t for t in actor["tasks"] if t["name"] == "zulfarrak_driver"]
        latest = max(drivers, key=lambda t:t["id"]) if drivers else None
        if not latest or latest["state"] != "failed":
            continue
        if "ran 3s without waiting" not in latest.get("error", ""):
            raise RuntimeError(f"{name} has a non-watchdog driver failure: {latest}")
        prior = [e for e in record.get("watchdog_restarts", []) if e["character"] == name and actor["now_ms"]-e["game_ms"] < 600000]
        if len(prior) >= 3:
            raise RuntimeError(f"Repeated watchdogs for {name} need a different repair")
        result = d.rpc("script.eval", {"char":name,"code":'if zulfarrak_owner~='+literal(record["owner"])+' then error("ownership changed") end;zulfarrak_config.resume=true;'+source+';return true'})
        if result.get("result") is not True:
            raise RuntimeError(f"{name} watchdog restart was not acknowledged: {result}")
        record.setdefault("watchdog_restarts", []).append({"character":name,"game_ms":actor["now_ms"],"original_task":latest,"source_sha256":hashlib.sha256(source.encode()).hexdigest()})
        restarted.append(name)
    lab.write_json(d.directory / "chat-run.json", record)
    return restarted


def loop(d, seconds):
    record = arm(d)
    wall_end = time.monotonic() + seconds / 2 + 90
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
            tank = actors[d.names[0]]
            game = tank["now_ms"]
            if start is None:
                start = game
            elapsed = (game - start) / 1000
            if any(a["level"] != 48 or a.get("owner") != record["owner"] for a in actors.values()):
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
            crew={u["guid"] for u in tank["nearby"] if u.get("alive") and u.get("entry") in (7604,7605,7606,7607,7608)}
            threats.update({u["guid"]:u for u in tank["nearby"] if u.get("alive") and u.get("reaction")=="hostile" and u.get("target") in crew})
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
                stop_reason = "all_main_boss_kills_confirmed"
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
                                  "checkpoints": list(record["checkpoints"]), "native":record.get("native_instance_state"), "party": {n: {"hp": a["health"]["current"], "max": a["health"]["max"], "phase": (a.get("driver") or {}).get("phase")} for n, a in actors.items()}}), flush=True)
                next_print = elapsed + 15
            time.sleep(.65)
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
    plan=lab.LAB/"scenarios/zulfarrak/plan.json"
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
        d.each(lambda n: d.lua(n, 'task.stop("zulfarrak_driver");task.stop("chat_interrupts");combat.stop();spells.stop_casting();spells.stop_auto_repeat();return true'))
        d.disconnect_party(record["owner"])
        record["logout_confirmed"] = d.offline()
        record["saved_characters"] = lab.sql("SELECT name,level,health,map,position_x,position_y,position_z,online FROM acore_characters.characters ORDER BY guid;").splitlines()
        record["saved_achievements"] = lab.sql("SELECT c.name,a.achievement FROM acore_characters.character_achievement a JOIN acore_characters.characters c ON c.guid=a.guid WHERE a.achievement=639;").splitlines()
        record["checkpoints"] = base.confirmed_kills(d.directory / "events", record["started_wall_ms"])
        required = MAIN_BOSSES
        record["phase"] = "complete" if len(record["saved_achievements"]) == 5 and required.issubset({int(k) for k in record["checkpoints"]}) else "saved"
        lab.write_json(d.directory / "chat-run.json", record)
        print(json.dumps({"logout_confirmed": record["logout_confirmed"], "phase": record["phase"], "achievements": record["saved_achievements"]}, indent=2))


if __name__ == "__main__":
    main()

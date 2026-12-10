"""Chat-owned, normal-speed level-20 Deadmines run. Never targets another realm."""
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
from focus import choose_focus, NativeKills

INSTANCE = "deadmines-l20-2361"
CHAT = "01a24864-2361-73f0-b7f4-eda93d83c159"
base.BOSSES[642] = "Sneed's Shredder"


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


class Dungeon(base.Deadmines):
    def tool(self, *args):
        result = super().tool(*args)
        if args and args[0] == "apply":
            names = ",".join("'" + n + "'" for n in self.names)
            if not self.offline():
                raise RuntimeError("XP lock requires offline owned characters")
            # Native PLAYER_FLAGS_NO_XP_GAIN; retain every other flag.
            lab.sql(f"UPDATE acore_characters.characters SET playerFlags=playerFlags|33554432 WHERE name IN ({names}) AND online=0 AND level=20;")
            rows = lab.sql(f"SELECT name,level,(playerFlags&33554432)<>0 FROM acore_characters.characters WHERE name IN ({names});")
            if len(rows.splitlines()) != 5 or any(row.split("\t")[1:] != ["20", "1"] for row in rows.splitlines()):
                raise RuntimeError("Level-20 native XP lock was not confirmed")
            lab.write_json(self.directory / "level-lock.json", {"source": "native PLAYER_FLAGS_NO_XP_GAIN", "rows": rows.splitlines()})
        return result

    def status(self):
        with redirect_stdout(io.StringIO()):
            result = super().status()
        result["live_verified"] = result["live_verified"] and all(a["level"] == 20 for a in result.get("characters", {}).values())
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
    if lab.clock_state()["speed"] != 1:
        raise RuntimeError("This chat's user requires speed 1")
    before = d.status()
    if not before["live_verified"]:
        raise RuntimeError("The five living level-20 players must share the dungeon and have their trained spells")
    old = owner_state(d)
    if old and all(a.get("owner") == old["owner"] for a in before["characters"].values()):
        return old
    for n, a in before["characters"].items():
        if a.get("owner") or any(t["state"] not in ("done", "stopped", "failed") for t in a["tasks"]):
            raise RuntimeError(f"{n} is already controlled")
        if a["gear"]["broken"] or not a["gear"].get("weapon"):
            raise RuntimeError(f"{n} needs equipment repair")
    owner = uuid.uuid4().hex
    record = {"owner": owner, "chat": CHAT, "instance": INSTANCE, "speed": 1,
              "started_at": datetime.now(timezone.utc).isoformat(), "started_wall_ms": time.time() * 1000,
              "started_game_ms": before["characters"][d.names[0]]["now_ms"], "before": before,
              "controller_kind": "SDK Lua supervised by this chat", "native_ai": False,
              "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (HERE / "manage.py", HERE / "party.lua", HERE / "exercise_base.py")},
              "client_process": lab.records()[d.service], "checkpoints": {}, "phase": "running", "observations": []}
    record["client_sha256"] = hashlib.sha256(Path(record["client_process"]["exe"]).read_bytes()).hexdigest()
    lab.write_json(d.directory / "chat-run.json", record)
    text = (HERE / "party.lua").read_text(encoding="utf-8")
    for n in d.names:
        c = {"owner": owner, "leader": before["characters"][d.names[0]]["guid"],
             "healer": before["characters"][d.names[1]]["guid"], "role": d.plan["roles"][n],
             "end_at_ms": record["started_game_ms"] + 14400000, "closing_seconds": 600,
             "target": None, "advance": False, "hold": True}
        d.lua(n, 'if deadmines_owner then error("already owned") end; deadmines_config=' + literal(c) + ";" + text + ";return true")
    print(json.dumps({"armed": owner, "characters": d.names, "viewer": before["viewer"]}), flush=True)
    return record


def observe(d):
    actors = d.each(lambda n: d.sample(n, detailed=False))
    lead = d.names[0]
    actors[lead]["objects"] = d.lua(lead, "return {objects=objects.nearby(90),powder=items.count(5397),tasks=task.list(),items=items.list()}")
    lab.write_json(d.directory / "chat-live.json", actors)
    return actors


def route(d, record, tank):
    kills = {int(k) for k in record["checkpoints"]}
    for entry, label, p in [
        (644, "Rhahk'Zor", (-192.915, -448.211, 54.4339)),
        (643, "Sneed", (-289.453, -513.009, 49.6785)),
        (1763, "Gilnid", (-177.362, -574.458, 19.3113)),
    ]:
        if entry not in kills:
            return label, dict(zip(("x", "y", "z"), p)), None
    ob = tank["objects"]
    doors = {x["entry"]: x for x in ob["objects"]}
    breached = record.get("cannon_breached")
    iron = doors.get(16397)
    if iron and iron["state"] != "closed":
        record["cannon_breached"] = breached = True
    if not breached:
        if not ob["powder"]:
            obj = doors.get(17155)
            return "Defias Gunpowder", {"x": -106.409, "y": -617.284, "z": 13.8495}, {"kind": "object", "entry": 17155, "key": "powder"} if obj else None
        return "Defias Cannon", {"x": -107.562, "y": -659.674, "z": 7.21211}, {"kind": "item", "item": 5397, "entry": 16398, "key": "cannon"}
    # Exact native spawns are recorded before selecting the ship route.
    spawns = record.get("boss_spawns")
    if spawns is None:
        rows = lab.sql("SELECT id,position_x,position_y,position_z FROM acore_world.creature WHERE map=36 AND id IN (646,645,647,639);")
        spawns = record["boss_spawns"] = {str(f[0]): dict(zip(("x", "y", "z"), map(float, f[1:]))) for f in (r.split("\t") for r in rows.splitlines())}
    for entry in (646, 645, 647, 639):
        if entry not in kills:
            return base.BOSSES[entry], spawns[str(entry)], None
    return "complete", tank["position"], None


def update(d, owner, values):
    body = ";".join("deadmines_config[" + literal(k) + "]=" + literal(v) for k, v in values.items())
    return d.each(lambda n: d.lua(n, 'if deadmines_owner~=' + literal(owner) + ' then error("ownership changed") end;' + body + ";return true"))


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
            actors = observe(d)
            tank = actors[d.names[0]]
            game = tank["now_ms"]
            if start is None:
                start = game
            elapsed = (game - start) / 1000
            if any(a["level"] != 20 or a.get("owner") != record["owner"] for a in actors.values()):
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
            healthy = all(a["alive"] and a["health"]["current"] / max(1, a["health"]["max"]) >= .90 and
                (a["power"]["type"].lower() != "mana" or a["power"]["current"] / max(1, a["power"]["max"]) >= .80) for a in actors.values())
            together = all(math.dist([a["position"][k] for k in ("x", "y", "z")], [tank["position"][k] for k in ("x", "y", "z")]) < (24 if n == d.names[1] else 19)
                           and abs(a["position"]["z"] - tank["position"]["z"]) <= 4 for n, a in actors.items())
            target = choose_focus(target, observed, threats, seen_engaged, ledger.guids)
            if not target and not threats and healthy and together and elapsed > 18 and not control.get("hold"):
                candidates = [u for u in living.values() if u.get("distance", 100) <= control.get("pull_range", 24) and
                              u.get("in_sight") is True and u.get("reachable") is True and
                              u.get("path_distance", 999) < 42 and abs(u["z"] - tank["position"]["z"]) < 12]
                if candidates:
                    target = min(candidates, key=lambda u: u.get("path_distance", u["distance"]))["guid"]
            quiet = base.quiet_party(actors) and not target
            if goal == "complete" and quiet:
                record["phase"] = "bosses_cleared"
                stop_reason = "all_seven_boss_kills_confirmed"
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
            update(d, record["owner"], {"target": target, "finish_runner": finishing, "advance": advance, "point": point, "ending": False, "interaction": interaction_ready})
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
            time.sleep(.8)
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
    p.add_argument("action", choices=("setup", "status", "observe", "arm", "loop", "eval", "logout"))
    p.add_argument("--seconds", type=float, default=600)
    p.add_argument("--char")
    p.add_argument("--payload", type=Path)
    args = p.parse_args()
    lab.select_instance(INSTANCE)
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
        d.each(lambda n: d.lua(n, 'task.stop("deadmines_driver");task.stop("chat_interrupts");combat.stop();spells.stop_casting();spells.stop_auto_repeat();return true'))
        d.disconnect_party(record["owner"])
        record["logout_confirmed"] = d.offline()
        record["saved_characters"] = lab.sql("SELECT name,level,health,map,position_x,position_y,position_z,online FROM acore_characters.characters ORDER BY guid;").splitlines()
        record["saved_achievements"] = lab.sql("SELECT c.name,a.achievement FROM acore_characters.character_achievement a JOIN acore_characters.characters c ON c.guid=a.guid WHERE a.achievement=628;").splitlines()
        record["checkpoints"] = base.confirmed_kills(d.directory / "events", record["started_wall_ms"])
        required = {644, 643, 1763, 646, 645, 647, 639}
        record["phase"] = "complete" if len(record["saved_achievements"]) == 5 and required.issubset({int(k) for k in record["checkpoints"]}) else "saved"
        lab.write_json(d.directory / "chat-run.json", record)
        print(json.dumps({"logout_confirmed": record["logout_confirmed"], "phase": record["phase"], "achievements": record["saved_achievements"]}, indent=2))


if __name__ == "__main__":
    main()

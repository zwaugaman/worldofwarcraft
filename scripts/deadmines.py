"""Prepare and exercise an isolated, geared five-player native Deadmines party.

Start the realm first: python scripts/windows_lab.py start --instance deadmines --mode server --speed 2
Then: python scripts/deadmines.py setup|status|run|stop --instance deadmines
The driver is bounded SDK Lua controlled by this chat; it is not Playerbots AI.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import time
import uuid

import scenario
from scenario import Scenario
import windows_lab as lab
from deadmines_events import NativeKillIndex

scenario.TASKS["deadmines"] = "suite/tasks/deadmines-local.yaml"
BOSSES = {644: "Rhahk'Zor", 643: "Sneed", 1763: "Gilnid", 646: "Mr. Smite",
          645: "Cookie", 647: "Captain Greenskin", 639: "Edwin VanCleef"}
ENTRANCE = {"x": -16.4, "y": -383.07, "z": 61.78}
STAGES = {"first": (644, {"x": -192.915, "y": -448.211, "z": 54.4339}),
          "sneed": (643, {"x": -289.453, "y": -513.009, "z": 49.6785}),
          "gilnid": (1763, {"x": -177.362, "y": -574.458, "z": 19.3113})}
CLOSING_SECONDS = 300
REQUIRED = {"warrior": ["Defensive Stance", "Taunt", "Sunder Armor"],
            "priest": ["Heal", "Lesser Heal", "Resurrection"],
            "rogue": ["Sinister Strike", "Eviscerate"],
            "mage": ["Frostbolt", "Conjure Water"],
            "paladin": ["Holy Light", "Seal of Righteousness"]}


@lru_cache(maxsize=16)
def _kill_index(directory):
    return NativeKillIndex(Path(directory), BOSSES)


def event_reader_stats(directory):
    return dict(_kill_index(str(Path(directory).resolve())).last_stats)


def confirmed_kills(directory, since_ms=None):
    """Only native kill events establish checkpoints; disappearance is insufficient."""
    found = {}
    directory = Path(directory)
    for name, event in _kill_index(str(directory.resolve())).read():
        if since_ms is not None and (type(event.get("t")) not in (int, float) or event["t"] < since_ms):
            continue
        entry = event["data"]["victim"]["entry"]
        found.setdefault(entry, {"name": BOSSES[entry], "file": str(directory / name), "event": event})
    return found


def party_ready(actors):
    if len(actors) != 5:
        return False
    guids = {actor["guid"] for actor in actors.values()}
    return all(actor["level"] >= 20 and actor["alive"] and actor["position"]["map"] == 36
        and actor.get("group") and not actor["group"].get("raid") and len(actor["group"]["members"]) == 4
        and len(set(actor["visible_players"]) & (guids - {actor["guid"]})) == 4
        and all(actor["required_spells"].values()) for actor in actors.values())


def parked(actors):
    return len(actors) == 5 and all(actor["alive"] and actor["position"]["map"] == 36
        and not actor["in_combat"] and not actor.get("threats") and math.dist(
            [actor["position"][k] for k in ("x", "y", "z")], list(ENTRANCE.values())) < 18
        for actor in actors.values())


def quiet_party(actors):
    return len(actors) == 5 and all(actor["alive"] and not actor["in_combat"]
                                    and not actor.get("threats") for actor in actors.values())


def party_together(actors, leader, healer):
    tank = actors[leader]["position"]
    return len(actors) == 5 and all(a["alive"] and a["position"]["map"] == tank["map"]
        and abs(a["position"]["z"] - tank["z"]) <= 4
        and math.dist([a["position"][k] for k in ("x", "y", "z")],
                      [tank[k] for k in ("x", "y", "z")]) < (23 if n == healer else 18)
        for n, a in actors.items())


def new_pull(unit, position):
    return (unit.get("alive") and unit.get("attackable") and unit.get("reaction") == "hostile"
            and unit.get("reachable") is True and unit.get("in_sight") is True
            and unit.get("z") is not None and abs(unit["z"] - position["z"]) <= 4
            and unit.get("distance", 100) < 35)


class MovementProgress:
    """An advancing controller must change observed position within game time."""
    def __init__(self):
        self.position = None
        self.at_ms = None
        self.samples = 0

    def stalled(self, actor):
        position = [actor["position"][key] for key in ("x", "y", "z")]
        now_ms = actor["now_ms"]
        advancing = (actor.get("driver") or {}).get("phase") == "advancing" and not actor["in_combat"]
        if ((actor.get("movement") or {}).get("owner") or {}).get("phase") in ("planning", "queued"):
            advancing = False
        if self.position is None or not advancing or math.dist(position, self.position) >= 1:
            self.position, self.at_ms = position, now_ms
            self.samples = 1 if advancing else 0
            return False
        self.samples += 1
        return self.samples >= 3 and now_ms - self.at_ms >= 40000


def verified_sdk(path, expected_sha256):
    path = Path(path).resolve(strict=True)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if not expected_sha256 or digest.lower() != expected_sha256.lower():
        raise ValueError("SDK candidate SHA256 does not match the expected verified build")
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("SDK candidate is not a native Windows executable")
    return path


class Deadmines(Scenario):
    def __init__(self, sdk_binary=None):
        self.sdk_binary = sdk_binary
        super().__init__("deadmines")
        # Preparation supplies are explicit, level-appropriate and applied only
        # to this scenario's fresh offline characters, never during combat.
        if self.state["phase"] == "planned":
            self.plan["scenario"]["Start"] = {"Name": "northshire", "X": -8949.95, "Y": -132.49,
                                              "Z": 83.53, "Map": 0, "Zone": 12}
            for actor in self.agents:
                actor["Kit"]["Items"] = [{"Entry": 4541, "Count": 40}, {"Entry": 1205, "Count": 60},
                                         {"Entry": 858, "Count": 5}, {"Entry": 2455, "Count": 5}]
            lab.write_json(self.path, self.plan)

    def each(self, fn):
        with ThreadPoolExecutor(max_workers=5) as pool:
            return dict(zip(self.names, pool.map(fn, self.names)))

    def client_executable(self):
        return self.sdk_binary or super().client_executable()

    def setup(self):
        self.check_gear()
        # start() completes party preparation before the base's final readiness
        # check. Connected clients alone do not establish a usable dungeon party.
        super().setup()
        return self.status()

    def start(self):
        super().start()
        # Invites across separately created dungeon copies are refused by the
        # native server. Form the party in the shared world, then enter together.
        if not self.state.get("staged"):
            for name in self.names:
                current = self.sample(name)
                if current["in_combat"] or current.get("owner") or any(
                    t["state"] not in ("done", "stopped", "failed") for t in current["tasks"]):
                    raise RuntimeError(f"{name} is busy; refusing preparation teleport")
                lab.soap(f"teleport name {name} Stormwind")
                self.wait(lambda: self.lua(name, "return me.position().map==0 and me.movement().state=='free'"),
                          15, f"{name} to leave any prior instance")
        leader = self.names[0]
        for i, name in enumerate(self.names[1:], 1):
            group = self.lua(leader, "return group.info()")
            if group and any(member["name"] == name for member in group["members"]):
                continue
            self.lua(leader, f"group.invite({json.dumps(name)}); return true")
            self.wait(lambda: self.lua(name, "return group.invited_by()"), 10, f"invite for {name}")
            self.lua(name, "group.accept(); return true")
            self.wait(lambda: len((self.lua(leader, "return group.info()") or {}).get("members", [])) == i,
                      10, f"party membership for {name}")
        # Do not restage a party after gameplay or any checkpoint has occurred.
        if not self.state.get("staged"):
            for name in self.names:
                if self.lua(name, "return me.in_combat()"):
                    raise RuntimeError(f"{name} entered combat before staging")
                lab.soap(f"teleport name {name} Deadmines")
                self.wait(lambda: self.lua(name, "return me.position().map==36 and me.movement().state=='free'"),
                          15, f"{name} to enter Deadmines")
        # World-port acknowledgement precedes the nearby object updates. Wait
        # for the actual party observations rather than treating it as failure.
        self.wait(lambda: party_ready(self.each(self.sample)), 20, "all five players to observe their party inside Deadmines")
        self.state["staged"] = True
        self.save()
        result = self.status()
        if not result["live_verified"]:
            raise RuntimeError("The party is not together, alive, trained and inside Deadmines")
        return result

    def sample(self, name, detailed=True):
        required = json.dumps(REQUIRED[next(a["Class"] for a in self.agents if a["Char"] == name)])
        # json is a Lua module, so build an ordinary literal instead of decoding.
        required = "{" + ",".join(json.dumps(s) for s in json.loads(required)) + "}"
        if not detailed:
            value, retry = self.observe_readonly(name,
                'local state={} for k,v in pairs(deadmines_state or {}) do if k~="attempts" then state[k]=v end end; '
                'return {guid=me.guid(),level=me.level(),alive=me.alive() and not me.ghost(),ghost=me.ghost(),health=me.health(),power=me.power(),'
                'position=me.position(),in_combat=me.in_combat(),now_ms=now(),simulation_speed=simulation_speed(),'
                'movement=me.movement(),driver=state,owner=deadmines_owner,threats=units.threats(),nearby={}}')
            if retry:
                value["observation_retry"] = retry
            return value
        value, retry = self.observe_readonly(name,
            'local known={} for _,s in ipairs(' + required + ') do local v=spells.find(s); '
            'known[s]=v and {id=v.id,rank=v.rank} or false end; '
            'local g=group.info(); local visible={} for _,u in ipairs((g or {}).members or {}) do '
            'if u.in_range and u.position and u.position.z~=nil then visible[#visible+1]=u.guid end end; '
            'return {guid=me.guid(),level=me.level(),alive=me.alive() and not me.ghost(),ghost=me.ghost(),health=me.health(),power=me.power(),'
            'position=me.position(),in_combat=me.in_combat(),group=g,gear=me.gear(),'
            'required_spells=known,tasks=task.list(),now_ms=now(),simulation_speed=simulation_speed(),'
            'visible_players=visible,driver=deadmines_state,owner=deadmines_owner,threats=units.threats(),nearby={}}')
        if retry:
            value["observation_retry"] = retry
        return value

    def status(self):
        result = {"instance": lab.INSTANCE, "mode": self.mode, "phase": self.state["phase"],
                  "viewer": f'http://127.0.0.1:{self.state["viewer_port"]}/command',
                  "rpc_port": self.state["rpc_port"], "controller": {"kind": "sdk_lua", "active": False,
                      "description": "bounded Lua exercise supervised by this chat; no per-character LLM agents"},
                  "observed_at": datetime.now(timezone.utc).isoformat(), "live_verified": False}
        if lab.owned(self.service):
            result["characters"] = self.each(self.sample)
            result["live_verified"] = party_ready(result["characters"])
            result["controller"]["active"] = any(c.get("owner") and any(t["name"] == "deadmines_driver"
                and t["state"] not in ("done", "failed", "stopped") for t in c["tasks"])
                for c in result["characters"].values())
            result["controller"]["source"] = "live ownership claim and task.list"
        result["checkpoints"] = confirmed_kills(self.directory / "events")
        result["event_reader"] = event_reader_stats(self.directory / "events")
        result["kill_confirmed"] = 639 in result["checkpoints"]
        lab.write_json(self.directory / "status.json", result)
        brief = {k: v for k, v in result.items() if k != "characters"}
        brief["characters"] = {n: {k: v for k, v in c.items() if k not in ("nearby", "threats", "group", "tasks", "gear", "driver")}
                               for n, c in result.get("characters", {}).items()}
        print(json.dumps(brief, indent=2), flush=True)
        return result

    def check_gear(self):
        checks = []
        for actor in self.agents:
            ids = sorted(set(actor["Kit"]["Gear"].values()))
            count = lab.sql("SELECT COUNT(*) FROM acore_world.item_template WHERE entry IN (" +
                ",".join(str(int(entry)) for entry in ids) + ") AND RequiredLevel<=20 AND Quality<=2 AND ItemLevel<=30 " +
                f"AND (AllowableClass<=0 OR AllowableClass & {1 << (scenario.CLASSES[actor['Class']] - 1)}) " +
                f"AND (AllowableRace<=0 OR AllowableRace & {1 << (scenario.RACES[actor['Race']] - 1)});")
            checks.append({"character": actor["Char"], "legal_items": int(count), "expected_items": len(ids)})
        report = {"checks": checks, "passed": all(c["legal_items"] == c["expected_items"] for c in checks)}
        lab.write_json(self.directory / "preflight.json", report)
        if not report["passed"]:
            raise RuntimeError("Level-20 equipment eligibility checks failed: " + json.dumps(checks))
        return report

    def run(self, seconds, stage="first"):
        if not math.isfinite(seconds) or not 10 <= seconds <= 1800:
            raise ValueError("seconds must be between 10 and 1800 game seconds")
        if stage not in STAGES:
            raise ValueError("Unknown dungeon stage")
        before = self.status()
        if not before["live_verified"]:
            raise RuntimeError("Live level, group, position and spellbook checks must pass before combat")
        self.check_gear()
        for name, actor in before["characters"].items():
            active = [t for t in actor["tasks"] if t["state"] not in ("done", "stopped", "failed")]
            if actor.get("owner") or active:
                raise RuntimeError(f"{name} already has a controller or active tasks")
            if actor["gear"]["broken"] or not actor["gear"].get("weapon"):
                raise RuntimeError(f"{name} has broken gear or no main-hand weapon")
        owner = uuid.uuid4().hex
        output = self.directory / "attempts" / (datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + owner[:6])
        output.mkdir(parents=True)
        report = {"owner": owner, "before": before, "seconds": seconds, "stage": stage,
                  "controller": {"kind": "sdk_lua", "llm": "this chat", "native_ai": False},
                  "observations": [], "cleanup_errors": []}
        report["client_process"] = lab.records().get(self.service)
        report["client_sha256"] = hashlib.sha256(Path(report["client_process"]["exe"]).read_bytes()).hexdigest()
        inputs = {filename: (lab.ROOT / filename).read_bytes() for filename in
                  ("scripts/deadmines.py", "scripts/deadmines_events.py", "scripts/deadmines_driver.lua", "azsdk/session/spellcheck.go")}
        report["source_sha256"] = {filename: hashlib.sha256(data).hexdigest() for filename, data in inputs.items()}
        report["source_roles"] = {"scripts/deadmines_driver.lua": "exact bytes sent to SDK",
            "scripts/deadmines.py": "workspace controller source; process already imported",
            "azsdk/session/spellcheck.go": "workspace reference; client executable hash identifies the loaded SDK"}
        for filename, data in inputs.items():
            snapshot = output / "source" / filename
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            snapshot.write_bytes(data)
        lab.write_json(output / "report.json", report)
        script = inputs["scripts/deadmines_driver.lua"].decode("utf-8")
        armed = []
        leader = self.names[0]
        leader_guid = before["characters"][leader]["guid"]
        wall_deadline = None
        started = before["characters"][leader]["now_ms"]
        started_monotonic = time.monotonic()
        preparation_started = started_monotonic
        started_wall_ms = time.time() * 1000
        speed = before["characters"][leader]["simulation_speed"]
        report["simulation_speed"] = speed
        report["started_wall_ms"] = started_wall_ms
        report["goal_entry"] = STAGES[stage][0]
        fresh_kills, next_kill_read = {}, 0
        nearby_cache, next_nearby_read = [], 0
        recovery_seen = False
        wipe_recovery = False
        movement_stalled = False
        progress = MovementProgress()
        parked_since = None
        try:
            for actor in self.agents:
                name = actor["Char"]
                config = {"owner": owner, "leader": leader_guid, "role": self.plan["roles"][name],
                          "seconds": seconds, "closing_seconds": CLOSING_SECONDS, "go": False,
                          "healer": before["characters"][self.names[1]]["guid"],
                          "roster_guids": ",".join(before["characters"][n]["guid"] for n in self.names),
                          "end_at_ms": started + seconds * 1000, "target": None, "hold": True}
                literal = "{" + ",".join(k + "=" + (str(v).lower() if isinstance(v, bool) else str(v) if isinstance(v, (int, float)) else json.dumps(v))
                    for k, v in config.items() if v is not None) + "}"
                armed.append(name)  # Claim may succeed even when its response is lost.
                self.lua(name, 'if deadmines_owner then error("actor already owned") end; '
                    'for _,t in ipairs(task.list()) do if t.state~="done" and t.state~="stopped" and t.state~="failed" '
                    'then error("actor has an active task") end end; deadmines_config=' + literal + '; ' + script + '; return true')
            def prepared():
                values = self.each(lambda name: self.lua(name,
                    'return {phase=deadmines_state and deadmines_state.phase,owner=deadmines_owner,tasks=task.list()}'))
                report["preparation"] = values
                for name, value in values.items():
                    if value.get("owner") != owner or any(t.get("name") == "deadmines_driver"
                        and t.get("state") in ("failed", "stopped", "done") for t in value["tasks"]):
                        raise RuntimeError(f"{name} did not retain a live preparation task")
                return all(value.get("phase") == "ready" for value in values.values())
            self.wait(prepared, 60, "all five preparation tasks before the gameplay clock starts")
            started = self.lua(leader, "return now()")
            started_monotonic = time.monotonic()
            started_wall_ms = time.time() * 1000
            report["preparation_wall_seconds"] = started_monotonic - preparation_started
            report["started_wall_ms"] = started_wall_ms
            self.each(lambda name: self.lua(name, 'if deadmines_owner~=' + json.dumps(owner) +
                ' then error("ownership changed before start") end; deadmines_config.end_at_ms=' +
                str(started + seconds * 1000) + '; deadmines_config.go=true; return true'))
            wall_deadline = time.monotonic() + (seconds + CLOSING_SECONDS) / speed + 60
            target = None
            while time.monotonic() < wall_deadline:
                actors = self.each(lambda name: self.sample(name, detailed=False))
                tank = actors[leader]
                elapsed = (tank["now_ms"] - started) / 1000
                observation = {"game_seconds": elapsed, "actors": {n: {k: v for k, v in a.items()
                    if k not in ("nearby", "threats", "gear", "group", "tasks", "required_spells", "driver")}
                    for n, a in actors.items()}}
                for name, actor in actors.items():
                    observation["actors"][name]["driver"] = {k: v for k, v in (actor.get("driver") or {}).items() if k != "attempts"}
                report["observations"].append(observation)
                lab.write_json(output / "report.json", report)
                print(json.dumps({"game_seconds": round(elapsed, 1), "target": target,
                    "party": {n: {"alive": a["alive"], "hp": a["health"], "mana": a["power"],
                        "combat": a["in_combat"], "phase": (a.get("driver") or {}).get("phase"),
                        "failures": (a.get("driver") or {}).get("failures")} for n, a in actors.items()}}), flush=True)
                if elapsed >= next_kill_read:
                    fresh_kills = confirmed_kills(self.directory / "events", started_wall_ms)
                    report["event_reader"] = event_reader_stats(self.directory / "events")
                    report["attempt_checkpoints"] = fresh_kills
                    next_kill_read = elapsed + 5
                dead = [name for name, actor in actors.items() if not actor["alive"]]
                if dead:
                    recovery_seen = True
                    report.setdefault("first_party_death", {"game_seconds": elapsed, "characters": dead})
                if len(dead) == 5 and not wipe_recovery:
                    wipe_recovery = True
                    report["full_wipe"] = {"game_seconds": elapsed, "characters": dead,
                        "policy": "one native corpse-run per actor; no spirit healer fallback"}
                    # Add one bounded recovery window, independent of a nearly
                    # expired combat/return window. Never extend it repeatedly.
                    wall_deadline = max(wall_deadline, time.monotonic() + 420 / speed + 90)
                if wipe_recovery:
                    report["wipe_recovery"] = {name: (actor.get("driver") or {}).get("recovery")
                                               for name, actor in actors.items()}
                    if all(value and value.get("finished_ms") for value in report["wipe_recovery"].values()) and dead:
                        raise RuntimeError("Bounded full-wipe recovery finished with characters still dead; evidence retained")
                if (tank.get("driver") or {}).get("stall"):
                    movement_stalled = True
                    report.setdefault("movement_stall", tank["driver"]["stall"])
                    if quiet_party(actors):
                        raise RuntimeError("Movement leg reported arrival without observed progress; stopping this quiet attempt")
                attention = {n: a["driver"]["target_attention"] for n, a in actors.items()
                             if (a.get("driver") or {}).get("target_attention")}
                if attention:
                    recovery_seen = True
                    report.setdefault("target_attention", attention)
                if progress.stalled(tank) and quiet_party(actors):
                    report["movement_stall"] = {"reason": "no_observed_progress_for_40_game_seconds",
                                                "position": tank["position"], "game_seconds": elapsed}
                    raise RuntimeError("Advancing controller made no observed progress for 40 game seconds")
                ending = elapsed >= seconds or STAGES[stage][0] in fresh_kills or recovery_seen or movement_stalled
                if ending and parked(actors):
                    parked_since = elapsed if parked_since is None else parked_since
                    if elapsed - parked_since >= 3:
                        report["reason"] = "window_complete_and_party_parked"
                        report["parked_verified"] = True
                        break
                else:
                    parked_since = None
                threats = [u for u in tank["threats"] if u.get("alive")]
                healthy = all(a["alive"] and a["health"]["current"] / max(1, a["health"]["max"]) > .85
                    and (a["power"]["type"] not in ("mana", "Mana") or a["power"]["current"] / max(1, a["power"]["max"]) > .65)
                    for a in actors.values())
                together = party_together(actors, leader, self.names[1])
                if not ending and healthy and together and elapsed > 20 and elapsed >= next_nearby_read:
                    nearby_cache, retry = self.observe_readonly(leader, "return units.nearby(70)")
                    nearby_cache = nearby_cache or []
                    next_nearby_read = elapsed + 5
                    if retry:
                        report.setdefault("spatial_observation_retries", []).append(retry)
                living = {u["guid"]: u for u in nearby_cache if u.get("alive") and u.get("attackable") and u.get("reaction") == "hostile"}
                if target not in living or ending:
                    target = threats[0]["guid"] if threats else None
                if not ending and not target and healthy and together and elapsed > 20:
                    candidates = [u for u in living.values() if new_pull(u, tank["position"])]
                    candidates.sort(key=lambda u: u.get("path_distance", u["distance"]))
                    if candidates:
                        target = candidates[0]["guid"]
                hold = target is None
                point = ENTRANCE if ending else STAGES[stage][1]
                def update(name):
                    return self.lua(name, 'if deadmines_owner~=' + json.dumps(owner) + ' then error("ownership changed") end; '
                        'deadmines_config.target=' + (json.dumps(target) if target else 'nil') + '; '
                        'deadmines_config.hold=' + str(hold).lower() + '; '
                        'deadmines_config.ending=' + str(ending).lower() + '; '
                        'deadmines_config.wipe_recover=' + str(wipe_recovery).lower() + '; '
                        'deadmines_config.pull_allowed=' + str(not ending and healthy and together).lower() + '; '
                        'deadmines_config.advance=' + str(healthy and together and not target and elapsed > 20).lower() + '; '
                        'deadmines_config.point={x=' + str(point["x"]) + ',y=' + str(point["y"]) + ',z=' + str(point["z"]) + '}; return true')
                self.each(update)
                time.sleep(min(.8, 1 / speed))
            else:
                raise TimeoutError("Deadmines wall watchdog expired")
        except Exception as error:
            report["error"] = {"type": type(error).__name__, "message": str(error)}
            raise
        finally:
            report["timing"] = {"wall_seconds_before_logout": time.monotonic() - started_monotonic,
                                 "last_observed_game_seconds": report["observations"][-1]["game_seconds"] if report["observations"] else 0}
            self.finish_attempt(report, output, armed, owner)

    def finish_attempt(self, report, output, armed, owner):
        # A lost final observation must not discard the combat record or skip
        # cleanup on another actor. Never clear a different controller's claim.
        stopped_names = set()
        for name in armed:
            try:
                stopped = self.lua(name, 'if deadmines_owner~=' + json.dumps(owner) + ' then return false end; '
                    'task.stop("deadmines_driver"); combat.stop(); spells.stop_casting(); spells.stop_auto_repeat(); '
                    'return true')
                if stopped is not True:
                    raise RuntimeError("Ownership changed; the actor was left untouched")
                stopped_names.add(name)
            except Exception as error:
                report["cleanup_errors"].append({"character": name, "error": str(error)})
        try:
            report["after"] = self.status()
        except Exception as error:
            report["after_unconfirmed"] = {"type": type(error).__name__, "message": str(error)}
        try:
            report["checkpoints"] = confirmed_kills(self.directory / "events")
            if report.get("started_wall_ms") is not None:
                report["attempt_checkpoints"] = confirmed_kills(self.directory / "events", report["started_wall_ms"])
                report["goal_met"] = report["goal_entry"] in report["attempt_checkpoints"]
        except Exception as error:
            report["checkpoint_error"] = str(error)
        full_ownership = stopped_names == set(getattr(self, "names", armed)) and len(stopped_names) == 5
        quiet = quiet_party(report.get("after", {}).get("characters", {}))
        if full_ownership and (report.get("parked_verified") or quiet):
            try:
                self.disconnect_party(owner=owner)
                report["logout_confirmed"] = self.offline()
                if not report.get("parked_verified"):
                    report["exit_mode"] = "quiet_native_logout_after_failure"
            except Exception as error:
                report["cleanup_errors"].append({"stage": "logout", "error": str(error)})
        lab.write_json(output / "report.json", report)
        print("Attempt report: " + str(output / "report.json"), flush=True)

    def disconnect_party(self, owner=None):
        """Save the owned characters normally; keep the viewer for inspection."""
        if lab.owned(self.service):
            if owner is not None:
                claims = self.each(lambda name: self.lua(name, 'return deadmines_owner==' + json.dumps(owner)))
                if not all(claims.values()):
                    raise RuntimeError("Party ownership changed before logout; leaving it untouched")
            for name in self.names:
                guard = ('if deadmines_owner~=' + json.dumps(owner) + ' then error("ownership changed before logout") end; ') if owner else ''
                self.lua(name, guard + 'client.send(0x04B, ""); return true')
            self.wait(self.offline, 90, "native Deadmines logout and saved characters")
            lab.terminate_owned(self.service)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("setup", "status", "run", "stop"))
    parser.add_argument("--instance", default="deadmines", type=lab.instance_name)
    parser.add_argument("--seconds", type=float, default=180)
    parser.add_argument("--stage", choices=STAGES, default="first")
    parser.add_argument("--sdk-binary", type=Path)
    parser.add_argument("--sdk-sha256")
    args = parser.parse_args()
    lab.select_instance(args.instance)
    with lab.file_lock(lab.LAB / ".operation.lock", timeout=5):
        candidate = verified_sdk(args.sdk_binary, args.sdk_sha256) if args.sdk_binary else None
        dungeon = Deadmines(sdk_binary=candidate)
        if args.action == "run":
            dungeon.run(args.seconds, args.stage)
        else:
            getattr(dungeon, args.action)()


if __name__ == "__main__":
    main()

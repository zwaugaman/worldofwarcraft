"""Prepare and exercise an isolated, geared ten-player native UpperBlackrock party.

Start the realm first: python scripts/windows_lab.py start --instance upperblackrock --mode server --speed 2
Then: python scripts/upperblackrock.py setup|status|run|stop --instance upperblackrock
The driver is bounded SDK Lua controlled by this chat; it is not Playerbots AI.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time
import uuid

import scenario
from scenario import Scenario
import windows_lab as lab

scenario.TASKS["upperblackrock"] = "suite/tasks/upperblackrock-local.yaml"
BOSSES = {9816:'Pyroguard Emberseer',10264:'Solakar Flamewreath',10899:'Goraluk Anvilcrack',10339:'Gyth',10429:'Warchief Rend Blackhand',10430:'The Beast',10363:'General Drakkisath'}
ENTRANCE = {"x":78.5083,"y":-225.044,"z":49.839}

CLOSING_SECONDS = 600
REQUIRED = {"warrior": ["Defensive Stance", "Taunt", "Sunder Armor"],
            "priest": ["Heal", "Lesser Heal", "Resurrection"],
            "rogue": ["Sinister Strike", "Eviscerate"],
            "mage": ["Frostbolt", "Conjure Water"],
            "paladin": ["Holy Light", "Seal of Righteousness"]}


def confirmed_kills(directory, since_ms=None):
    """Only native kill events establish checkpoints; disappearance is insufficient."""
    found = {}
    for path in sorted(directory.glob("*.events.jsonl")):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict):
                    continue
                if since_ms is not None and (type(event.get("t")) not in (int, float) or event["t"] < since_ms):
                    continue
                data = event.get("data") or {}
                if not isinstance(data, dict) or not isinstance(data.get("victim"), dict):
                    continue
                entry = data["victim"].get("entry")
                if event.get("type") in ("kill", "party_kill") and entry in BOSSES:
                    found.setdefault(entry, {"name": BOSSES[entry], "file": str(path), "event": event})
    return found


def party_ready(actors):
    if len(actors) != 10:
        return False
    guids = {actor["guid"] for actor in actors.values()}
    return all(actor["level"] == 60 and actor["alive"] and actor["position"]["map"] == 229
        and actor.get("group") and actor["group"].get("raid") and len(actor["group"]["members"]) == 9
        and len(set(actor["visible_players"]) & (guids - {actor["guid"]})) == 9
        and all(actor["required_spells"].values()) for actor in actors.values())


def parked(actors):
    return len(actors) == 10 and all(actor["alive"] and actor["position"]["map"] == 229
        and not actor["in_combat"] and not actor.get("threats") and math.dist(
            [actor["position"][k] for k in ("x", "y", "z")], list(ENTRANCE.values())) < 18
        for actor in actors.values())


def quiet_party(actors):
    return len(actors) == 10 and all(actor["alive"] and not actor["in_combat"]
                                    and not actor.get("threats") for actor in actors.values())


class MovementProgress:
    """An advancing controller must change observed position within game time."""
    def __init__(self):
        self.position = None
        self.at_ms = None

    def stalled(self, actor):
        position = [actor["position"][key] for key in ("x", "y", "z")]
        now_ms = actor["now_ms"]
        advancing = (actor.get("driver") or {}).get("phase") == "advancing" and not actor["in_combat"]
        if (actor.get("movement") or {}).get("state") in ("planning", "pending"):
            advancing = False
        if self.position is None or not advancing or math.dist(position, self.position) >= 1:
            self.position, self.at_ms = position, now_ms
            return False
        return now_ms - self.at_ms >= 40000


def verified_sdk(path, expected_sha256):
    path = Path(path).resolve(strict=True)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if not expected_sha256 or digest.lower() != expected_sha256.lower():
        raise ValueError("SDK candidate SHA256 does not match the expected verified build")
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("SDK candidate is not a native Windows executable")
    return path


def reserve_owned_scenario_ports(state_path, initial):
    # Same shared reservation lock and checks, restricted to the documented realm directories.
    # Avoid recursively walking every compiler and MySQL data file under var/local.
    with lab.file_lock(lab.DEFAULT_LAB / "scenarios" / ".ports.lock", timeout=15):
        state=lab.read_json(state_path) if state_path.exists() else dict(initial)
        if "rpc_port" in state:
            return state
        reserved=set(lab.DEFAULT_PORTS.values())
        roots=[lab.DEFAULT_LAB]+[p for p in lab.INSTANCES.iterdir() if p.is_dir()]
        for root in roots:
            for path in (root / "scenarios").glob("*/state.json"):
                prior=lab.read_json(path)
                reserved.update(prior.get(key,0) for key in ("rpc_port","viewer_port"))
        for port in range(19080,19500,2):
            if not reserved.intersection((port,port+1)) and all(lab.port_available(p) for p in (port,port+1)):
                state.update(rpc_port=port,viewer_port=port+1,phase="planned")
                lab.write_json(state_path,state)
                return state
        raise RuntimeError("No free scenario ports")


scenario.reserve_scenario_ports=reserve_owned_scenario_ports


class UpperBlackrock(Scenario):
    def __init__(self, sdk_binary=None):
        self.sdk_binary = sdk_binary
        super().__init__("upperblackrock")
        # Preparation supplies are explicit, level-appropriate and applied only
        # to this scenario's fresh offline characters, never during combat.
        if self.state["phase"] == "planned":
            self.plan["scenario"]["Start"] = {"Name": "northshire", "X": -8949.95, "Y": -132.49,
                                              "Z": 83.53, "Map": 0, "Zone": 12}
            for actor in self.agents:
                actor["Kit"]["Items"] = [{"Entry":8932,"Count":80},{"Entry":18300,"Count":120},
                                         {"Entry":13446,"Count":20},{"Entry":13444,"Count":20}]
            self.agents[0]["Kit"]["Items"].append({"Entry":12344,"Count":1})
            lab.write_json(self.path, self.plan)

    def each(self, fn):
        with ThreadPoolExecutor(max_workers=10) as pool:
            return dict(zip(self.names, pool.map(fn, self.names)))

    def client_executable(self):
        return self.sdk_binary or super().client_executable()

    def setup(self):
        self.check_gear()
        # start() completes party preparation before the base's final readiness
        # check. Connected clients alone do not establish a usable dungeon party.
        super().setup()
        return self.status()

    def ensure_entrance_tele(self):
        row=lab.sql("SELECT target_map,target_position_x,target_position_y,target_position_z,target_orientation FROM acore_world.areatrigger_teleport WHERE target_map=229 AND ID=1468 LIMIT 1;")
        fields=row.split("\t")
        if len(fields)!=5 or fields[0]!="229": raise RuntimeError("Native UpperBlackrock entrance is unavailable")
        if not lab.sql("SELECT id FROM acore_world.game_tele WHERE name='ChatUpperBlackrockEntry';"):
            ident=int(lab.sql("SELECT MAX(id) FROM acore_world.game_tele;"))+1
            lab.sql("INSERT INTO acore_world.game_tele (id,position_x,position_y,position_z,orientation,map,name) VALUES ("+str(ident)+","+",".join(fields[1:])+",229,'ChatUpperBlackrockEntry');")
            lab.soap("reload game_tele")

    def start(self):
        if not self.state.get("staged"): self.ensure_entrance_tele()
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
            if i==2 and not (group or {}).get("raid"):
                self.lua(leader, 'task.spawn("prepare_native_raid",function() await(group.raid(),6) end);return true')
                self.wait(lambda:self.lua(leader,"return group.info().raid"),10,"native ten-player raid conversion")
            self.lua(leader, f"group.invite({json.dumps(name)}); return true")
            self.wait(lambda: self.lua(name, "return group.invited_by()"), 10, f"invite for {name}")
            self.lua(name, "group.accept(); return true")
            self.wait(lambda: len((self.lua(leader, "return group.info()") or {}).get("members", [])) == i,
                      10, f"party membership for {name}")
        self.lua(leader,'task.spawn("prepare_raid_loot",function() await(group.set_loot("free_for_all"),6) end);return true')
        # Do not restage a party after gameplay or any checkpoint has occurred.
        if not self.state.get("staged"):
            for name in self.names:
                if self.lua(name, "return me.in_combat()"):
                    raise RuntimeError(f"{name} entered combat before staging")
                lab.soap(f"teleport name {name} ChatUpperBlackrockEntry")
                self.wait(lambda: self.lua(name, "return me.position().map==229 and me.movement().state=='free'"),
                          15, f"{name} to enter UpperBlackrock")
        # World-port acknowledgement precedes the nearby object updates. Wait
        # for the actual party observations rather than treating it as failure.
        self.wait(lambda: party_ready(self.each(self.sample)), 20, "all ten players to observe their party inside UpperBlackrock")
        self.state["staged"] = True
        self.save()
        result = self.status()
        if not result["live_verified"]:
            raise RuntimeError("The party is not together, alive, trained and inside UpperBlackrock")
        return result

    def sample(self, name, detailed=True):
        required = json.dumps(REQUIRED[next(a["Class"] for a in self.agents if a["Char"] == name)])
        # json is a Lua module, so build an ordinary literal instead of decoding.
        required = "{" + ",".join(json.dumps(s) for s in json.loads(required)) + "}"
        if not detailed:
            value, retry = self.observe_readonly(name,
                'local state={} for k,v in pairs(upperblackrock_state or {}) do if k~="attempts" then state[k]=v end end; '
                'return {guid=me.guid(),level=me.level(),alive=me.alive(),health=me.health(),power=me.power(),'
                'position=me.position(),in_combat=me.in_combat(),now_ms=now(),simulation_speed=simulation_speed(),'
                'movement=me.movement(),driver=state,owner=upperblackrock_owner,threats=units.threats(),nearby=' +
                ('units.nearby(50)' if name == self.names[0] else '{}') + '}')
            if retry:
                value["observation_retry"] = retry
            return value
        value, retry = self.observe_readonly(name,
            'local known={} for _,s in ipairs(' + required + ') do local v=spells.find(s); '
            'known[s]=v and {id=v.id,rank=v.rank} or false end; '
            'local visible={} for _,u in ipairs(units.players(120)) do visible[#visible+1]=u.guid end; '
            'return {guid=me.guid(),level=me.level(),alive=me.alive(),health=me.health(),power=me.power(),'
            'position=me.position(),in_combat=me.in_combat(),group=group.info(),gear=me.gear(),'
            'required_spells=known,tasks=task.list(),now_ms=now(),simulation_speed=simulation_speed(),'
            'visible_players=visible,driver=upperblackrock_state,owner=upperblackrock_owner,threats=units.threats(),nearby=' + ('units.nearby(50)' if name == self.names[0] else '{}') + '}')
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
            result["controller"]["active"] = any(c.get("owner") and any(t["name"] == "upperblackrock_driver"
                and t["state"] not in ("done", "failed", "stopped") for t in c["tasks"])
                for c in result["characters"].values())
            result["controller"]["source"] = "live ownership claim and task.list"
        result["checkpoints"] = confirmed_kills(self.directory / "events")
        result["kill_confirmed"] = 10363 in result["checkpoints"]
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
            armor_max = {"priest": 1, "mage": 1, "rogue": 2, "warrior": 4, "paladin": 4}[actor["Class"]]
            count = lab.sql("SELECT COUNT(*) FROM acore_world.item_template WHERE entry IN (" +
                ",".join(str(int(entry)) for entry in ids) + ") AND RequiredLevel<=60 AND Quality<=3 AND ItemLevel<=63 " +
                f"AND NOT (class=4 AND subclass BETWEEN 1 AND 4 AND subclass>{armor_max}) " +
                f"AND (AllowableClass<=0 OR AllowableClass & {1 << (scenario.CLASSES[actor['Class']] - 1)}) " +
                f"AND (AllowableRace<=0 OR AllowableRace & {1 << (scenario.RACES[actor['Race']] - 1)});")
            checks.append({"character": actor["Char"], "legal_items": int(count), "expected_items": len(ids)})
        report = {"checks": checks, "passed": all(c["legal_items"] == c["expected_items"] for c in checks)}
        lab.write_json(self.directory / "preflight.json", report)
        if not report["passed"]:
            raise RuntimeError("Level-60 equipment eligibility checks failed: " + json.dumps(checks))
        return report

    def disconnect_party(self, owner=None):
        """Save the owned characters normally; keep the viewer for inspection."""
        if lab.owned(self.service):
            if owner is not None:
                claims = self.each(lambda name: self.lua(name, 'return upperblackrock_owner==' + json.dumps(owner)))
                if not all(claims.values()):
                    raise RuntimeError("Party ownership changed before logout; leaving it untouched")
            for name in self.names:
                guard = ('if upperblackrock_owner~=' + json.dumps(owner) + ' then error("ownership changed before logout") end; ') if owner else ''
                self.lua(name, guard + 'client.send(0x04B, ""); return true')
            self.wait(self.offline, 90, "native UpperBlackrock logout and saved characters")
            lab.terminate_owned(self.service)


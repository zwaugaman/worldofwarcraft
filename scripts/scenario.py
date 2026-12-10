"""Prepare and observe native raid/leveling sessions; setup never pulls a boss.

python scripts/scenario.py setup|start|status|stop|check raid|leveling [--instance default]
The SDK sessions have no LLM controller attached. The Unix azbench supervisor can
run the same task with --model sol when an autonomous benchmark is wanted.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import json
import math
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

import windows_lab as lab

TASKS = {"raid": "suite/tasks/anubrekhan.yaml", "leveling": "suite/tasks/leveling-60.yaml"}
CLASSES = {"warrior": 1, "paladin": 2, "hunter": 3, "rogue": 4, "priest": 5,
           "shaman": 7, "mage": 8, "warlock": 9, "druid": 11}
RACES = {"human": 1, "dwarf": 3, "night elf": 4, "draenei": 11}


def new_event_stream(directory,policy="legacy"):
    """A bounded trial can retain history without replaying prior sessions."""
    if policy=="legacy":
        return {"policy":policy,"directory":str(directory/"events")}
    if policy!="per_launch":
        raise ValueError("Unknown scenario event policy")
    run_id=uuid.uuid4().hex
    path=directory/"event-runs"/run_id
    path.mkdir(parents=True)
    return {"policy":policy,"directory":str(path),"run_id":run_id}


def controller_observation(tasks, probe, observed_at):
    """Report live Lua evidence without inventing native AI or LLM attachment."""
    active=[t for t in (tasks or []) if t.get("state") in ("new","running","waiting","paused")]
    result={"transport":{"kind":"sdk_client","source":"owned scenario RPC"},
            "driver":{"kind":"sdk_lua" if active else "unknown","active":bool(active),
                      "tasks":active,"source":"task.list","observed_at":observed_at},
            "gameplay_owner":{"kind":"unknown","source":"not observed"},
            "native_ai":{"attachment":"unknown","source":"not observed"},
            "llm":{"configured_model":"unknown","inference_activity":"unknown","source":"not observed"}}
    if probe and not probe.get("done") and any(t.get("name")=="concurrency_probe" for t in active):
        declared=probe.get("controller") or {}
        if declared.get("kind")=="sdk_lua":
            result["fixture"]={**declared,"source":"live concurrency_probe task and probe metadata"}
            result["gameplay_owner"]={"kind":"sdk_lua","source":"live concurrency_probe task and probe metadata"}
    return result


def reserve_scenario_ports(state_path, initial):
    # Realm operation locks are independent; port reservations span all realms.
    with lab.file_lock(lab.DEFAULT_LAB / "scenarios" / ".ports.lock", timeout=15):
        state=lab.read_json(state_path) if state_path.exists() else dict(initial)
        if "rpc_port" in state:
            return state
        reserved=set(lab.DEFAULT_PORTS.values())
        paths=(path for pattern in ("scenarios/*/state.json",
                                   "instances/*/scenarios/*/state.json")
               for path in lab.DEFAULT_LAB.glob(pattern))
        for path in paths:
            old=lab.read_json(path)
            reserved.update(old.get(key,0) for key in ("rpc_port","viewer_port"))
        for port in range(19080,19500,2):
            if not reserved.intersection((port,port+1)) and all(lab.port_available(p) for p in (port,port+1)):
                state.update(rpc_port=port,viewer_port=port+1,phase="planned")
                lab.write_json(state_path,state)
                return state
        raise RuntimeError("No free scenario ports")


class Scenario:
    def __init__(self, mode):
        self.mode = mode
        self.directory = lab.LAB / "scenarios" / mode
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "plan.json"
        self.service = "scenario-" + mode
        self.viewer = self.service + "-viewer"
        self.state_path = self.directory / "state.json"
        self.state = lab.read_json(self.state_path) if self.state_path.exists() else {}
        if self.path.exists():
            self.plan = lab.read_json(self.path)
        else:
            output = lab.run([lab.runtime_binary("azscenario"), "plan", TASKS[mode]],
                             capture_output=True, text=True, encoding="utf-8")
            self.plan = json.loads(output.stdout)
            lab.write_json(self.path, self.plan)
        self.agents = self.plan["scenario"]["Agents"]
        self.names = [a["Char"] for a in self.agents]
        if "rpc_port" not in self.state:
            self.state=reserve_scenario_ports(self.state_path,self.state)

    def save(self):
        lab.write_json(self.state_path, self.state)

    def event_directory(self):
        stream=self.state.get("event_stream") or {}
        directory=Path(stream.get("directory",self.directory/"events")).resolve()
        if not directory.is_relative_to(self.directory.resolve()):
            raise ValueError("Scenario event archive is outside its owned directory")
        return directory

    def tool(self, *args):
        return lab.run([lab.runtime_binary("azscenario"), *args])

    def rpc(self, method, params=None):
        record = lab.records().get(self.service, {})
        if not lab.owned(self.service) or lab.listener_pid(self.state["rpc_port"]) != record.get("pid"):
            raise RuntimeError("Scenario sessions are not running on their owned RPC port")
        request = urllib.request.Request(f'http://127.0.0.1:{self.state["rpc_port"]}/rpc',
                    json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode(),
                    {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=15) as response:
            value = json.load(response)
        if "error" in value:
            raise RuntimeError(value["error"])
        return value["result"]

    def lua(self, char, code):
        result = self.rpc("script.eval", {"char": char, "code": code})
        if result.get("script_errors"):
            raise RuntimeError(f'{char}: {result["script_errors"]}')
        return result.get("result")

    def observe_readonly(self, char, code):
        """One bounded retry for a cold, static observation; never for actions."""
        retry_reason="script_context_timeout"
        try:
            return self.lua(char,code),None
        except RuntimeError as error:
            if "context deadline exceeded" not in str(error):
                raise
        except (OSError,urllib.error.URLError) as error:
            reason=getattr(error,"reason",error)
            if getattr(reason,"winerror",None)!=10055:
                raise
            retry_reason="windows_socket_buffer_refusal"
            time.sleep(.25)
        value=self.lua(char,code)
        return value,{"character":char,"reason":retry_reason,"attempts":2}

    def wait(self, predicate, seconds, description):
        deadline, next_notice = time.monotonic()+seconds, time.monotonic()+25
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            if time.monotonic() >= next_notice:
                print(f"Waiting for {description}...", flush=True)
                next_notice += 25
            time.sleep(0.3)
        raise TimeoutError(f"Timed out waiting for {description}; inspect {lab.LOGS}")

    def offline(self):
        return all(lab.sql(f"SELECT online FROM acore_characters.characters WHERE name='{name}';") == "0"
                   for name in self.names)

    def client_executable(self):
        return lab.runtime_binary("azsdk")

    def launch(self, duration=None):
        if lab.owned(self.service):
            return
        if not lab.port_available(self.state["rpc_port"]):
            raise RuntimeError("Scenario RPC port is occupied by another process")
        clock = lab.clock_state()
        if not clock or not lab.listening(lab.PORTS["world"]):
            raise RuntimeError(f"Start the realm first: ./local.ps1 start -Instance {lab.INSTANCE}")
        config = {"auth_server": f'127.0.0.1:{lab.PORTS["auth"]}', "data_dir": str(lab.ROOT / "data"),
                  "listen": f'127.0.0.1:{self.state["rpc_port"]}', "characters": [
            {"name": a["Char"], "account": "sc"+a["Name"], "password": "sc"+a["Name"],
             "race": RACES[a["Race"]], "class": CLASSES[a["Class"]],
             "workspace": str(self.directory / a["Name"])} for a in self.agents]}
        for a in self.agents:
            (self.directory / a["Name"]).mkdir(exist_ok=True)
        config_path = self.directory / "clients.json"
        lab.write_json(config_path, config)
        event_stream=new_event_stream(self.directory,self.state.get("event_policy","legacy"))
        args = [self.client_executable(), "-config", config_path, "-events", event_stream["directory"]]
        if duration is not None:
            args += ["-duration", str(duration)+"s"]
        lab.spawn(self.service, args, simulation=clock["speed"])
        event_stream["process"]=lab.records()[self.service]
        self.state["event_stream"]=event_stream
        self.save()
        self.wait(lambda: lab.listener_pid(self.state["rpc_port"]) == lab.records().get(self.service, {}).get("pid"),
                  15, "scenario RPC")
        def in_world():
            sessions = self.rpc("sessions.list")
            failed=[s for s in sessions if s["status"]=="error"]
            if failed:
                raise RuntimeError(f"Scenario login failed: {failed}")
            return len(sessions)==len(self.names) and all(s["status"]=="in_world" for s in sessions)
        self.wait(in_world, 45, "all characters to enter the world")
        def engines_ready():
            for name in self.names:
                try:
                    _,retry=self.observe_readonly(name,"return me.level()")
                    if retry:
                        history=self.state.setdefault("startup_observation_retries",[])
                        history.append({**retry,"event_run_id":event_stream.get("run_id"),
                            "process":event_stream["process"],"recorded_at":datetime.now(timezone.utc).isoformat()})
                        self.state["startup_observation_retries"]=history[-20:]
                        self.save()
                except RuntimeError as error:
                    if "not in the world yet" in str(error):
                        return False
                    raise
            return True
        self.wait(engines_ready, 45, "all character script engines to become ready")

    def finish_bounded(self, seconds):
        self.wait(lambda: not lab.owned(self.service), seconds+45, "bounded setup sessions to log out")
        self.wait(self.offline, 40, "confirmed offline characters")

    def setup(self):
        if self.state["phase"] == "ready":
            self.start()
            return
        if not lab.listening(lab.PORTS["world"]):
            raise RuntimeError(f"Realm is not ready. Start it with ./local.ps1 start -Instance {lab.INSTANCE}")
        catalogs=lab.sql("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='wowbench' "
                         "AND table_name IN ('creature_spawn','spell','reaction','area');")
        if catalogs!="4":
            print(f"Building game-data lookups for {lab.INSTANCE}...",flush=True)
            lab.run([lab.runtime_binary("azworld"),"setup"],timeout=300)
            lab.write_json(lab.LAB/"world-data-ready.json",{"version":1})
        # Provision only new scenario accounts; never reset another account's credentials.
        owners = self.state.setdefault("accounts", {})
        for a in self.agents:
            user = "sc"+a["Name"]
            existing = lab.sql(f"SELECT id FROM acore_auth.account WHERE username='{user.upper()}';")
            if existing and owners.get(user) != int(existing):
                raise RuntimeError(f"Account {user} already exists outside this scenario")
            if not existing:
                lab.run([lab.runtime_binary("azaccount"), "-user", user, "-password", user, "-gm", "0"], capture_output=True)
                owners[user] = int(lab.sql(f"SELECT id FROM acore_auth.account WHERE username='{user.upper()}';"))
                self.save()
        if self.state["phase"] == "planned":
            print("Creating fresh scenario characters through the native server...", flush=True)
            self.launch(duration=20)
            self.finish_bounded(20)
            self.state["phase"] = "created"
            self.save()
        # Verify ownership before any offline preparation.
        for a in self.agents:
            actual = lab.sql(f"SELECT account FROM acore_characters.characters WHERE name='{a['Char']}';")
            if actual != str(owners["sc"+a["Name"]]):
                raise RuntimeError(f"{a['Char']} is not owned by this scenario")
        if self.state["phase"] == "created":
            self.tool("apply", self.path, *(["--hub"] if self.mode=="raid" else []))
            self.state["phase"] = "equipped"
            self.save()
        if self.mode=="raid" and self.state["phase"]=="equipped":
            print("Forming the native ten-player raid...", flush=True)
            if lab.owned(self.service):
                self.finish_bounded(90)
            self.launch(duration=90)
            leader = self.names[0]
            for i, name in enumerate(self.names[1:], 1):
                group = self.lua(leader, "return group.info()")
                if group and any(m["name"]==name for m in group["members"]):
                    continue
                self.lua(leader, f"group.invite({json.dumps(name)}); return true")
                self.wait(lambda: self.lua(name, "return group.invited_by()"), 7, f"invite for {name}")
                self.lua(name, "group.accept(); return true")
                self.wait(lambda: len((self.lua(leader, "return group.info()") or {}).get("members", []))==i,
                          7, f"membership for {name}")
                if i==1:
                    self.lua(leader, "group.raid(); return true")
                    self.wait(lambda: (self.lua(leader, "return group.info()") or {}).get("raid"), 7, "raid conversion")
            self.finish_bounded(90)
            self.state["phase"] = "grouped"
            self.save()
        if self.mode=="raid" and self.state["phase"]=="grouped":
            self.launch_ready()
            self.stage_raid()
        self.state["phase"] = "ready"
        self.save()
        result=self.start()
        if not result["live_verified"]:
            raise RuntimeError("Scenario clients launched, but live scenario readiness was not verified")

    def stage_raid(self):
        # A first login to a new instance goes to its entrance regardless of an
        # offline position. Use the stock admin teleport, then ordinary movement.
        row=lab.sql("SELECT map,position_x,position_y,position_z FROM acore_world.game_tele WHERE name='BossAnubRekhan';")
        marker=row.split("\t")
        if len(marker)!=4 or marker[0]!="533" or math.dist([float(v) for v in marker[1:]], [3308.59,-3476.29,287.161])<40:
            raise RuntimeError("The stock Anub'Rekhan staging teleport is missing or unsafe")
        start=self.plan["scenario"]["Start"]
        radius=self.plan["scenario"]["Spread"]/2
        # Enter together after the server has loaded every player's raid
        # membership. Offline instance logins can otherwise be evicted later.
        for name in self.names:
            if self.lua(name,"return me.in_combat()"):
                raise RuntimeError(f"{name} is in combat; refusing preparation teleport")
            lab.soap(f"teleport name {name} Stormwind")
            self.wait(lambda: self.lua(name,"return me.position().map==0 and me.movement().state=='free'"),15,f"{name} to leave the old instance")
        for i,name in enumerate(self.names):
            if self.lua(name,"return me.in_combat()"):
                raise RuntimeError(f"{name} is in combat; refusing preparation teleport")
            lab.soap(f"teleport name {name} BossAnubRekhan")
            self.wait(lambda: self.lua(name,"return me.position().map==533 and me.movement().state=='free'"),15,f"{name} to enter Naxxramas")
            angle=2*math.pi*i/len(self.names)
            x,y=start["X"]+radius*math.cos(angle),start["Y"]+radius*math.sin(angle)
            self.stage_move(name,x,y,start["Z"])
        for i,name in enumerate(self.names):
            angle=2*math.pi*i/len(self.names)
            x,y=start["X"]+radius*math.cos(angle),start["Y"]+radius*math.sin(angle)
            self.finish_stage_move(name,x,y,start["Z"])

    def stage_move(self,name,x,y,z):
        self.lua(name,'scenario_stage_result=nil; task.spawn("scenario_stage", function() '
                 f'scenario_stage_result=await(move.to({x},{y},{z})); end); return true')

    def finish_stage_move(self,name,x,y,z):
        for attempt in range(2):
            def settled():
                value=self.lua(name,"return {position=me.position(),movement=me.movement(),moving=me.moving(),combat=me.in_combat(),result=scenario_stage_result}")
                if value["combat"]:
                    raise RuntimeError(f"{name} entered combat while staging")
                action=value.get("result")
                if action and not action.get("ok"):
                    raise RuntimeError(f"{name} staging move failed: {action}")
                if action and value["movement"]["state"]=="free" and not value["moving"]:
                    return value
                return None
            value=self.wait(settled,30,f"{name} to reach the starting position")
            pos=value["position"]
            if pos["map"]==533 and math.hypot(pos["x"]-x,pos["y"]-y)<=4 and abs(pos["z"]-z)<=3:
                return
            if attempt:
                raise RuntimeError(f"{name} staging move completed but its observed position did not hold: {pos}")
            # A late transfer correction can replace an early movement pose.
            # Keep the failed postcondition visible, then make one ordinary move.
            retries=self.state.setdefault("staging_retries",[])
            retries.append({"character":name,"position":pos,"reason":"completed_move_position_did_not_hold",
                            "recorded_at":datetime.now(timezone.utc).isoformat()})
            self.state["staging_retries"]=retries[-20:]
            self.save()
            self.stage_move(name,x,y,z)

    def launch_ready(self):
        for attempt in range(3):
            try:
                if lab.owned(self.service):
                    sessions=self.rpc("sessions.list")
                    if any(s["status"]=="error" for s in sessions):
                        raise RuntimeError("A scenario session has a login error")
                self.launch()
                break
            except (RuntimeError,TimeoutError):
                if attempt==2 or encounter_evidence(self.event_directory()):
                    raise
                print("Retrying a failed pre-pull login after normal scenario logout...",flush=True)
                self.stop()

    def resume(self):
        """Reconnect saved actors without staging or asserting encounter readiness."""
        if self.state["phase"]!="ready":
            raise RuntimeError("Run setup first")
        if not lab.owned(self.service) and not self.offline():
            raise RuntimeError("Saved actors are online without this scenario's owned SDK")
        self.launch_ready()
        characters={}
        with lab.deadline_scope(time.monotonic()+45):
            for name in self.names:
                value,retry=self.observe_readonly(name,
                    'return {guid=me.guid(),level=me.level(),alive=me.alive(),health=me.health(),power=me.power(),'
                    'position=me.position(),combat=me.in_combat(),tasks=task.list(),'
                    'owner=concurrency_probe_owner,preparation_owner=raid_prepare_claim and raid_prepare_claim.owner}')
                if not isinstance(value,dict) or not isinstance(value.get('guid'),str) or not value['guid'].isdigit() or int(value['guid'])==0:
                    raise RuntimeError(f"{name}: native resume identity was not observed")
                characters[name]=value
                if retry:characters[name]['observation_retry']=retry
        if len({c['guid'] for c in characters.values()})!=len(self.names):
            raise RuntimeError("Native resume identities are not unique")
        result={"mode":self.mode,"instance":lab.INSTANCE,"resume_verified":True,
                "scope":"native client reconnection only; encounter readiness is separate",
                "staging_performed":False,"controller_attached":False,
                "recorded_at":datetime.now(timezone.utc).isoformat(),"characters":characters,
                "event_stream":self.state.get("event_stream",{})}
        lab.write_json(self.directory/"resume.json",result)
        print(json.dumps(result,indent=2))
        return result

    def start(self):
        if self.state["phase"] != "ready":
            raise RuntimeError("Run setup first")
        self.launch_ready()
        if self.mode=="raid" and not encounter_evidence(self.event_directory()):
            self.stage_raid()
        if not lab.owned(self.viewer):
            if not lab.port_available(self.state["viewer_port"]):
                raise RuntimeError("Scenario viewer port is occupied")
            lab.spawn(self.viewer, [lab.runtime_binary("azview"), "live",
                       *(self.event_directory() / f"{name}.events.jsonl" for name in self.names),
                       "--host", "127.0.0.1", "--port", str(self.state["viewer_port"]),
                       "--data", lab.ROOT / "data", "--rpc", f'http://127.0.0.1:{self.state["rpc_port"]}/rpc',
                       "--screenshots", self.directory / "screenshots", "--command-log", self.directory / "commands.jsonl"])
        return self.status()

    def status(self):
        result = {"mode": self.mode, "phase": self.state["phase"], "instance": lab.INSTANCE,
                  "goal": self.plan["scenario"]["Goal"], "controller": "not observed; scenario clients stopped",
                  "viewer": f'http://127.0.0.1:{self.state["viewer_port"]}/command',
                  "rpc": f'http://127.0.0.1:{self.state["rpc_port"]}/rpc',
                  "recorded_at": datetime.now(timezone.utc).isoformat(), "live_verified": False,
                  "kill_confirmed": False, "characters": {}}
        if lab.owned(self.service):
            for name in self.names:
                value,retry = self.observe_readonly(name, "local visible={} for _,u in ipairs(units.players(120)) do visible[#visible+1]=u.guid end "
                    "local p=concurrency_probe_state; "
                    "return {guid=me.guid(),visible_players=visible,level=me.level(),xp=me.xp(),alive=me.alive(),health=me.health(),"
                    "position=me.position(),group=group.info(),combat=me.in_combat(),unspent_talents=(talents.points and talents.points() or talents.list().points),"
                    "tasks=task.list(),probe=p and {controller=p.controller,done=p.done,started_ms=p.started_ms,ended_ms=p.ended_ms}}")
                result["characters"][name]=value
                if retry:
                    result.setdefault("observation_retries",[]).append(retry)
                character=result["characters"][name]
                character["controller_evidence"]=controller_observation(character.pop("tasks",None),character.pop("probe",None),result["recorded_at"])
            active=sum(c["controller_evidence"]["driver"]["active"] for c in result["characters"].values())
            result["controller"]=(f"SDK Lua tasks active on {active} characters" if active else "no active SDK Lua tasks observed")
            if self.mode=="raid":
                boss=None
                # A hub login cannot see this boss. Scanning every Stormwind
                # creature for it causes expensive, irrelevant spatial queries.
                if result["characters"][self.names[0]]["position"]["map"]==533:
                    cached=self.state.get("boss_guid")
                    if cached:
                        boss,retry=self.observe_readonly(self.names[0],"return units.get("+json.dumps(cached)+")")
                        if retry:
                            result.setdefault("observation_retries",[]).append({**retry,"query":"cached_boss"})
                        if boss and boss.get("entry")!=15956:
                            boss=None
                    if not boss:
                        boss,retry=self.observe_readonly(self.names[0],"for _,u in ipairs(units.nearby(120)) do if u.entry==15956 then return u end end")
                        if retry:
                            result.setdefault("observation_retries",[]).append({**retry,"query":"discover_boss"})
                    if boss and self.state.get("boss_guid")!=boss["guid"]:
                        self.state["boss_guid"]=boss["guid"]
                        self.save()
                result["boss"] = boss
                mode = lab.sql("SELECT g.raidDifficulty FROM acore_characters.groups g JOIN acore_characters.group_member m "
                               "ON m.guid=g.guid JOIN acore_characters.characters c ON c.guid=m.memberGuid "
                               f"WHERE c.name='{self.names[0]}';")
                result["raid_difficulty"] = mode
                guids={c["guid"] for c in result["characters"].values()}
                for c in result["characters"].values():
                    c["visible_raid_members"]=len(set(c["visible_players"]) & (guids-{c["guid"]}))
                result["live_verified"] = bool(mode=="0" and boss and boss.get("alive") and all(
                    c["level"]==80 and c["alive"] and c["position"]["map"]==533
                    and c["visible_raid_members"]==9 and c["group"] and c["group"].get("raid") and len(c["group"]["members"])==9
                    for c in result["characters"].values()))
            else:
                result["live_verified"] = bool(result["characters"])
                result["level_60_reached"] = all(c["level"]>=60 for c in result["characters"].values())
        evidence = kill_evidence(self.event_directory()) if self.mode=="raid" else None
        result["event_stream"]={**self.state.get("event_stream",{}),"directory":str(self.event_directory())}
        result["kill_confirmed"] = evidence is not None
        if evidence:
            result["kill_evidence"] = evidence
        lab.write_json(self.directory / "status.json", result)
        brief={k:v for k,v in result.items() if k!="characters"}
        brief["characters"]={name:{k:v for k,v in c.items() if k!="group"} for name,c in result["characters"].items()}
        print(json.dumps(brief, indent=2))
        return result

    def stop(self):
        if lab.owned(self.service):
            evidence={"kind":"independent owned native scenario logout","characters":{},"errors":[]}
            try:
                sessions=self.rpc("sessions.list")
                names=[s["char"] for s in sessions if s["status"]=="in_world" and s["char"] in self.names]
            except Exception as error:
                evidence["errors"].append({"stage":"sessions.list","error":repr(error)})
                names=list(self.names)
            def logout(name):
                rows={}
                for stage,code in (("stop_tasks",'task.stop(); combat.stop(); return true'),
                                   ("request_logout",'client.send(0x04B, ""); return true')):
                    try:rows[stage]={"reply":self.lua(name,code)}
                    except Exception as error:rows[stage]={"error":repr(error)}
                return name,rows
            try:
                # A timed-out actor must neither skip the remaining actors nor
                # prevent its own logout attempt after a task-stop RPC fails.
                with ThreadPoolExecutor(max_workers=max(1,min(10,len(names)))) as pool:
                    evidence["characters"]=dict(pool.map(logout,names))
                self.wait(self.offline, 90, "native scenario logout and saved characters")
                evidence["native_offline_confirmed"]=True
            except BaseException as error:
                evidence["error"]=repr(error)
                raise
            finally:
                lab.write_json(self.directory/"stop.json",evidence)
            lab.terminate_owned(self.service)
        lab.terminate_owned(self.viewer)
        print("Scenario characters saved and disconnected; the realm and other sessions remain running.")

    def check(self):
        report = {"task": TASKS[self.mode], "characters": len(self.names), "roles": self.plan["roles"],
                  "goal": self.plan["scenario"]["Goal"], "live_verified": False, "checks": []}
        if self.mode=="raid":
            roles=list(self.plan["roles"].values())
            report["checks"].append({"name":"ten level-80 players: two tanks, three healers, five DPS",
                "passed":len(self.agents)==10 and roles.count("Tank")==2 and roles.count("Healer")==3
                and roles.count("DPS")==5 and all(a["Kit"]["Level"]==80 for a in self.agents)})
            row=lab.sql("SELECT ct.entry,ct.name,ct.minlevel,ct.ScriptName,c.map,c.x,c.y,c.z FROM "
                        "acore_world.creature_template ct JOIN wowbench.creature_spawn c ON c.id=ct.entry "
                        "WHERE ct.entry=15956 AND c.map=533 LIMIT 1;")
            if not row:
                raise RuntimeError("Anub'Rekhan has no native spawn on map 533")
            fields=row.split("\t")
            report["boss"]={"entry":int(fields[0]),"name":fields[1],"level":int(fields[2]),"script":fields[3],
                            "map":int(fields[4]),"position":[float(n) for n in fields[5:8]]}
            report["checks"].append({"name":"native Anub'Rekhan encounter script", "passed":fields[3]=="boss_anubrekhan"})
            start=self.plan["scenario"]["Start"]
            distance=math.dist([start[k] for k in ("X","Y","Z")],report["boss"]["position"])
            report["distance_to_boss_yards"]=round(distance,1)
            report["checks"].append({"name":"staging outside aggro range", "passed":distance-self.plan["scenario"]["Spread"]/2>40})
            trash=lab.sql("SELECT c.x,c.y,c.z FROM wowbench.creature_spawn c JOIN acore_world.creature_template ct ON ct.entry=c.id "
                          "WHERE c.map=533 AND ct.minlevel>=80 AND c.id<>15956;")
            nearest=min(math.dist([start[k] for k in ("X","Y","Z")],[float(v) for v in row.split("\t")]) for row in trash.splitlines())
            report["nearest_elite_trash_yards"]=round(nearest,1)
            report["checks"].append({"name":"staging clear of nearby elite trash", "passed":nearest-self.plan["scenario"]["Spread"]/2>=40})
            for a in self.agents:
                kit=a["Kit"]
                ids=",".join(str(int(v)) for v in kit["Gear"].values())
                count=lab.sql(f"SELECT COUNT(*) FROM acore_world.item_template WHERE entry IN ({ids}) "
                    f"AND RequiredLevel<=80 AND Quality<=3 AND ItemLevel<=200 "
                    f"AND (AllowableClass<=0 OR AllowableClass & {1<<(CLASSES[a['Class']]-1)}) "
                    f"AND (AllowableRace<=0 OR AllowableRace & {1<<(RACES[a['Race']]-1)});")
                report["checks"].append({"name":a["Char"]+" usable starting gear", "passed":int(count)==len(set(kit["Gear"].values()))})
            for filename in ("mmaps/533.mmap", "vmaps/533.vmtree"):
                report["checks"].append({"name":filename,"passed":(lab.ROOT / "data" / filename).exists()})
        else:
            report["checks"].append({"name":"fresh level-1 start without kit or boost", "passed":all(a["Kit"] is None for a in self.agents)
                                     and not self.plan["scenario"]["Level"] and self.plan["scenario"]["Start"]["Map"]==0})
        report["passed"]=all(c["passed"] for c in report["checks"])
        lab.write_json(self.directory / "preflight.json",report)
        print(json.dumps(report,indent=2))
        if not report["passed"]:
            raise RuntimeError("Scenario preflight failed")
        return report


def encounter_evidence(directory):
    for path in directory.glob("*.events.jsonl"):
        with path.open(encoding="utf-8") as events:
            for line in events:
                try:
                    event=json.loads(line)
                except json.JSONDecodeError:
                    continue
                data=event.get("data",{})
                if event.get("type") in ("damage","kill","party_kill") and isinstance(data,dict):
                    if any(isinstance(data.get(key),dict) and data[key].get("entry") in (15956,16573,16698)
                           for key in ("src","dst","victim")):
                        return event
    return None


def kill_evidence(directory):
    """A disappeared boss or a successful pull command never establishes a kill."""
    for path in sorted(directory.glob("*.events.jsonl")):
        with path.open(encoding="utf-8") as events:
            for line in events:
                try:
                    event=json.loads(line)
                except json.JSONDecodeError:
                    continue
                data=event.get("data",event)
                if event.get("type") in ("kill","party_kill") and isinstance(data,dict) and data.get("victim",{}).get("entry")==15956:
                    return {"file":str(path),"event":event}
    return None


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("setup","start","resume","status","stop","check"))
    parser.add_argument("mode",choices=TASKS)
    parser.add_argument("--instance",default="default",type=lab.instance_name)
    args=parser.parse_args()
    lab.select_instance(args.instance)
    # Use the realm's lock so a scenario cannot launch while that realm saves,
    # stops, or changes launch settings. Other instances have independent locks.
    with lab.file_lock(lab.LAB / ".operation.lock",timeout=5):
        scenario=Scenario(args.mode)
        getattr(scenario,args.action)()


if __name__=="__main__":
    main()

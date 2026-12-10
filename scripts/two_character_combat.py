"""Make both ordinary Leeroy characters hit the same enemy; keep packet evidence."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import time

import windows_lab as lab
from windows_lab import CHARACTERS, evaluate, rpc, sql

WAR, MAGE = CHARACTERS


def lua(char, code):
    reply = evaluate(char, code)
    if reply.get("script_errors"):
        raise RuntimeError(f"{char}: {reply['script_errors']}")
    return reply.get("result")


def snapshot(char):
    return lua(char, "return {name=me.name(), guid=me.guid(), class=me.class(), "
               "level=me.level(), health=me.health(), alive=me.alive(), "
               "position=me.position(), group=group.info(), nearby=units.nearby(30)}")


def start_task(char, body):
    return lua(char, 'task.stop("local_demo"); local_demo={done=false}; '
               'local id=task.spawn("local_demo", function() local function perform() ' + body +
               '; end; perform(); local_demo.done=true; end); local_demo.task_id=id; return id')


def wait_task(char, timeout=90):
    clock = lab.clock_state()
    end = time.monotonic() + timeout / (clock["speed"] if clock else 1)
    while time.monotonic() < end:
        state = lua(char, "return {demo=local_demo,tasks=task.list()}")
        demo = state.get("demo") or {}
        if demo.get("done"):
            if demo.get("error"):
                raise RuntimeError(f"{char}: {demo['error']}")
            return demo
        for task in state.get("tasks") or []:
            if task.get("id") == demo.get("task_id") and task.get("error"):
                raise RuntimeError(f"{char}: {task['error']}")
        time.sleep(0.5)
    raise TimeoutError(f"{char} did not complete its combat task: {state}")


def ensure_party():
    if not lua(WAR, "return group.info()"):
        lua(WAR, f'group.invite("{MAGE}"); return true')
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if lua(MAGE, "return group.invited_by()"):
                lua(MAGE, "group.accept(); return true")
                break
            time.sleep(0.3)
    end = time.monotonic() + 15
    while time.monotonic() < end:
        if all(lua(c, "return group.info()") for c in CHARACTERS):
            return
        time.sleep(0.3)
    raise RuntimeError("Party membership was not acknowledged by the server")


def damage(char, target, since):
    entries = lua(char, f"return combat.log({since})") or []
    return [e for e in entries if e.get("src", {}).get("name") == char
            and e.get("dst", {}).get("guid") == target
            and e.get("kind") in ("melee", "spell", "dot") and e.get("amount", 0) > 0]


def main():
    sessions = rpc("sessions.list")
    if len(sessions) != 2 or any(s["status"] != "in_world" for s in sessions):
        raise RuntimeError(f"Both clients must be in the world: {sessions}")
    ensure_party()
    before = {c: snapshot(c) for c in CHARACTERS}
    if not all(s["alive"] for s in before.values()):
        raise RuntimeError("Both characters must be alive before starting")
    shared = {u["guid"] for u in before[MAGE]["nearby"] or []}
    candidates = [u for u in before[WAR]["nearby"] or []
                  if u["guid"] in shared and u.get("alive") and u.get("attackable")
                  and not u.get("elite") and u.get("level", 99) <= 2
                  and not u.get("roles") and u.get("type") != "critter"
                  and u.get("reaction") != "friendly" and not u.get("tapped_by_other")]
    candidates.sort(key=lambda u: (u.get("entry") != 299, u["distance"]))
    if not candidates:
        raise RuntimeError("No shared low-level enemy is visible; walk both characters toward nearby wolves")
    target = candidates[0]
    guid = target["guid"]
    quoted = json.dumps(guid)
    print(f"Target: {target['name']} (level {target['level']}, GUID {guid})", flush=True)
    for char, reach in ((WAR, 4), (MAGE, 18)):
        start_task(char, "for attempt=1,8 do "
                   f"local_demo.approach=act.approach{{unit={quoted},range={reach},timeout=15}}; "
                   "if local_demo.approach.ok then break end; wait(0.2) end; "
                   "if not local_demo.approach.ok then local_demo.error=local_demo.approach.error end")
    for char in CHARACTERS:
        print(f"{char}: {wait_task(char)}", flush=True)
    # combat.log uses the instance's game clock, which may run faster or slower.
    since = int(lua(WAR, "return now()")) - 1000
    # A ranged pull makes the wandering wolf come to the party. The warrior
    # then tags it in melee; only server damage messages establish success.
    start_task(MAGE, "for attempt=1,5 do "
               f"move.face({quoted}); wait(0.1); local_demo.cast=await(spells.cast(133,{quoted})); "
               "if local_demo.cast.ok then return end; wait(0.2) end; "
               "local_demo.error=local_demo.cast.error")
    mage = wait_task(MAGE, 45)
    print(f"{MAGE}: cast result {mage.get('cast')}", flush=True)
    start_task(WAR, "local deadline=now()+25000; while now()<deadline do "
               f"local u=units.get({quoted}); if not u or not u.alive then break end; "
               f"if u.distance>4.5 then act.approach{{unit={quoted},range=4,timeout=5}} end; "
               f"move.face({quoted}); combat.attack({quoted}); wait(0.2); "
               f"for _,e in ipairs(combat.log({since})) do "
               f"if e.src.guid==me.guid() and e.dst.guid=={quoted} and (e.amount or 0)>0 "
               'and (e.kind=="melee" or e.kind=="spell" or e.kind=="dot") then '
               "combat.stop(); local_demo.hit=e; return end end; wait(0.1) end; "
               'combat.stop(); local_demo.error="No warrior damage was observed"')
    warrior = wait_task(WAR, 30)
    print(f"{WAR}: server observed hit {warrior.get('hit')}", flush=True)
    clock = lab.clock_state()
    end = time.monotonic() + 10 / (clock["speed"] if clock else 1)
    while time.monotonic() < end:
        hits = {c: damage(c, guid, since) for c in CHARACTERS}
        if all(hits.values()):
            break
        time.sleep(0.3)
    if not all(hits.values()):
        raise RuntimeError(f"The server did not report positive damage from both characters: {hits}")
    # Finish the encounter after proving both contributions.
    start_task(WAR, f"local deadline=now()+45*1000; while now()<deadline and me.alive() do "
               f"local u=units.get({quoted}); if not u or not u.alive then break end; "
               f"act.approach{{unit={quoted},range=4,timeout=10}}; move.face({quoted}); "
               f"combat.attack({quoted}); wait(0.3) end; combat.stop()")
    start_task(MAGE, f"local deadline=now()+45*1000; while now()<deadline and me.alive() do "
               f"local u=units.get({quoted}); if not u or not u.alive then break end; "
               f"act.cast(133,{quoted},{{approach=true}}); wait(0.3) end")
    for char in CHARACTERS:
        wait_task(char, 60)
        lua(char, 'task.stop("local_demo"); combat.stop(); return true')
    hits = {c: damage(c, guid, since) for c in CHARACTERS}
    after = {c: snapshot(c) for c in CHARACTERS}
    enemy_after = lua(WAR, f"return units.get({quoted})")
    logs = {c: lua(c, f"return combat.log({since})") for c in CHARACTERS}
    result = {
        "success": all(hits.values()),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "source": "Leeroy combat.log: decoded AzerothCore server combat packets",
        "enemy_before": target,
        "enemy_after": enemy_after,
        "characters": {c: {"guid": before[c]["guid"], "class": before[c]["class"],
                            "level": before[c]["level"], "damage": sum(e["amount"] for e in hits[c]),
                            "hits": hits[c], "health_after": after[c]["health"],
                            "alive_after": after[c]["alive"]} for c in CHARACTERS},
        "game_accounts": sql("SELECT a.username,COALESCE(aa.gmlevel,0) FROM acore_auth.account a "
                             "LEFT JOIN acore_auth.account_access aa ON aa.id=a.id "
                             "WHERE a.username IN ('LEEROYWAR','LEEROYMAGE');"),
        "combat_logs": logs,
        "before": before,
        "after": after,
    }
    result["instance"] = lab.INSTANCE
    path = lab.LAB / ("combat-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
    path.write_text(json.dumps(result, indent=2))
    (lab.LAB / "combat-result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps({"success": result["success"], "enemy": target["name"],
                      "characters": result["characters"], "evidence": str(path)}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", type=lab.instance_name, default="default")
    args = parser.parse_args()
    lab.select_instance(args.instance)
    with lab.file_lock(lab.LAB / ".operation.lock"):
        main()

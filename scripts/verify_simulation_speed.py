"""Exercise startup-only simulation speeds in a stopped, isolated Windows world.

Uses scripted clients, no model calls or graphical game windows. Keeps a JSON
report, saves and stops the selected world, and never selects the default world.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.request

import windows_lab as lab


def rpc(port, method, params=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{port}/rpc", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.load(response)
    if "error" in result:
        raise RuntimeError(result["error"])
    return result["result"]


def lua(port, code):
    reply = rpc(port, "script.eval", {"code": code})
    if reply.get("script_errors"):
        raise RuntimeError(reply["script_errors"])
    return reply.get("result")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def client(role, character, account, speed):
    port = free_port()
    for attempt in range(3):
        lab.spawn(role, [lab.runtime_binary("azsdk"), "-char", character, "-account", account,
                        "-password", account, "-race", "1", "-class", "8",
                        "-auth", f'127.0.0.1:{lab.PORTS["auth"]}', "-data", lab.ROOT / "data",
                        "-listen", f"127.0.0.1:{port}", "-events", lab.LAB / "speed-regression" / f"{character}.events.jsonl"], simulation=speed)
        deadline = time.monotonic() + 70
        failure = "client did not become ready"
        while time.monotonic() < deadline and lab.owned(role):
            try:
                sessions = rpc(port, "sessions.list")
                if sessions[0]["status"] == "error":
                    failure = sessions[0].get("error", failure)
                    break
                if sessions[0]["status"] == "in_world" and lua(port, "return simulation_speed()") == speed:
                    return port
            except (OSError, RuntimeError, ValueError):
                pass
            time.sleep(0.1)
        # Retry only an initial login that has already exited, never a live character.
        if lab.owned(role):
            raise RuntimeError(f"{role}: {failure}")
        if attempt < 2:
            time.sleep(0.5 * (attempt + 1))
    raise RuntimeError(f"{role}: initial authentication failed after retries")


def task(port, name, body, speed, game_timeout=40):
    tag = f"{name}-{time.time_ns()}"
    lua(port, 'speed_probe={done=false}; task.spawn("speed_regression",function() '
        f'events.emit("speed_begin",{{tag={json.dumps(tag)}}}); local started=now(); '
        'local ok,err=pcall(function() ' + body + ' end); '
        'speed_probe.game_ms=now()-started; if not ok then speed_probe.error=tostring(err) end; '
        f'events.emit("speed_end",{{tag={json.dumps(tag)}}}); speed_probe.done=true; end)')
    deadline = time.monotonic() + game_timeout / speed + 15
    while time.monotonic() < deadline:
        result = lua(port, "return speed_probe")
        if result and result.get("done"):
            if result.get("error"):
                raise RuntimeError(f"{name}: {json.dumps(result)}")
            events = rpc(port, "events.query", {"types": ["script.speed_begin", "script.speed_end"], "last": 100, "full": True})
            matching = [event for event in events if event.get("data", {}).get("tag") == tag]
            if len(matching) != 2:
                raise RuntimeError(f"{name}: missing timing events: {events}")
            result["wall_ms"] = matching[1]["t"] - matching[0]["t"]
            expected = result["game_ms"] / speed
            if abs(result["wall_ms"] - expected) > max(50, expected * 0.03):
                raise AssertionError(f"{name}: real/game clock mismatch: {result}")
            print(json.dumps({"speed": speed, "check": name, "game_ms": result["game_ms"],
                              "wall_ms": result["wall_ms"]}), flush=True)
            return result
        time.sleep(min(0.1, 0.02 / speed))
    raise TimeoutError(f"{name} did not finish")


def position_distance(a, b):
    return math.sqrt(sum((a[key] - b[key]) ** 2 for key in ("x", "y", "z")))


def stop_world():
    # The verifier holds the instance's lifecycle lock for the whole matrix.
    # Keep the launcher's normal save/exit and helper-ledger lock inside it.
    with lab.file_lock(lab.LAB / ".processes.lock", timeout=15):
        lab._stop_locked()


def is_active(status):
    return (any(item["owned"] or item["listening"] for item in status["services"].values())
            or any(lab.owned(role) for role in status["processes"]))


def verify_rate(speed, previous, state):
    result = {"speed": speed, "checks": {}}
    state["current_result"] = result
    lab._start(speed, mode="server")
    normal = client("speed-normal", "Ratewalker", "leeroymage", speed)
    gm = client("speed-gm", "Clockaudit", "leeroyadmin", speed)
    records = lab.records()
    result["runtime"] = {}
    for role in ("world", "speed-normal", "speed-gm"):
        executable = Path(records[role]["exe"])
        result["runtime"][role] = {"path": str(executable),
                                   "sha256": hashlib.sha256(executable.read_bytes()).hexdigest()}
    start_game = lua(gm, "return now()")
    checks = result["checks"]
    checks["item_metadata"] = task(gm, "item_metadata", 'local r=await(items.info(6948)); '
                                    'assert(r.ok,json.encode(r))', speed)

    # A restart must not move game time backward or lose a saved character.
    position = lua(normal, "return me.position()")
    print(json.dumps({"speed": speed, "logged_in_position": position}), flush=True)
    if previous:
        assert start_game >= previous["game_ms"], (previous, start_game)
        assert position_distance(position, previous["position"]) < 1, (position, previous["position"])
        current_cd = lua(gm, "return items.cooldown(6948)")
        if previous.get("cooldown_ms", 0) > 0:
            expected_cd = max(0, previous["cooldown_ms"] - (start_game - previous["game_ms"]))
            assert abs(current_cd - expected_cd) < 3000, {"cooldown": current_cd, "expected": expected_cd}
        checks["restart"] = {"position": position, "hearthstone_ms": current_cd}

    wait = task(gm, "wait", "wait(2)", speed)
    assert 1900 <= wait["game_ms"] <= 2800, wait
    checks["wait"] = wait

    # Real-time RPC waits must not accelerate or slow down with the world.
    started = time.monotonic()
    waited = rpc(gm, "events.wait", {"types": ["regression_never_emitted"], "timeout_s": 0.3})
    elapsed = time.monotonic() - started
    assert 0.2 <= elapsed < 3 and waited.get("timed_out"), (elapsed, waited)
    checks["rpc_wall_timeout_s"] = elapsed

    try:
        lab.check_simulation_start(2 if speed != 2 else 1)
    except RuntimeError as error:
        assert "already running" in str(error), str(error)
    else:
        raise AssertionError("changed a running world's speed")
    checks["live_change_rejected"] = True

    mismatch_port = free_port()
    env = lab.environment(2 if speed != 2 else 1)
    mismatch = subprocess.run([str(lab.runtime_binary("azsdk")), "-char", "Mismatch", "-account", "invalid",
                               "-listen", f"127.0.0.1:{mismatch_port}"], cwd=lab.ROOT, env=env,
                              capture_output=True, text=True, timeout=10, **lab.hidden_process_options())
    assert mismatch.returncode != 0 and "mismatch" in mismatch.stderr, mismatch.stderr
    assert not lab.listening(mismatch_port)
    checks["client_mismatch_rejected"] = True

    # Force a short reader overlap with the next periodic server checkpoint.
    clock = lab.clock_state()
    time.sleep(max(0, 0.95 - (time.time_ns() - clock["wall_ns"]) / 1e9))
    with lab.SIM_CLOCK.open("rb"):
        time.sleep(0.35)
    deadline = time.monotonic() + 3
    while lab.clock_state()["wall_ns"] <= clock["wall_ns"] and time.monotonic() < deadline:
        time.sleep(0.05)
    assert lab.owned("world") and lab.clock_state()["wall_ns"] > clock["wall_ns"]
    checks["checkpoint_reader_overlap"] = True

    direction = 1 if state["cycle"] % 2 == 0 else -1
    move = task(normal, "movement", 'local p=me.position(); speed_probe.start=p; '
                f'local r=await(move.to(p.x+({12 * direction}),p.y,p.z)); assert(r.ok,json.encode(r)); '
                'wait(0.5); speed_probe.finish=me.position(); assert(not me.moving())', speed)
    assert position_distance(move["start"], move["finish"]) >= 8, move
    lab.soap("saveall")
    # SaveAllPlayers queues asynchronous database work. Wait for that actual
    # write; a successful SOAP response alone does not confirm its completion.
    deadline = time.monotonic() + 5
    while True:
        saved = [float(value) for value in lab.sql("SELECT position_x,position_y,position_z FROM acore_characters.characters WHERE name='Ratewalker';").split()]
        saved_position = dict(zip(("x", "y", "z"), saved))
        if position_distance(move["finish"], saved_position) < 1 or time.monotonic() >= deadline:
            break
        time.sleep(0.1)
    assert position_distance(move["finish"], saved_position) < 1, (move, saved_position)
    move["saved_position"] = saved_position
    checks["movement"] = move

    jump = task(normal, "jump", 'local p=me.position(); local r=await(move.jump()); '
                'assert(r.ok,json.encode(r)); wait(1.5); speed_probe.start=p; speed_probe.finish=me.position()', speed)
    assert abs(jump["finish"]["z"] - jump["start"]["z"]) < 0.75, jump
    checks["jump_landing"] = jump

    lua(gm, 'chat.say(".gm off"); chat.say(".cheat god on"); chat.say(".cheat power on"); '
            'chat.say(".npc add temp 31144"); return true')
    target = None
    for _ in range(80):
        target = next((unit for unit in (lua(gm, "return units.nearby(20)") or []) if unit.get("entry") == 31144), None)
        if target:
            break
        time.sleep(0.1)
    assert target, "training dummy was not observed"
    spell = lua(gm, "return spells.info(133)")
    cast = task(gm, "spell_cast", 'await(move.face(' + json.dumps(target["guid"]) + ')); local t=now(); '
                'speed_probe.cast=await(spells.cast(133,' + json.dumps(target["guid"]) + ')); speed_probe.cast_ms=now()-t', speed)
    assert abs(cast["cast_ms"] - spell["cast_ms"]) < 400, (cast, spell)
    assert cast["cast"]["ok"] or cast["cast"].get("error", {}).get("code") in ("miss", "resist", "immune"), cast
    checks["server_cast"] = cast

    gcd = task(gm, "gcd", 'wait(2); local r=await(spells.cast(168)); assert(r.ok,json.encode(r)); '
               'speed_probe.initial_ms=spells.cooldown(168); assert(speed_probe.initial_ms>300); '
               'while spells.cooldown(168)>0 do wait(0.05) end; '
               'r=await(spells.cast(168)); assert(r.ok,json.encode(r))', speed)
    checks["global_cooldown"] = gcd

    aura = task(gm, "aura", 'local function left() for _,a in ipairs(me.auras()) do if a.spell==168 then return a.seconds_left end end end; '
                'speed_probe.before=assert(left()); local t=now(); wait(2); speed_probe.elapsed=now()-t; '
                'speed_probe.after=assert(left())', speed)
    assert abs((aura["before"] - aura["after"]) * 1000 - aura["elapsed"]) < 350, aura
    checks["aura_countdown"] = aura

    lua(gm, 'task.spawn("speed_cancel",function() wait(1000) end); return task.stop("speed_cancel")')
    assert not any(t["name"] == "speed_cancel" and t["state"] not in ("stopped", "done") for t in lua(gm, "return task.list()"))
    checks["task_cancellation"] = True

    # Establish an actual persisted, long cooldown once, then check it on later
    # restarts at different speeds. This also exercises same-map teleport ACKs.
    if speed == 2 and not state.get("hearthstone_started"):
        cooldown = lua(gm, "return items.cooldown(6948)")
        if cooldown > 0:
            # Re-running the verifier can reuse the previous run's cooldown;
            # keep it intact so later restarts still test real persistence.
            checks["existing_hearthstone_cooldown_ms"] = cooldown
        else:
            info = lua(gm, "return spells.info(8690)")
            expected_cd = max(info["cooldown_ms"], info["category_cooldown_ms"])
            assert expected_cd > 60000, info
            hearth = task(gm, "hearthstone", 'while me.in_combat() do wait(0.2) end; '
                         'local r=await(items.use(6948)); assert(r.ok,json.encode(r)); wait(1); '
                         'speed_probe.cooldown_ms=items.cooldown(6948)', speed, game_timeout=50)
            assert abs(hearth["cooldown_ms"] - expected_cd) < 5000, (hearth, info)
            hearth["expected_cooldown_ms"] = expected_cd
            checks["hearthstone_teleport"] = hearth
        state["hearthstone_started"] = True

    # Read a live viewer at the normal-speed control point. Records remain on
    # real time even when the game's persisted epoch has shifted.
    if speed == 1 and not state.get("viewer_checked"):
        events = lab.LAB / "speed-regression"
        lab.spawn("viewer", [lab.runtime_binary("azview"), "live", events / "Ratewalker.events.jsonl", events / "Clockaudit.events.jsonl",
                             "--host", "127.0.0.1", "--port", str(lab.PORTS["viewer"]), "--data", lab.ROOT / "data",
                             "--rpc", f"http://127.0.0.1:{gm}/rpc"])
        lab.wait_port(lab.PORTS["viewer"], 30, "viewer")
        with urllib.request.urlopen(f'http://127.0.0.1:{lab.PORTS["viewer"]}/', timeout=20) as response:
            page = response.read().decode()
        assert "Ratewalker" in page and "Clockaudit" in page
        now = int(time.time() * 1000)
        with urllib.request.urlopen(f'http://127.0.0.1:{lab.PORTS["viewer"]}/samples?from={now-30000}&to={now+1000}', timeout=20) as response:
            samples = json.load(response)
        assert all(samples.get("samples", {}).get(name) for name in ("Ratewalker", "Clockaudit")), samples
        state["viewer_checked"] = True
        checks["viewer_wall_time_records"] = True

    current = lua(gm, 'return {game_ms=now(),cooldown_ms=items.cooldown(6948)}')
    current["position"] = lua(normal, "return me.position()")
    lab.soap("saveall")
    checks["alive"] = lua(normal, "return me.alive()") and lua(gm, "return me.alive()")
    assert checks["alive"]
    assert not lab.headless_state()["visible_windows"], lab.headless_state()
    result["resume"] = current
    state["cycle"] += 1
    return result, current


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", default="speed-check", type=lab.instance_name)
    parser.add_argument("--speeds", type=lab.simulation_speed, nargs="+", default=[0.1, 0.5, 1, 2, 10, 1])
    parser.add_argument("--sdk", type=Path)
    parser.add_argument("--world", type=Path)
    parser.add_argument("--report", type=Path, default=lab.ROOT / "var/speed-tests/gameplay-regression.json")
    args = parser.parse_args()
    if args.instance == "default":
        parser.error("use an isolated test instance, not default")
    lab.select_instance(args.instance, create=True)
    if is_active(lab.status_data(include_sessions=False)):
        parser.error("the selected test instance must be stopped")
    original_runtime = lab.runtime_binary
    overrides = {key: value.resolve() for key, value in {"azsdk": args.sdk, "worldserver": args.world}.items() if value}
    lab.runtime_binary = lambda name: overrides.get(name) or original_runtime(name)
    report = {"instance": args.instance, "success": False, "rates": [], "cleanup": False}
    args.report.parent.mkdir(parents=True, exist_ok=True)

    def save():
        lab.write_json(args.report, report)

    state, previous = {"cycle": 0}, None
    with lab.managed_operation("simulation-regression"):
        # Recheck under the lifecycle lock: another launcher could have started
        # this instance after the initial read. Never adopt its running world.
        if is_active(lab.status_data(include_sessions=False)):
            parser.error("the selected test instance must be stopped")
        save()
        try:
            for speed in args.speeds:
                result, previous = verify_rate(speed, previous, state)
                report["rates"].append(result)
                save()
                print(json.dumps({"speed": speed, "passed": list(result["checks"])}), flush=True)
                stop_world()
            report["success"] = True
        except BaseException as error:
            current = state.get("current_result")
            if current is not None and current not in report["rates"]:
                report["rates"].append(current)
            report["error"] = f"{type(error).__name__}: {error}"
            raise
        finally:
            try:
                stop_world()
            except BaseException as error:
                report["cleanup_error"] = f"{type(error).__name__}: {error}"
                raise
            finally:
                report["cleanup"] = not is_active(lab.status_data(include_sessions=False))
                save()


if __name__ == "__main__":
    main()

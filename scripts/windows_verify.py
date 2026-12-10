"""Read-only checks for the native Windows lab. Never start or stop services.

doctor checks the installation; verify checks the running clients and viewer.
Both print JSON, keep a report in var/local/windows-check/, and fail on errors.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import urllib.request

import windows_lab as lab

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "var/local"
MYSQL = LAB / "tools/mysql-8.4.13.1-winx64"
CHARACTERS = ("Leeroywar", "Leeroymage")
PORTS = lab.DEFAULT_PORTS.copy()


def rpc(method, params=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params or {}}).encode("utf-8")
    request = urllib.request.Request(f"http://127.0.0.1:{PORTS['clients']}/rpc", body,
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        data = json.load(response)
    if "error" in data:
        raise RuntimeError(data["error"])
    return data["result"]


def validate_sessions(sessions):
    names = {s.get("char") for s in sessions}
    if len(sessions) != len(CHARACTERS) or names != set(CHARACTERS) or any(s.get("status") != "in_world" for s in sessions):
        raise RuntimeError(f"Expected both local characters in_world, received {sessions}")
    return sessions


def event_stream(path):
    return lab.state_stream(path)


def executable_version(path):
    """Probe the loader and policy as well as the presence of the executable."""
    result = subprocess.run([str(path), "--version"], cwd=path.parent,
                            capture_output=True, **lab.hidden_process_options(),
                            text=True, encoding="utf-8", errors="replace", timeout=20,
                            )
    if result.returncode:
        raise RuntimeError(f"{path.name} --version exited {result.returncode}: "
                           + (result.stderr or result.stdout).strip())
    return (result.stdout or result.stderr).strip()


def validate_character(name, reply):
    if reply.get("script_errors"):
        raise RuntimeError(f"{name}: {reply['script_errors']}")
    result = reply.get("result")
    if not isinstance(result, dict) or result.get("name") != name or not result.get("guid"):
        raise RuntimeError(f"Unexpected character state for {name}: {result}")
    return result


def collect(command):
    checks = []

    def check(name, operation):
        try:
            checks.append({"name": name, "ok": True, "detail": operation()})
        except Exception as error:
            checks.append({"name": name, "ok": False, "error": str(error)})

    def require(condition, message, detail):
        if not condition:
            raise RuntimeError(message)
        return detail

    def file(path):
        return require(path.is_file(), f"Missing file: {path}", str(path))

    def data_dir(name):
        path = ROOT / "data" / name
        return require(path.is_dir() and next(path.iterdir(), None) is not None,
                       f"Missing or empty data directory: {path}", str(path))

    check("Windows", lambda: require(os.name == "nt", "Native Windows is required", platform.platform()))
    check("Python", lambda: require(sys.version_info >= (3, 10), "Python 3.10+ is required", sys.version))
    if command == "doctor":
        def go_version():
            go = lab.DEFAULT_LAB / "tools/go/bin/go.exe"
            executable = str(go) if go.is_file() else shutil.which("go")
            if not executable:
                raise RuntimeError("Go is missing; install the version in go.work")
            return subprocess.check_output([executable, "version"], text=True, cwd=ROOT, timeout=30,
                                           **lab.hidden_process_options()).strip()

        check("Go toolchain", go_version)
        for name in ("azsdk", "wow", "azworld", "azview", "azaccount"):
            check(f"{name}.exe", lambda name=name: file(lab.runtime_binary(name)))
        for name in ("authserver.exe", "worldserver.exe", "libmysql.dll", "libcrypto-3-x64.dll", "libssl-3-x64.dll", "legacy.dll"):
            check(name, lambda name=name: file(lab.BINARIES / name))
        for name in ("authserver.exe", "worldserver.exe"):
            check(f"{name} runtime", lambda name=name: executable_version(lab.BINARIES / name))
        for name in ("mysql.exe", "mysqld.exe", "mysqladmin.exe"):
            check(name, lambda name=name: file(MYSQL / "bin" / name))
        for name in ("maps", "vmaps", "mmaps", "dbc"):
            check(f"data/{name}", lambda name=name: data_dir(name))
        for app in ("authserver", "worldserver"):
            check(f"{app} config source", lambda app=app: file(
                ROOT / "server/azerothcore/src/server/apps" / app / f"{app}.conf.dist"))
    else:
        state = lab.status_data(include_sessions=False)
        mode = state["mode"]
        if state.get("lifecycle") is not None:
            check("lifecycle readiness", lambda: require(state["state"] == "running",
                  f"Lifecycle is {state['state']}: {state['lifecycle']}", state["lifecycle"]))
        if lab.INSTANCE != "default":
            check("instance ownership", lab.preflight_ports)
        for service in lab.expected_services(mode):
            value = state["services"][service]
            check(f"{service} port {value['port']}", lambda value=value: require(
                value["ready"], f"Expected listener is not owned and ready: {value}", value))
        check("simulation clock", lambda: require(lab.clock_state() is not None, "No server clock is published", lab.clock_state()))
        def headless():
            value = lab.headless_state()
            return require(not value["visible_windows"], f"Owned processes have visible windows: {value['visible_windows']}", value)
        check("headless processes", headless)
        want_clients, want_viewer = lab.MODES[mode]
        if want_clients:
            check("character sessions", lambda: validate_sessions(rpc("sessions.list")))
            for name in CHARACTERS:
                check(name, lambda name=name: validate_character(name, rpc("script.eval", {
                    "char": name,
                    "code": "return {name=me.name(),guid=me.guid(),alive=me.alive(),position=me.position()}",
                })))

        def viewer():
            with urllib.request.urlopen(f"http://127.0.0.1:{PORTS['viewer']}/", timeout=10) as response:
                html = response.read().decode("utf-8")
            return require(all(name in html for name in CHARACTERS),
                           "Viewer page does not contain both characters", "HTTP 200, both characters present")

        if want_viewer:
            check("live viewer", viewer)
        if want_clients:
            for name in CHARACTERS:
                check(f"{name} event stream", lambda name=name: event_stream(LAB / "events" / f"{name}.events.jsonl"))
    return {"command": command, "instance": lab.INSTANCE, "mode": lab.launch_mode(), "success": all(c["ok"] for c in checks),
            "recorded_at": datetime.now(timezone.utc).isoformat(), "checks": checks}


def main():
    global LAB, PORTS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("doctor", "verify"))
    parser.add_argument("--instance", type=lab.instance_name, default="default")
    args = parser.parse_args()
    try:
        lab.select_instance(args.instance)
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    LAB, PORTS = lab.LAB, lab.PORTS
    report = collect(args.command)
    output = LAB / "windows-check"
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{args.command}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["success"] else 1


if __name__ == "__main__":
    sys.exit(main())

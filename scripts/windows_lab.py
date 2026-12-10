"""Run this checkout's native Windows AzerothCore + two Leeroy clients.

Usage: python scripts/windows_lab.py start --instance sandbox --speed 2
       python scripts/windows_lab.py status|stop --instance sandbox
       python scripts/windows_lab.py list

Named worlds live in var/local/instances/<name>; the original world is default.
Each CLI invocation selects one world. Tools and game assets are shared.
"""

from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager, redirect_stdout
from contextvars import ContextVar
import ctypes
import filecmp
import http.client
import json
import math
import mmap
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

import request_deadlines

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LAB = ROOT / "var/local"
INSTANCES = DEFAULT_LAB / "instances"
INSTANCE = "default"
LAB = DEFAULT_LAB
TOOLS = DEFAULT_LAB / "tools"
MYSQL = TOOLS / "mysql-8.4.13.1-winx64"
SSL = TOOLS / "openssl/x64"
BINARIES = DEFAULT_LAB / "server"
SERVER = LAB / "server"
LOGS = LAB / "logs"
RECORD = LAB / "processes.json"
CHARACTERS = ("Leeroywar", "Leeroymage")
SIM_CLOCK = LAB / "simulation/clock.state"
MAX_CLOCK_EPOCH_NS = ((1 << 63) - 1) // 1_000_000 * 1_000_000
DEFAULT_PORTS = dict(mysql=3306, auth=3724, world=8085, soap=7878, clients=8780, viewer=8800)
PORTS = DEFAULT_PORTS.copy()
MODES = {"full": (True, True), "headless": (True, False), "server": (False, False)}
_operation = ContextVar("local_world_operation", default=None)
_json_output = ContextVar("local_world_json_output", default=False)
_deadline = ContextVar("local_world_deadline", default=None)


@contextmanager
def deadline_scope(deadline=None):
    current = _deadline.get()
    selected = current if deadline is None else deadline if current is None else min(current, deadline)
    token = _deadline.set(selected)
    try:
        yield
    finally:
        _deadline.reset(token)


def time_budget(maximum=None, deadline=None):
    current = _deadline.get()
    selected = current if deadline is None else deadline if current is None else min(current, deadline)
    if selected is None:
        return maximum
    remaining = selected - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Readiness deadline expired")
    return remaining if maximum is None else min(maximum, remaining)


def instance_name(value):
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", value) or re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", value):
        raise argparse.ArgumentTypeError("instance must be a lowercase name, 1-40 letters, digits or hyphens, starting with a letter")
    return value


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        # Raid reports can be tens of MB. Encode directly into the unpublished
        # file rather than retaining a second complete document and its chunks.
        with temporary.open("w", encoding="utf-8") as output:
            json.dump(value, output, indent=2)
            output.write("\n")
        deadline = time.monotonic() + 5
        while True:
            try:
                temporary.replace(path)
                break
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)


def read_bytes(path):
    deadline = time.monotonic() + 5
    while True:
        time_budget()
        try:
            result = path.read_bytes()
            time_budget()
            return result
        except PermissionError:
            time_budget()
            if time.monotonic() >= deadline:
                raise
            time.sleep(time_budget(min(0.05, max(0, deadline - time.monotonic()))))


def read_json(path):
    # json accepts UTF-8 and BOM-marked UTF-16 written by either PowerShell
    # edition, without using Windows' active ANSI code page.
    result = json.loads(read_bytes(path))
    time_budget()
    return result


def launch_mode():
    path = LAB / "launch.json"
    if not path.exists():
        return "full"
    settings = read_json(path)
    if not isinstance(settings, dict) or settings.get("version") != 1 or settings.get("mode") not in MODES:
        raise RuntimeError(f"Invalid launch settings: {path}")
    return settings["mode"]


def lifecycle_data():
    path = LAB / "lifecycle.json"
    if not path.exists():
        return None
    record = read_json(path)
    phases = ("starting", "running", "stopping", "stopped", "failed", "interrupted")
    if not isinstance(record, dict) or record.get("version") != 1 or record.get("phase") not in phases:
        raise RuntimeError(f"Invalid lifecycle state: {path}")
    result = dict(record)
    if record["phase"] in ("starting", "stopping"):
        owner = record.get("owner", {})
        if not valid_process_record(owner, legacy=False):
            raise RuntimeError(f"Invalid lifecycle owner: {path}")
        identity = process_identity(owner["pid"]) if owner.get("pid") else None
        result["owner_alive"] = bool(identity and identity == {key: owner.get(key) for key in ("exe", "created")})
        if not result["owner_alive"]:
            result["phase"] = "interrupted"
            result["error"] = "Launcher exited before confirming completion; retry start or stop this instance"
    return result


def lifecycle_stage(stage, **details):
    context = _operation.get()
    if context is None:
        return
    context["record"].update(stage=stage, updated_at=time.time(), **details)
    write_json(context["path"], context["record"])
    context["published"] = True


@contextmanager
def managed_operation(action):
    """Both CLI and library callers serialize one world's complete lifecycle."""
    with file_lock(LAB / ".operation.lock"):
        identity = process_identity(os.getpid())
        if identity is None:
            raise RuntimeError("Cannot identify this launcher process")
        context = {"path": LAB / "lifecycle.json", "published": False,
                   "record": {"version": 1, "operation_id": uuid.uuid4().hex, "action": action,
                              "phase": "starting" if action == "start" else "stopping",
                              "owner": {"pid": os.getpid(), **identity}, "started_at": time.time()}}
        token = _operation.set(context)
        try:
            yield
        except BaseException as error:
            # Validation rejections leave a running world's previous state intact.
            if context["published"]:
                context["record"].update(phase="interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
                                          error=str(error) or type(error).__name__, error_type=type(error).__name__,
                                          updated_at=time.time(), finished_at=time.time())
                try:
                    write_json(context["path"], context["record"])
                except OSError as publish_error:
                    print(f"Could not publish lifecycle failure: {publish_error}", file=sys.stderr)
            raise
        else:
            context["record"].update(phase="running" if action == "start" else "stopped",
                                      stage="ready" if action == "start" else "stopped",
                                      updated_at=time.time(), finished_at=time.time())
            write_json(context["path"], context["record"])
        finally:
            _operation.reset(token)


def expected_services(mode=None):
    clients, viewer = MODES[mode or launch_mode()]
    return ("mysql", "auth", "world", "soap") + (("clients",) if clients else ()) + (("viewer",) if viewer else ())


def hidden_process_options():
    options = {"stdin": subprocess.DEVNULL, "close_fds": True,
               "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    if os.name == "nt":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 0  # SW_HIDE; also suppress GUI helpers.
        options["startupinfo"] = startup
    return options


@contextmanager
def file_lock(path, timeout=0):
    """OS releases this lock if a launcher dies; never steal a live operation."""
    import msvcrt
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        # Windows byte-range locks work beyond EOF. Writing a sentinel first
        # races another process which has already locked the newly created file.
        handle.seek(0)
        deadline = time.monotonic() + timeout
        while True:
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"Another launcher is working on {path.parent}; retry when it finishes") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def read_manifest(path):
    manifest = read_json(path)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("ports"), dict):
        raise RuntimeError(f"Invalid instance manifest: {path}")
    ports = manifest.get("ports", {})
    if (manifest.get("version") != 1 or manifest.get("name") != path.parent.name
            or set(ports) != set(DEFAULT_PORTS)
            or any(type(p) is not int or not 1024 <= p <= 65535 for p in ports.values())
            or len(set(ports.values())) != len(ports)
            or set(ports.values()) & set(DEFAULT_PORTS.values())):
        raise RuntimeError(f"Invalid instance manifest: {path}")
    instance_name(manifest["name"])
    return manifest


def port_available(port):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def select_instance(name="default", create=False):
    """Select once per command, before any services or helper scripts run."""
    global INSTANCE, LAB, SERVER, LOGS, RECORD, SIM_CLOCK, PORTS
    name = instance_name(name)
    directory = DEFAULT_LAB if name == "default" else INSTANCES / name

    def validate_directory():
        # Windows resolves missing ancestors differently while another process
        # creates them. Validate after the registry lock creates the parent.
        parent = INSTANCES.resolve(strict=True)
        if directory.resolve().parent != parent:
            raise RuntimeError(f"Instance directory leaves the local instances folder: {directory}")

    ports = DEFAULT_PORTS.copy()
    if name != "default":
        path = directory / "instance.json"
        if not path.exists():
            if not create:
                raise RuntimeError(f"Unknown instance {name!r}; create it with start --instance {name}")
            with file_lock(INSTANCES / ".registry.lock", timeout=10):
                validate_directory()
                if not path.exists():
                    reserved = set(DEFAULT_PORTS.values())
                    for existing in INSTANCES.glob("*/instance.json"):
                        reserved.update(read_manifest(existing)["ports"].values())
                    for base in range(20000, 48000, len(DEFAULT_PORTS)):
                        candidates = dict(zip(DEFAULT_PORTS, range(base, base + len(DEFAULT_PORTS))))
                        if not reserved.intersection(candidates.values()) and all(port_available(p) for p in candidates.values()):
                            write_json(path, {"version": 1, "name": name, "ports": candidates})
                            break
                    else:
                        raise RuntimeError("No free local port block is available")
        else:
            validate_directory()
        ports = read_manifest(path)["ports"]
    INSTANCE, LAB, PORTS = name, directory, ports
    SERVER, LOGS = LAB / "server", LAB / "logs"
    RECORD, SIM_CLOCK = LAB / "processes.json", LAB / "simulation/clock.state"


def environment(simulation=None):
    env = os.environ.copy()
    env.pop("LEEROY_SIM_SPEED", None)
    env.pop("LEEROY_SIM_CLOCK", None)
    env["LEEROY_DB_ADDR"] = f"127.0.0.1:{PORTS['mysql']}"
    env["LEEROY_DATA"] = str(ROOT / "data")
    if simulation is not None:
        env["LEEROY_SIM_SPEED"] = str(simulation)
        env["LEEROY_SIM_CLOCK"] = str(SIM_CLOCK)
    env["PATH"] = str(MYSQL / "bin") + os.pathsep + str(SSL / "bin") + os.pathsep + env.get("PATH", "")
    env["OPENSSL_MODULES"] = str(SSL / "lib/ossl-modules")
    env["OPENSSL_CONF"] = str(TOOLS / "openssl/ssl/openssl.cnf")
    return env


def simulation_speed(value):
    try:
        speed = float(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("speed must be a number from 0.1 to 10") from None
    if not math.isfinite(speed) or not 0.1 <= speed <= 10:
        raise argparse.ArgumentTypeError("speed must be a number from 0.1 to 10")
    return speed


def clock_state():
    try:
        raw = read_bytes(SIM_CLOCK)
    except FileNotFoundError:
        return None
    try:
        fields = raw.decode("ascii").split()
        if len(fields) != 4 or fields[0] != "LEEROY_SIM_CLOCK_V1":
            raise ValueError("invalid clock format")
        speed = simulation_speed(fields[1])
        if not all(re.fullmatch(r"\+?[0-9]+", value) for value in fields[2:]):
            raise ValueError("invalid clock timestamps")
        wall, game = int(fields[2]), int(fields[3])
        if not 0 < wall <= MAX_CLOCK_EPOCH_NS or not 0 < game <= MAX_CLOCK_EPOCH_NS:
            raise ValueError("clock timestamp outside supported range")
    except (ValueError, argparse.ArgumentTypeError) as error:
        raise RuntimeError(f"Invalid simulation clock: {SIM_CLOCK}") from error
    return {"speed": speed, "wall_ns": wall, "game_ns": game}


def runtime_binary(name):
    """A fresh build can be staged beside executables used by running worlds."""
    directory = BINARIES if name == "worldserver" else ROOT / "bin"
    candidates = [directory / f"{name}.exe", directory / f"{name}-simulation.exe"]
    if name == "worldserver":
        candidates.extend(sorted((DEFAULT_LAB / "server-builds").glob("*/worldserver.exe")))
    else:
        from windows_build import staged_tool
        staged = staged_tool(name, ROOT, DEFAULT_LAB)
        if staged is not None:
            candidates.insert(0, staged)
    available = [path for path in candidates if path.is_file()]
    return max(available, key=lambda path: path.stat().st_mtime_ns) if available else candidates[0]


def check_simulation_start(speed, clients=True):
    if listening(PORTS["world"]):
        state = clock_state()
        current = state["speed"] if state else 1.0
        if current != speed:
            raise RuntimeError(f"World is already running at {current:g}x. Run stop, then start --speed {speed:g}.")
        if state is None:
            raise RuntimeError("Running world has no simulation clock; run stop, then start to use the new clock.")
    if listening(PORTS["clients"]) and records().get("clients", {}).get("simulation_speed") != speed:
        raise RuntimeError("Existing clients were started with another clock; run stop, then start at the desired speed.")
    binary = runtime_binary("worldserver")
    if not binary.exists():
        raise RuntimeError(f"Missing native server: {binary}. Finish the native server build first.")
    with binary.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        if data.find(b"LEEROY_SIM_SPEED") < 0:
            raise RuntimeError("Rebuild the worldserver after running python server/prepare.py to enable simulation speed.")
    if clients:
        with runtime_binary("azsdk").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
            if data.find(b"LEEROY_SIM_CLOCK") < 0:
                raise RuntimeError("Rebuild azsdk from this checkout to enable the shared simulation clock.")
    clock_state()


def run(args, **kwargs):
    kwargs.setdefault("env", environment())
    if _json_output.get() and not kwargs.get("capture_output"):
        kwargs.setdefault("stdout", sys.stderr)
    for option, value in hidden_process_options().items():
        if option != "stdin" or "input" not in kwargs:
            kwargs.setdefault(option, value)
    kwargs.setdefault("timeout", 120)
    return subprocess.run([str(a) for a in args], cwd=ROOT, check=True, **kwargs)


def sql(query, password="password", timeout=120):
    env = environment()
    env["MYSQL_PWD"] = password
    result = run(
        [MYSQL / "bin/mysql.exe", "--no-defaults", "--host=127.0.0.1", "--protocol=tcp",
         f"--port={PORTS['mysql']}", "--connect-timeout=5", "--user=root", "--batch", "--raw", "--skip-column-names"],
        input=query, text=True, capture_output=True, env=env, timeout=timeout,
    )
    return result.stdout.strip()


def local_http(method, port, path, *, body=None, headers=None, timeout=40, max_bytes=None, complete=None):
    """A loopback request with one deadline across connect, headers and body.

    Closing this request's own socket also bounds a peer that keeps sending
    partial header/body bytes often enough to avoid a socket inactivity timeout.
    """
    timeout = float(timeout)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("HTTP timeout must be positive and finite")
    with deadline_scope(time.monotonic() + timeout):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=time_budget())
        response = None
        watchdog = None
        expired = threading.Event()
        try:
            connection.connect()
            transport = connection.sock

            watchdog = request_deadlines.watch(transport, _deadline.get(), expired)
            transport.settimeout(time_budget())
            connection.request(method, path, body=body, headers=headers or {})
            transport.settimeout(time_budget())
            response = connection.getresponse()
            result = bytearray()
            while not response.isclosed():
                transport.settimeout(time_budget())
                length = 65536 if max_bytes is None else min(65536, max_bytes - len(result) + 1)
                chunk = response.read1(length)
                time_budget()
                if expired.is_set():
                    raise TimeoutError("HTTP request deadline expired")
                if not chunk:
                    break
                result.extend(chunk)
                if max_bytes is not None and len(result) > max_bytes:
                    raise ValueError(f"HTTP response exceeded {max_bytes} bytes")
                if complete is not None and complete(result):
                    break
            time_budget()
            return response.status, bytes(result)
        except (OSError, http.client.HTTPException) as error:
            if expired.is_set():
                raise TimeoutError("HTTP request deadline expired") from error
            if isinstance(error, http.client.HTTPException):
                raise RuntimeError(f"Invalid local HTTP response: {error}") from error
            raise
        finally:
            if watchdog is not None:
                watchdog.cancel()
            if response is not None:
                response.close()
            connection.close()


def rpc(method, params=None, timeout=40):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params or {}}).encode()
    status, response = local_http("POST", PORTS['clients'], "/rpc", body=body,
                                  headers={"Content-Type": "application/json"}, timeout=timeout)
    if status != 200:
        raise RuntimeError(f"SDK returned HTTP {status}")
    data = json.loads(response)
    if not isinstance(data, dict) or not ("error" in data or "result" in data):
        raise RuntimeError("Invalid SDK JSON-RPC reply")
    if "error" in data:
        raise RuntimeError(data["error"])
    return data["result"]


def evaluate(char, code, timeout=40):
    return rpc("script.eval", {"char": char, "code": code}, timeout=timeout)


def state_stream(path, since_ms=0):
    """A recent character state proves recording works; API probes do not."""
    with path.open("rb") as handle:
        size = handle.seek(0, os.SEEK_END)
        handle.seek(max(0, size - 65536))
        lines = handle.read().splitlines()
    for line in reversed(lines):
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or event.get("type") != "state":
                continue
            timestamp = event["t"]
            age = time.time() * 1000 - timestamp
        except (ValueError, KeyError, TypeError):
            continue
        if timestamp < since_ms:
            raise RuntimeError(f"State sample predates the current client: {path}")
        if not -5000 <= age <= 30000:
            raise RuntimeError(f"Event stream is stale: {path} (last record {age / 1000:.1f}s ago)")
        return {"path": str(path), "bytes": size, "last_type": "state", "last_timestamp": timestamp}
    raise RuntimeError(f"No complete state records in {path}")


def probe_timeout(deadline=None):
    return time_budget(2, deadline)


def client_readiness(deadline=None):
    with deadline_scope(deadline):
        return _client_readiness(deadline)


def _client_readiness(deadline=None):
    result = {"ready": False, "sessions": [], "characters": {}}
    try:
        sessions = rpc("sessions.list", timeout=probe_timeout(deadline))
        result["sessions"] = sessions
        if len(sessions) != len(CHARACTERS) or {s.get("char") for s in sessions} != set(CHARACTERS) or any(s.get("status") != "in_world" for s in sessions):
            return result
        since = records().get("clients", {}).get("started", time.time()) * 1000
        for name in CHARACTERS:
            reply = evaluate(name, "return me.name()", timeout=probe_timeout(deadline))
            if reply.get("script_errors") or reply.get("result") != name:
                raise RuntimeError(f"{name}: script engine is not ready: {reply}")
            result["characters"][name] = state_stream(LAB / "events" / f"{name}.events.jsonl", since_ms=since)
        result["ready"] = True
    except (OSError, RuntimeError, ValueError) as error:
        result["error"] = str(error)
    return result


def viewer_readiness(deadline=None):
    result = {"ready": False}
    try:
        complete = lambda body: all(name.encode() in body for name in CHARACTERS)
        status, body = local_http("GET", PORTS['viewer'], "/", timeout=probe_timeout(deadline),
                                  max_bytes=2 * 1024 * 1024, complete=complete)
        if status != 200 or not complete(body):
            raise RuntimeError("Viewer has not served both characters successfully")
        result["ready"] = True
    except (OSError, RuntimeError, ValueError) as error:
        result["error"] = str(error)
    return result


def wait_for_ready(timeout=120):
    timeout = float(timeout)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Readiness timeout must be a positive finite number")
    deadline = time.monotonic() + timeout
    last = {}
    try:
        with deadline_scope(deadline):
            while True:
                time_budget()
                last = status_data(include_sessions=False)
                time_budget()
                phase = last["state"]
                if phase in ("failed", "interrupted", "crashed", "port conflict/unmanaged"):
                    lifecycle = last.get("lifecycle") or {}
                    raise RuntimeError(f"{INSTANCE} is {phase} at {lifecycle.get('stage', 'unknown stage')}: {lifecycle.get('error', 'inspect status')}")
                if phase == "running":
                    clients, viewer = MODES[last["mode"]]
                    last["readiness"] = {}
                    if clients:
                        last["readiness"]["clients"] = client_readiness(deadline)
                    if viewer:
                        last["readiness"]["viewer"] = viewer_readiness(deadline)
                    time_budget()
                    if all(value["ready"] for value in last["readiness"].values()):
                        return last
                time.sleep(time_budget(0.25))
    except (OSError, RuntimeError, ValueError) as error:
        if isinstance(error, TimeoutError):
            error = TimeoutError(f"{INSTANCE} did not become ready within {timeout:g}s; last state: {last.get('state', 'unavailable')}; readiness: {last.get('readiness', {})}")
        # JSON errors use this snapshot instead of starting fresh I/O after expiry.
        error.status = last
        raise error


def listening(port):
    return listener_pid(port) is not None


def wait_port(port, seconds=900, service=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if service and not owned(service):
            raise RuntimeError(f"{INSTANCE}/{service} exited before becoming ready; inspect {LOGS}")
        pid = listener_pid(port)
        if pid is not None and (not service or pid == records()[service]["pid"]):
            return
        time.sleep(1)
    raise TimeoutError(f"Port {port} did not become ready; inspect {LOGS}")


def valid_process_record(record, legacy=True):
    if not isinstance(record, dict) or type(record.get("pid")) is not int or not 0 < record["pid"] <= 0xFFFFFFFF:
        return False
    if not isinstance(record.get("exe"), str) or not Path(record["exe"]).is_absolute():
        return False
    if "created" in record:
        return type(record["created"]) is int and record["created"] > 0
    started = record.get("started")
    return legacy and type(started) in (int, float) and math.isfinite(started) and started > 0


def records():
    result = read_json(RECORD) if RECORD.exists() else {}
    if not isinstance(result, dict) or any(not isinstance(name, str) or not name or not valid_process_record(value)
                                          for name, value in result.items()):
        raise RuntimeError(f"Invalid process records: {RECORD}")
    return result


def process_image(pid):
    identity = process_identity(pid)
    return Path(identity["exe"]) if identity else None


def process_identity(pid, *, handle=None):
    """Validate an owned PID before ever terminating it (PIDs can be reused)."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                                ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
    class FileTime(ctypes.Structure):
        _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]
    kernel.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(FileTime)] * 4
    owns_handle = handle is None
    if owns_handle:
        handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        size = ctypes.c_ulong(32768)
        name = ctypes.create_unicode_buffer(size.value)
        times = [FileTime() for _ in range(4)]
        if (kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size))
                and kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times))):
            return {"exe": str(Path(name.value).resolve()), "created": (times[0].high << 32) | times[0].low}
    finally:
        if owns_handle:
            kernel.CloseHandle(handle)
    return None


def record_matches_identity(record, identity):
    if not valid_process_record(record):
        return False
    if not identity or Path(identity["exe"]) != Path(record["exe"]).resolve():
        return False
    if "created" in record:
        return identity["created"] == record["created"]
    # Migrate original launcher records without trusting an executable path alone.
    created_seconds = identity["created"] / 10_000_000 - 11_644_473_600
    return abs(created_seconds - record.get("started", 0)) < 2


def record_owned(record):
    return bool(valid_process_record(record) and record_matches_identity(record, process_identity(record["pid"])))


def owned(name, snapshot=None):
    return record_owned((records() if snapshot is None else snapshot).get(name))


def headless_state():
    """Inspect only this instance's owned processes; never change desktop state."""
    rec = records()
    pids = {record["pid"]: name for name, record in rec.items() if owned(name, rec)}
    windows = []
    user = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t)
    user.EnumWindows.argtypes = [callback_type, ctypes.c_ssize_t]
    user.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    user.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]

    @callback_type
    def inspect(handle, _):
        pid = ctypes.c_uint32()
        user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        if pid.value in pids and user.IsWindowVisible(handle):
            title = ctypes.create_unicode_buffer(512)
            user.GetWindowTextW(handle, title, len(title))
            windows.append({"service": pids[pid.value], "pid": pid.value, "title": title.value})
        return 1

    if not user.EnumWindows(inspect, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return {"owned_processes": len(pids), "visible_windows": windows}


def listeners():
    """Read Windows' IPv4 listener table without contacting an unknown service."""
    class Row(ctypes.Structure):
        _fields_ = [(key, ctypes.c_uint32) for key in ("state", "local_address", "local_port", "remote_address", "remote_port", "pid")]
    table = ctypes.WinDLL("iphlpapi", use_last_error=True).GetExtendedTcpTable
    table.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_bool,
                      ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
    size = ctypes.c_uint32()
    table(None, ctypes.byref(size), False, socket.AF_INET, 3, 0)  # TCP_TABLE_OWNER_PID_LISTENER
    for _ in range(3):
        buffer = ctypes.create_string_buffer(size.value)
        result = table(buffer, ctypes.byref(size), False, socket.AF_INET, 3, 0)
        if result == 122:  # table grew between reads
            continue
        if result:
            raise ctypes.WinError(result)
        count = ctypes.c_uint32.from_buffer(buffer).value
        result = {}
        for i in range(count):
            row = Row.from_buffer(buffer, 4 + i * ctypes.sizeof(Row))
            if row.local_address in (0, 0x0100007F):
                result[socket.ntohs(row.local_port & 0xFFFF)] = row.pid
        return result
    raise RuntimeError("Windows listener table kept changing; retry the command")


def listener_pid(port):
    return listeners().get(port)


def preflight_ports():
    snapshot = listeners()
    rec = records()
    for name, port in PORTS.items():
        service = "world" if name == "soap" else name
        pid = snapshot.get(port)
        if pid is not None and (not owned(service, rec) or rec[service]["pid"] != pid):
            raise RuntimeError(f"{INSTANCE}: port {port} ({name}) belongs to unowned PID {pid}; leaving it untouched")


def migrate_default_records():
    if INSTANCE == "default":
        with file_lock(LAB / ".processes.lock", timeout=15):
            _migrate_default_records()


def _migrate_default_records():
    """Recognize the original manually launched lab by exact exe + runtime path.

    Named instances never adopt anything. This one-time compatibility bridge is
    only used by an explicit start/stop of the original local installation.
    """
    if INSTANCE != "default":
        return
    expected = {
        "mysql": (MYSQL / "bin/mysqld.exe", LAB / "mysql-data"),
        "auth": (BINARIES / "authserver.exe", SERVER / "authserver.conf"),
        "world": (BINARIES / "worldserver.exe", SERVER / "worldserver.conf"),
        "clients": (ROOT / "bin/azsdk.exe", LAB / "azsdk.json"),
        "viewer": (ROOT / "bin/azview.exe", LAB / f"events/{CHARACTERS[0]}.events.jsonl"),
    }
    rec = records()
    changed = False
    for service, (executable, marker) in expected.items():
        pid = listener_pid(PORTS[service])
        if pid is None or owned(service):
            continue
        identity = process_identity(pid)
        if not identity or Path(identity["exe"]) != executable.resolve():
            continue
        query = f"(Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}').CommandLine | ConvertTo-Json -Compress"
        output = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query], capture_output=True, text=True, timeout=15)
        command = json.loads(output.stdout).replace("\\", "/").casefold()
        if not re.search(re.escape(marker.resolve().as_posix().casefold()) + r'(?=["\s]|$)', command):
            continue
        rec[service] = {**identity, "pid": pid, "started": time.time(), "migrated": True}
        changed = True
    if changed:
        write_json(RECORD, rec)


def spawn(name, args, cwd=ROOT, simulation=None):
    # Scenario daemons and the realm launcher share this ledger, even though
    # their outer operations can originate in different Python processes.
    with file_lock(LAB / ".processes.lock", timeout=15):
        return _spawn_locked(name, args, cwd, simulation)


def _spawn_locked(name, args, cwd, simulation):
    LOGS.mkdir(parents=True, exist_ok=True)
    rec = records()
    old = rec.get(name)
    if owned(name):
        print(f"{name}: already running (PID {old['pid']})", flush=True)
        return
    port = PORTS.get(name)
    if port and listener_pid(port) is not None:
        raise RuntimeError(f"Port {port} is occupied; refusing to start {INSTANCE}/{name}")
    env = environment(simulation)
    with (LOGS / f"{name}.stdout.log").open("ab") as out, \
         (LOGS / f"{name}.stderr.log").open("ab") as err:
        proc = subprocess.Popen([str(a) for a in args], cwd=cwd, env=env,
                                stdout=out, stderr=err, **hidden_process_options())
    identity = process_identity(proc.pid)
    if not identity:
        raise RuntimeError(f"{INSTANCE}/{name} exited at startup; inspect {LOGS}")
    rec[name] = {**identity, "pid": proc.pid,
                 "started": time.time()}
    if simulation is not None:
        rec[name]["simulation_speed"] = simulation
    write_json(RECORD, rec)
    print(f"{name}: started (PID {proc.pid})", flush=True)


def configure():
    """Use upstream config defaults and a few local, loopback-only overrides."""
    SERVER.mkdir(parents=True, exist_ok=True)
    def copy_runtime(source):
        destination = BINARIES / source.name
        if not destination.exists() or not filecmp.cmp(source, destination, shallow=False):
            shutil.copy2(source, destination)
    with file_lock(DEFAULT_LAB / ".runtime.lock", timeout=10):
        # Select one source per DLL so the OpenSSL libraries match their provider,
        # and repeated starts do not replace a library loaded by another world.
        runtime = {}
        for source in (MYSQL / "bin", SSL / "bin"):
            for dll in source.glob("*.dll"):
                runtime[dll.name.lower()] = dll
        for dll in runtime.values():
            copy_runtime(dll)
        copy_runtime(SSL / "lib/ossl-modules/legacy.dll")
        copy_runtime(MYSQL / "lib/libmysql.dll")
    source = ROOT / "server/azerothcore/src/server/apps"
    common = {"BindIP": '"127.0.0.1"', "LogsDir": f'"{LOGS.as_posix()}"',
              "SourceDirectory": f'"{(ROOT / "server/azerothcore").as_posix()}"',
              "MySQLExecutable": f'"{(MYSQL / "bin/mysql.exe").as_posix()}"',
              "LoginDatabaseInfo": f'"127.0.0.1;{PORTS["mysql"]};acore;acore;acore_auth"'}
    world = {**common, "DataDir": f'"{(ROOT / "data").as_posix()}"',
             "Console.Enable": "0", "Warden.Enabled": "0", "PlayerSaveInterval": "15000",
             "SOAP.Enabled": "1", "SOAP.IP": '"127.0.0.1"', "SOAP.Port": str(PORTS["soap"]),
             "WorldServerPort": str(PORTS["world"]),
             "WorldDatabaseInfo": f'"127.0.0.1;{PORTS["mysql"]};acore;acore;acore_world"',
             "CharacterDatabaseInfo": f'"127.0.0.1;{PORTS["mysql"]};acore;acore;acore_characters"'}
    auth = {**common, "RealmServerPort": str(PORTS["auth"])}
    for app, settings in (("authserver", auth), ("worldserver", world)):
        text = (source / app / f"{app}.conf.dist").read_text(encoding="utf-8")
        for key, value in settings.items():
            pattern = rf"^{re.escape(key)}\s*=.*$"
            text, count = re.subn(pattern, f"{key} = {value}", text, flags=re.MULTILINE)
            if count == 0:
                raise RuntimeError(f"Upstream config no longer contains {key}")
        (SERVER / f"{app}.conf").write_text(text, encoding="utf-8")


def initialize_mysql():
    data = LAB / "mysql-data"
    if (data / "mysql").exists():
        return
    if INSTANCE == "default":
        raise RuntimeError(f"Original database is missing: {data}; refusing to initialize it automatically")
    if data.exists() and any(data.iterdir()):
        raise RuntimeError(f"Incomplete MySQL initialization in {data}; inspect {LOGS} before recovery")
    LOGS.mkdir(parents=True, exist_ok=True)
    print(f"{INSTANCE}: initializing a fresh database (no player data is copied)", flush=True)
    with (LOGS / "mysql-initialize.log").open("ab") as output:
        run([MYSQL / "bin/mysqld.exe", "--no-defaults", "--initialize-insecure", "--console",
             f"--basedir={MYSQL.as_posix()}", f"--datadir={data.as_posix()}", "--performance-schema=OFF"],
            stdout=output, stderr=subprocess.STDOUT, timeout=180)


def provision_mysql():
    """Only a newly owned instance can have its initial empty root password set."""
    if INSTANCE == "default" or (LAB / "database-ready.json").exists():
        sql("SELECT 1;")
        return
    try:
        sql("SELECT 1;")
    except subprocess.CalledProcessError:
        sql("ALTER USER 'root'@'localhost' IDENTIFIED BY 'password';", password="")
    sql(f"SOURCE {(ROOT / 'server/azerothcore/data/sql/create/create_mysql.sql').as_posix()};")
    bootstrap_db()
    write_json(LAB / "database-ready.json", {"version": 1, "initialized_at": time.time()})


def bootstrap_db():
    """Import upstream SQL only into completely empty, dedicated databases."""
    env = environment()
    env["MYSQL_PWD"] = "password"
    for kind in ("auth", "characters", "world"):
        database = f"acore_{kind}"
        count = sql(f"SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='{database}';")
        incomplete = LAB / f"bootstrap-{kind}.pending"
        if count != "0" and not incomplete.exists():
            print(f"{database}: already contains {count} tables; preserving it", flush=True)
            continue
        files = sorted((ROOT / f"server/azerothcore/data/sql/base/db_{kind}").glob("*.sql"))
        if not files:
            raise RuntimeError(f"Missing upstream SQL for {database}")
        print(f"Importing {len(files)} upstream SQL files into {database}...", flush=True)
        incomplete.write_text("Base SQL import has not completed; retry before the world's first start.\n")
        commands = "\n".join(f"SOURCE {path.as_posix()};" for path in files)
        with (LOGS / f"bootstrap-{kind}.log").open("w") as log:
            run([MYSQL / "bin/mysql.exe", "--no-defaults", "--host=127.0.0.1", "--protocol=tcp",
                 f"--port={PORTS['mysql']}", "--user=root", "--default-character-set=utf8mb4", "--max-allowed-packet=128M", database],
                input=commands, text=True, env=env, stdout=log, stderr=log, timeout=900)
        incomplete.unlink()
        print(f"{database}: imported", flush=True)


def start(speed=None, mode=None):
    with managed_operation("start"):
        if speed is None:
            state = clock_state()
            speed = simulation_speed(os.getenv("LEEROY_SIM_SPEED", str(state["speed"] if state else 1)))
        speed = simulation_speed(speed)
        _start(speed, mode=mode)
    status()
    selected = launch_mode()
    if selected == "server":
        print(f"Server ({INSTANCE}, {speed:g}x): 127.0.0.1:{PORTS['world']} (server mode)", flush=True)
    elif selected == "full":
        print(f"Viewer ({INSTANCE}, {speed:g}x): http://127.0.0.1:{PORTS['viewer']}/", flush=True)
        print(f"Command center: http://127.0.0.1:{PORTS['viewer']}/command", flush=True)
    else:
        print(f"Headless clients ({INSTANCE}, {speed:g}x): http://127.0.0.1:{PORTS['clients']}/rpc", flush=True)


def _start(speed, mode=None):
    speed = simulation_speed(speed)
    previous_mode = launch_mode()
    mode = mode or previous_mode
    if mode not in MODES:
        raise ValueError(f"Unknown launch mode: {mode}")
    want_clients, want_viewer = MODES[mode]
    if mode != previous_mode and any(owned(name) for name in records()):
        raise RuntimeError(f"World is running in {previous_mode} mode; stop it before changing to {mode}")
    check_simulation_start(speed, clients=want_clients)
    migrate_default_records()
    preflight_ports()
    lifecycle_stage("configuration")
    write_json(LAB / "launch.json", {"version": 1, "mode": mode})
    configure()
    lifecycle_stage("database_initialization")
    initialize_mysql()
    lifecycle_stage("database")
    if not listening(PORTS["mysql"]):
        spawn("mysql", [MYSQL / "bin/mysqld.exe", "--no-defaults", "--no-monitor", "--console",
                        f"--basedir={MYSQL.as_posix()}",
                        f"--datadir={(LAB / 'mysql-data').as_posix()}",
                        "--bind-address=127.0.0.1", f"--port={PORTS['mysql']}", "--mysqlx=0", "--skip-log-bin",
                        "--innodb-buffer-pool-size=134217728", "--performance-schema=OFF"])
        wait_port(PORTS["mysql"], 60, "mysql")
    provision_mysql()
    sql(f"UPDATE acore_auth.realmlist SET address='127.0.0.1',localAddress='127.0.0.1',port={PORTS['world']} WHERE id=1;")
    for user, gm in (("leeroywar", 0), ("leeroymage", 0), ("leeroyadmin", 3)):
        if not sql(f"SELECT id FROM acore_auth.account WHERE username='{user.upper()}';"):
            run([runtime_binary("azaccount"), "-user", user, "-password", user, "-gm", str(gm)])
    lifecycle_stage("authentication")
    if not listening(PORTS["auth"]):
        spawn("auth", [BINARIES / "authserver.exe", "-c", SERVER / "authserver.conf"], SERVER)
        wait_port(PORTS["auth"], service="auth")
    lifecycle_stage("world")
    if not listening(PORTS["world"]):
        if owned("clients"):
            terminate_owned("clients")
        spawn("world", [runtime_binary("worldserver"), "-c", SERVER / "worldserver.conf"], SERVER, simulation=speed)
        wait_port(PORTS["world"], service="world")
    state = clock_state()
    if not state or state["speed"] != speed:
        raise RuntimeError(f"{INSTANCE}: world did not publish its {speed:g}x clock; inspect {LOGS}")
    if want_viewer and INSTANCE != "default" and not (LAB / "world-data-ready.json").exists():
        lifecycle_stage("world_lookups")
        run([runtime_binary("azworld"), "setup"], timeout=300)
        write_json(LAB / "world-data-ready.json", {"version": 1})
    if INSTANCE != "default":
        # azworld setup grants its generated schema; viewers also query stock NPCs.
        sql("CREATE USER IF NOT EXISTS 'worldreader'@'%' IDENTIFIED BY 'worldreader'; "
            "GRANT SELECT ON acore_world.* TO 'worldreader'@'%'; "
            "GRANT SELECT ON wowbench.* TO 'worldreader'@'%';")
    if not want_clients:
        return
    lifecycle_stage("clients")
    if not listening(PORTS["clients"]):
        config = {"auth_server": f"127.0.0.1:{PORTS['auth']}", "data_dir": str(ROOT / "data"),
                  "listen": f"127.0.0.1:{PORTS['clients']}", "characters": [
                      {"name": CHARACTERS[0], "account": "leeroywar", "password": "leeroywar", "race": 1, "class": 1},
                      {"name": CHARACTERS[1], "account": "leeroymage", "password": "leeroymage", "race": 1, "class": 8},
                  ]}
        config_path = LAB / "azsdk.json"
        write_json(config_path, config)
        spawn("clients", [runtime_binary("azsdk"), "-config", config_path,
                          "-events", LAB / "events"], simulation=speed)
        wait_port(PORTS["clients"], 30, "clients")
    end = time.monotonic() + 120
    while time.monotonic() < end:
        readiness = client_readiness(end)
        lifecycle_stage("client_readiness", readiness=readiness)
        if readiness["ready"]:
            break
        time.sleep(1)
    else:
        raise RuntimeError(f"Clients did not become ready: {readiness}; inspect {LOGS}")
    if want_viewer and not listening(PORTS["viewer"]):
        lifecycle_stage("viewer")
        spawn("viewer", [runtime_binary("azview"), "live",
                         *(LAB / f"events/{c}.events.jsonl" for c in CHARACTERS),
                         "--host", "127.0.0.1", "--port", str(PORTS["viewer"]), "--data", ROOT / "data",
                         "--rpc", f"http://127.0.0.1:{PORTS['clients']}/rpc", "--screenshots", LAB / "screenshots",
                         "--command-log", LAB / "command-history.jsonl"])
        wait_port(PORTS["viewer"], 30, "viewer")
    if want_viewer:
        end = time.monotonic() + 30
        while time.monotonic() < end:
            readiness = viewer_readiness(end)
            lifecycle_stage("viewer_readiness", readiness=readiness)
            if readiness["ready"]:
                break
            if not owned("viewer"):
                raise RuntimeError(f"Viewer exited before becoming ready; inspect {LOGS}")
            time.sleep(0.25)
        else:
            raise RuntimeError(f"Viewer did not become ready: {readiness}; inspect {LOGS}")


def status_data(include_sessions=True, listener_snapshot=None):
    rec = records()
    snapshot = listeners() if listener_snapshot is None else listener_snapshot
    mode = launch_mode()
    expected = expected_services(mode)
    identities = {name: owned(name, rec) for name in rec}
    services = {}
    for name, port in PORTS.items():
        service = "world" if name == "soap" else name
        pid = rec.get(service, {}).get("pid")
        listener = snapshot.get(port)
        services[name] = {"port": port, "owned": identities.get(service, False),
                          "listening": listener is not None, "listener_pid": listener,
                          "pid": pid, "expected": name in expected,
                          "ready": identities.get(service, False) and listener == pid and listener is not None}
    state = "stopped"
    if any(s["owned"] for s in services.values()):
        state = "running" if all(services[name]["ready"] for name in expected) else "starting/partial"
    if any(s["listening"] and not s["ready"] for s in services.values()):
        state = "port conflict/unmanaged"
    lifecycle = lifecycle_data()
    if lifecycle and state != "port conflict/unmanaged":
        phase = lifecycle["phase"]
        if phase in ("starting", "stopping", "failed", "interrupted"):
            state = phase
        elif phase == "running" and state != "running":
            state = "degraded" if identities.get("world") else "crashed"
    clients = services["clients"]
    result = {"instance": INSTANCE, "directory": str(LAB), "mode": mode, "state": state, "services": services, "lifecycle": lifecycle,
              "ports": {str(s["port"]): s["listening"] for s in services.values()},
              "simulation": clock_state(), "sessions": [], "processes": rec,
              "viewer_url": f"http://127.0.0.1:{PORTS['viewer']}/",
              "rpc_url": f"http://127.0.0.1:{PORTS['clients']}/rpc"}
    if include_sessions and clients["ready"]:
        try:
            result["sessions"] = rpc("sessions.list", timeout=probe_timeout())
        except (OSError, RuntimeError, ValueError) as error:
            result["session_error"] = str(error)
    return result


def status():
    print(json.dumps(status_data(), indent=2))


def instance_listing():
    selected = INSTANCE
    result = []
    names = ["default"] + sorted(path.parent.name for path in INSTANCES.glob("*/instance.json"))
    snapshot = listeners()
    try:
        for name in names:
            try:
                select_instance(name)
                data = status_data(include_sessions=False, listener_snapshot=snapshot)
                result.append({"instance": name, "state": data["state"], "mode": data["mode"],
                               "speed": (data["simulation"] or {}).get("speed"),
                               "viewer_url": data["viewer_url"], "ports": PORTS.copy(), "directory": str(LAB)})
            except (OSError, RuntimeError, ValueError) as error:
                result.append({"instance": name, "error": str(error)})
    finally:
        select_instance(selected)
    return result


def list_instances():
    print(json.dumps(instance_listing(), indent=2))


def soap(command):
    envelope = ('<?xml version="1.0" encoding="UTF-8"?>'
                '<SOAP-ENV:Envelope xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/" '
                'xmlns:ns1="urn:AC"><SOAP-ENV:Body><ns1:executeCommand><command>'
                + command + '</command></ns1:executeCommand></SOAP-ENV:Body></SOAP-ENV:Envelope>')
    auth = base64.b64encode(b"leeroyadmin:leeroyadmin").decode()
    request = urllib.request.Request(f"http://127.0.0.1:{PORTS['soap']}/", envelope.encode(),
                                    {"Content-Type": "text/xml", "Authorization": f"Basic {auth}"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read().decode()


def terminate_owned(name):
    record = records().get(name)
    if not record or not record_owned(record):
        return
    record = dict(record)
    # Hold a handle to this exact process so PID reuse cannot change the target.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    handle = kernel.OpenProcess(0x101001, False, record["pid"])  # SYNCHRONIZE | TERMINATE | QUERY_LIMITED_INFORMATION
    if not handle:
        if record_owned(record):
            raise ctypes.WinError(ctypes.get_last_error())
        return
    try:
        if record_matches_identity(record, process_identity(record["pid"], handle=handle)):
            if not kernel.TerminateProcess(handle, 0):
                raise ctypes.WinError(ctypes.get_last_error())
            if kernel.WaitForSingleObject(handle, 10000) != 0:
                raise RuntimeError(f"{INSTANCE}/{name} did not exit")
    finally:
        kernel.CloseHandle(handle)


def stop():
    with managed_operation("stop"):
        migrate_default_records()
        # Block direct helper launches throughout saving and exit.
        with file_lock(LAB / ".processes.lock", timeout=15):
            _stop_locked()


def _stop_locked():
    preflight_ports()
    saved = False
    if owned("world") and listening(PORTS["soap"]) and listener_pid(PORTS["soap"]) == records()["world"]["pid"]:
        lifecycle_stage("saving_world")
        print(soap("server shutdown 2"))
        # The shutdown delay is game time; allow slow worlds and save completion.
        state = clock_state()
        end = time.monotonic() + 60 + 2 / (state["speed"] if state else 1)
        while owned("world") and time.monotonic() < end:
            time.sleep(0.25)
        if owned("world"):
            raise RuntimeError("World server has not shut down; preserving the database process.")
        saved = True
    elif owned("world"):
        raise RuntimeError("SOAP unavailable; refusing to interrupt a world that may need saving.")
    # Include scenario clients and probes recorded in this same instance.
    # Other worlds have different ledgers and are never considered here.
    lifecycle_stage("stopping_helpers")
    for name in records():
        if name not in ("mysql", "world"):
            terminate_owned(name)
    if owned("mysql"):
        lifecycle_stage("stopping_database")
        if listener_pid(PORTS["mysql"]) != records()["mysql"]["pid"]:
            raise RuntimeError("Owned MySQL is not ready for normal shutdown; leaving it running")
        env = environment()
        env["MYSQL_PWD"] = "password"
        run([MYSQL / "bin/mysqladmin.exe", "--no-defaults", "--host=127.0.0.1", "--protocol=tcp",
             f"--port={PORTS['mysql']}", "--user=root", "shutdown"], env=env)
        deadline = time.monotonic() + 30
        while owned("mysql") and time.monotonic() < deadline:
            time.sleep(0.25)
        if owned("mysql"):
            raise RuntimeError("MySQL has not finished its normal shutdown")
    print(f"Local world {INSTANCE!r}: {'saved and ' if saved else ''}services stopped.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("start", "status", "stop", "list", "wait", "configure", "bootstrap-db"))
    parser.add_argument("--instance", type=instance_name, default="default", help="named local world (default: original world)")
    parser.add_argument("--speed", type=simulation_speed, default=None,
                        help="game seconds per real second, from 0.1 to 10 (start only; default: saved speed, or 1)")
    parser.add_argument("--mode", choices=MODES, help="start mode: full, headless (no viewer), server (no clients); reuses the saved mode")
    parser.add_argument("--timeout", type=float, default=None, help="wait deadline in real seconds (default 120)")
    parser.add_argument("--json", action="store_true", help="one JSON result on stdout; progress is written to stderr")
    args = parser.parse_args(argv)
    if args.speed is not None and args.command != "start":
        parser.error("--speed applies only to start; stop the world before changing its speed")
    if args.mode is not None and args.command != "start":
        parser.error("--mode applies only to start")
    if args.timeout is not None and (args.command != "wait" or not math.isfinite(args.timeout) or args.timeout <= 0):
        parser.error("--timeout must be positive and finite, and applies only to wait")
    if args.json and args.command in ("configure", "bootstrap-db"):
        parser.error("--json is available for start, stop, status, list and wait")
    if args.command == "list" and args.instance != "default":
        parser.error("list shows every instance; omit --instance")

    def execute():
        if args.command == "list":
            listing = instance_listing()
            if not args.json:
                print(json.dumps(listing, indent=2))
            return {"instances": listing}
        if args.command == "wait":
            timeout = 120 if args.timeout is None else args.timeout
            try:
                # Selecting a named profile reads its manifest, too. Start the
                # budget before that I/O rather than after a possible retry.
                with deadline_scope(time.monotonic() + timeout):
                    select_instance(args.instance)
                    result = wait_for_ready(timeout)
            except TimeoutError as error:
                if not hasattr(error, "status"):
                    error.status = {}
                raise
            if not args.json:
                print(json.dumps(result, indent=2))
            return result
        select_instance(args.instance, create=args.command == "start")
        if args.command == "start":
            if args.mode is None:
                start(args.speed)
            else:
                start(args.speed, mode=args.mode)
        elif args.command == "stop":
            stop()
        elif args.command == "status":
            result = status_data()
            if not args.json:
                print(json.dumps(result, indent=2))
            return result
        else:
            with file_lock(LAB / ".operation.lock"):
                {"configure": configure, "bootstrap-db": bootstrap_db}[args.command]()
        return status_data(include_sessions=False) if args.json else {}

    if not args.json:
        execute()
        return 0
    token = _json_output.set(True)
    try:
        with redirect_stdout(sys.stderr):
            result = execute()
        print(json.dumps({"ok": True, "action": args.command, **result}, indent=2))
        return 0
    except (OSError, RuntimeError, ValueError, argparse.ArgumentTypeError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        result = {"ok": False, "action": args.command, "instance": args.instance,
                  "error": str(error) or type(error).__name__, "error_type": type(error).__name__}
        snapshot = getattr(error, "status", None)
        if isinstance(snapshot, dict):
            result["status"] = snapshot
        elif INSTANCE == args.instance and args.command != "status":
            try:
                result["status"] = status_data(include_sessions=False)
            except (OSError, RuntimeError, ValueError):
                pass
        print(json.dumps(result, indent=2))
        return 130 if isinstance(error, KeyboardInterrupt) else 1
    finally:
        _json_output.reset(token)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, argparse.ArgumentTypeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"{INSTANCE}: {error}") from None

"""Verify combined workstream changes in an isolated source copy.

run records Python and native Go checks; status checks whether that evidence
still matches the checkout. No game sessions or installed tools are changed.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

from check_azerothcore_compatibility import HEADERS, write_report

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "var/local/workstreams/verification"
NATIVE_PACKAGES = ("./azsdk/...", "./world", "./gamelog", "./runfiles", "./trajectory",
                   "./internal/bench/account", "./internal/bench/monitor")


def utc():
    return datetime.now(timezone.utc).isoformat()


def hidden():
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


def input_names(root):
    """Include uncommitted files and embedded assets, without ignored runtime data."""
    environment = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        environment.pop(key, None)
    result = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            cwd=root, env=environment, capture_output=True, check=True, timeout=30, **hidden())
    names = set()
    for raw in result.stdout.split(b"\0"):
        if not raw:
            continue
        name = raw.decode("utf-8")
        path = Path(name)
        if path.name == ".env" or (path.name.startswith(".env.") and path.name != ".env.example"):
            continue
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"Unexpected repository path: {name}")
        if (root / path).is_symlink():
            raise ValueError(f"Source symlink needs explicit verification support: {name}")
        names.add(path.as_posix())
    # These optional local fixtures are copied and hashed, never linked to a live world.
    names.update(p.relative_to(root).as_posix() for p in (root / "data/dbc").glob("*.dbc"))
    names.update("server/azerothcore/" + name for name in HEADERS
                 if (root / "server/azerothcore" / name).is_file())
    if (root / "var/speed-tests/clock_test.exe").is_file():
        names.add("var/speed-tests/clock_test.exe")
    return sorted(names)


def fingerprint(root, names=None, destination=None):
    hashes = {}
    for name in input_names(root) if names is None else names:
        source = root / name
        if not source.is_file():
            hashes[name] = None  # A tracked deletion is part of this checkout.
            continue
        data = source.read_bytes()
        hashes[name] = hashlib.sha256(data).hexdigest()
        if destination is not None:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    return hashes


def changes(before, after):
    return sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))


def digest(hashes):
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def python_results(text):
    match = re.search(r"Ran (\d+) tests? in [\d.]+s\s+(OK|FAILED)(?: \(([^\n]+)\))?\s*$", text)
    count = int(match[1]) if match else 0
    skipped = re.search(r"skipped=(\d+)", match[3] or "") if match else None
    failed = re.findall(r"(?m)^(?:FAIL|ERROR): ([^\r\n]+)", text)
    return {"complete": count > 0 and match[2] == "OK", "run": count,
            "skipped": int(skipped[1]) if skipped else 0, "failed_tests": failed}


def go_results(text):
    packages, tests, subtests, failed, skipped = {}, {}, {}, [], []
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        action, package, test = event.get("Action"), event.get("Package"), event.get("Test")
        if action not in ("pass", "fail", "skip") or not package:
            continue
        if not test:
            packages[package] = action
        else:
            key = package + ":" + test
            (subtests if "/" in test else tests)[key] = action
            if action == "fail":
                failed.append(key)
            elif action == "skip":
                skipped.append(key)
    counts = {action: sum(value == action for value in tests.values()) for action in ("pass", "fail", "skip")}
    complete = bool(packages) and counts["pass"] > 0 and not failed and "fail" not in packages.values()
    return {"complete": complete, "packages": packages, "top_level_tests": counts,
            "subtest_events": len(subtests), "failed_tests": failed, "skipped_tests": skipped}


def run_check(name, command, root, environment, directory, timeout, parse):
    log = directory / (name + ".log")
    result = {"name": name, "command": command, "started_at": utc(), "log": str(log), "ok": False}
    started = time.monotonic()
    try:
        with log.open("wb") as stream:
            process = subprocess.run(command, cwd=root, env=environment, stdout=stream,
                                     stderr=subprocess.STDOUT, timeout=timeout, **hidden())
        result["exit_code"] = process.returncode
    except (OSError, subprocess.TimeoutExpired) as error:
        result["error"] = str(error)
    result["seconds"] = round(time.monotonic() - started, 3)
    result["summary"] = parse(log.read_text(encoding="utf-8", errors="replace"))
    result["ok"] = result.get("exit_code") == 0 and result["summary"]["complete"]
    return result


def environment_for(snapshot, go):
    env = os.environ.copy()
    # Inherited filters must not yield a false passing audit or opt in to live tests.
    for key in list(env):
        if key in ("GOFLAGS", "GOOS", "GOARCH", "GOTMPDIR", "LEEROY_DATA", "LEEROY_SIM_CLOCK",
                   "LEEROY_AZEROTHCORE_SOURCE", "NAV_DATA", "PLAN_DATA", "AC_DATA_DIR", "AC_DATA",
                   "DATA_DIR", "WOW_CLIENT", "AZVIEW_RUN", "DETAIL_SHOT", "NAV_SHOT", "DETAIL_SWEEP",
                   "LEEROY_CLIENT_CLOCK_TEST", "LEEROY_CLOCK_TEST_CHILD", "LEEROY_REACH_CLOCK_TEST") \
                or key.startswith(("WOWBENCH_", "AZVIEW_ACCEPTANCE_", "LEEROY_AUTH_TEST_")):
            env.pop(key)
    env.update(GOWORK=str(snapshot / "go.work"), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               LEEROY_DATA=str(snapshot / "data"), GOFLAGS="-mod=readonly")
    env["PATH"] = str(Path(go).parent) + os.pathsep + env.get("PATH", "")
    env["GOTMPDIR"] = str(snapshot.parent / "go-tmp")
    Path(env["GOTMPDIR"]).mkdir()
    if (snapshot / "var/speed-tests/clock_test.exe").exists():
        env["LEEROY_CLOCK_TEST_EXE"] = str(snapshot / "var/speed-tests/clock_test.exe")
    else:
        env.pop("LEEROY_CLOCK_TEST_EXE", None)
    return env


def audit(root, output, timeout=600):
    import windows_build
    import windows_lab

    output.mkdir(parents=True, exist_ok=True)
    # Use the existing OS-backed lock; a stale file alone does not represent ownership.
    with windows_lab.file_lock(output / ".verification.lock", timeout=0):
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S-") + uuid.uuid4().hex[:10]
        directory = output / "runs" / run_id
        snapshot = directory / "source"
        snapshot.mkdir(parents=True)
        report = {"schema_version": 1, "run_id": run_id, "started_at": utc(), "root": str(root),
                  "report": str(directory / "report.json"), "snapshot": str(snapshot),
                  "status": "running", "checks": [], "success": False,
                  "scope": "Python discovery and native Windows Go packages used by local.ps1 check",
                  "limits": ["No live game, graphical, native Playerbots, or Linux harness validation.",
                             "Only copied DBCs, protocol headers and the optional clock probe are local fixtures; other data-dependent tests may skip.",
                             "The optional C++ clock probe is identified by hash, not rebuilt by this command.",
                             "Current-source applicability is a point-in-time observation; use status before reuse."]}
        try:
            before = fingerprint(root)
            captured = fingerprint(root, destination=snapshot)
            after = fingerprint(root)
            capture_changes = sorted(set(changes(before, captured) + changes(captured, after)))
            write_report(directory / "inputs.json", captured)
            report.update(input_digest=digest(captured), input_count=len(captured), capture_changes=capture_changes)
            if capture_changes:
                raise RuntimeError("Source changed during capture; retained evidence is inconclusive. Run again after edits settle.")
            go = windows_build.go_executable(root)
            environment = environment_for(snapshot, go)
            # Match the native host even when another chat is cross-compiling.
            host = subprocess.run([go, "env", "-json", "GOHOSTOS", "GOHOSTARCH"], cwd=snapshot,
                                  env=environment, capture_output=True, text=True, check=True, timeout=30, **hidden())
            host_values = json.loads(host.stdout)
            if host_values["GOHOSTOS"] != "windows":
                raise RuntimeError("This verification scope requires native Windows")
            environment.update(GOOS=host_values["GOHOSTOS"], GOARCH=host_values["GOHOSTARCH"])
            report["toolchain"] = {"go": go, "python": sys.executable, **host_values}
            packages = list(NATIVE_PACKAGES) + windows_build.command_packages(snapshot, go, environment)
            commands = [("python", [sys.executable, "-X", "utf8", "-m", "unittest", "discover",
                                     "-s", "scripts", "-p", "test_*.py", "-v"], python_results),
                        ("go", [go, "test", "-json", "-count=1", "-p", "2", "-timeout", "5m", *packages], go_results)]
            write_report(directory / "report.json", report)
            write_report(output / "latest.json", report)
            for name, command, parser in commands:
                print(f"Checking {name}: {directory}", flush=True)
                report["checks"].append(run_check(name, command, snapshot, environment, directory, timeout, parser))
                write_report(directory / "report.json", report)
                write_report(output / "latest.json", report)
            report["snapshot_changes"] = changes(captured, fingerprint(snapshot, names=captured))
            report["current_changes"] = changes(captured, fingerprint(root))
            report["success"] = all(check["ok"] for check in report["checks"]) and not report["snapshot_changes"]
            report["status"] = "passed" if report["success"] else "failed"
            report["applies_to_current_inputs"] = report["success"] and not report["current_changes"]
        except Exception as error:
            report.update(status="inconclusive", error=f"{type(error).__name__}: {error}")
        finally:
            report["completed_at"] = utc()
            write_report(directory / "report.json", report)
            write_report(output / "latest.json", report)
        return report


def status(root, report_path):
    report = json.loads(report_path.read_text(encoding="utf-8"))
    inputs = json.loads((Path(report["report"]).parent / "inputs.json").read_text(encoding="utf-8"))
    different = changes(inputs, fingerprint(root))
    return {"run_id": report["run_id"], "status": report["status"], "report": report["report"],
            "checked_at": utc(), "current_changes": different,
            "applies_to_current_inputs": report["success"] and not different,
            "checks": [{"name": check["name"], "ok": check["ok"], "summary": check["summary"]}
                       for check in report["checks"]]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "status"))
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--timeout", type=float, default=600, help="Wall deadline per check in seconds")
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be positive and finite")
    try:
        report = audit(ROOT, args.output.resolve(), args.timeout) if args.action == "run" else status(
            ROOT, args.output.resolve() / "latest.json")
    except (OSError, ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0 if report.get("applies_to_current_inputs") else 1


if __name__ == "__main__":
    raise SystemExit(main())

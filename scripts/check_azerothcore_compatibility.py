"""Check LEEROY's SDK against an explicit AzerothCore source without running the server."""

import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid


ROOT = Path(__file__).resolve().parents[1]
HEADERS = (
    "src/server/game/Server/Protocol/Opcodes.h",
    "src/server/game/Entities/Object/Updates/UpdateFields.h",
    "src/server/shared/SharedDefines.h",
    "src/server/game/Entities/Item/Item.h",
    "src/server/game/Entities/Unit/Unit.h",
)
CLIENT_PACKAGE = "github.com/pthm/leeroy/azsdk/client"
SESSION_PACKAGE = "github.com/pthm/leeroy/azsdk/session"
REQUIRED_CONTRACTS = (
    "TestAzerothCoreOpcodeValues",
    "TestAzerothCoreUpdateFieldValues",
    "TestAzerothCoreGeneratedEnums",
    "TestAzerothCoreCombatRatingValues",
)
EXTERNAL_TEST_INPUTS = ("scripts/deadmines_driver.lua", "scripts/duo-combat.lua")


def test_results(output):
    """Require proof that both suites and every source contract actually ran."""
    packages = {}
    contracts = {}
    totals = {name: {"pass": 0, "fail": 0, "skip": 0} for name in (CLIENT_PACKAGE, SESSION_PACKAGE)}
    messages = []
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            messages.append(line)
            continue
        package, action, test = event.get("Package"), event.get("Action"), event.get("Test")
        if event.get("Output"):
            messages.append(event["Output"].rstrip())
        if package not in totals or action not in ("pass", "fail", "skip"):
            continue
        if test:
            totals[package][action] += 1
            if package == CLIENT_PACKAGE and test in REQUIRED_CONTRACTS:
                contracts[test] = action
        else:
            packages[package] = action
    errors = []
    for package in totals:
        if packages.get(package) != "pass" or totals[package]["pass"] == 0:
            errors.append(f"no successful test suite recorded for {package}")
    for name in REQUIRED_CONTRACTS:
        if contracts.get(name) != "pass":
            errors.append(f"required contract {name}: {contracts.get(name, 'not run')}")
    return {"packages": packages, "contracts": contracts, "totals": totals, "errors": errors}, "\n".join(messages)


def revision(directory):
    if not (directory / ".git").exists() or not shutil.which("git"):
        return None
    result = subprocess.run(
        ["git", "-C", str(directory), "rev-parse", "HEAD"],
        capture_output=True, text=True, timeout=15,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def source_hashes():
    """Identify the actual checkout, including uncommitted Go and embedded assets."""
    sources = {}
    for path in sorted((ROOT / "azsdk").rglob("*")):
        if path.is_file() and (path.suffix in (".go", ".lua", ".json", ".html") or path.name in ("go.mod", "go.sum")):
            sources[path.relative_to(ROOT).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    # The full repository's SDK tests also execute these optional controllers.
    # Its changes must not be mistaken for stable SDK regression inputs.
    for name in EXTERNAL_TEST_INPUTS:
        path = ROOT / name
        if path.is_file():
            sources[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return sources


def header_hashes(source):
    return {name: hashlib.sha256((source / name).read_bytes()).hexdigest()
            if (source / name).is_file() else None for name in HEADERS}


def changed_inputs(before, after):
    return sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))


def write_report(destination, report):
    """Readers see a complete JSON document, including during concurrent runs."""
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(os.environ.get(
        "LEEROY_AZEROTHCORE_SOURCE", ROOT / "server/azerothcore")),
                        help="AzerothCore checkout (default: LEEROY_AZEROTHCORE_SOURCE or server/azerothcore)")
    parser.add_argument("--go", help="Go executable (defaults to PATH or the local portable toolchain)")
    parser.add_argument("--output", type=Path, default=ROOT / "var/local/compatibility/check",
                        help="report directory (default: var/local/compatibility/check)")
    args = parser.parse_args(argv)
    source = args.source.expanduser().resolve()
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ-") + uuid.uuid4().hex[:12]
    run_directory = output / "runs" / run_id
    run_directory.mkdir(parents=True)
    report = {
        "status": "failed", "time_utc": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id, "source": str(source), "checks": [],
    }
    code = 1
    try:
        missing = [name for name in HEADERS if not (source / name).is_file()]
        if missing:
            raise ValueError(f"AzerothCore source is incomplete at {source}: {', '.join(missing)}")
        portable = ROOT / "var/local/tools/go/bin" / ("go.exe" if os.name == "nt" else "go")
        executable = args.go or shutil.which("go") or str(portable)
        executable = shutil.which(executable) or str(Path(executable).expanduser().resolve())
        if not Path(executable).is_file():
            raise ValueError("Go is missing; install Go or pass --go PATH")
        report.update({
            "sdk_revision": revision(ROOT), "azerothcore_revision": revision(source),
            "header_sha256": header_hashes(source), "sdk_source_sha256": source_hashes(),
        })
        if not report["sdk_source_sha256"]:
            raise ValueError("SDK source is missing")
        report["sdk_fingerprint"] = hashlib.sha256(json.dumps(report["sdk_source_sha256"], sort_keys=True).encode()).hexdigest()
        env = dict(os.environ, GOWORK="off", GOFLAGS="", LEEROY_AZEROTHCORE_SOURCE=str(source))
        host = subprocess.run(
            [executable, "env", "GOHOSTOS", "GOHOSTARCH", "GOVERSION"], check=True,
            capture_output=True, text=True, timeout=30, env=env,
        ).stdout.splitlines()
        if len(host) != 3:
            raise ValueError("Go did not report its host OS, architecture and version")
        report.update({"go_version": host[2], "go_host": f"{host[0]}/{host[1]}"})
        env.update(GOOS=host[0], GOARCH=host[1])
        steps = (
            ("tests", ["test", "-json", "./client", "./session", "-count=1", "-timeout=5m"]),
            ("vet", ["vet", "./..."]),
            ("build", ["build", "./..."]),
        )
        for name, command in steps:
            print(f"[{name}] {executable} {' '.join(command)}", flush=True)
            try:
                result = subprocess.run(
                    [executable, *command], cwd=ROOT / "azsdk", env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", timeout=600,
                )
            except subprocess.TimeoutExpired as error:
                partial = error.stdout or ""
                if isinstance(partial, bytes):
                    partial = partial.decode("utf-8", errors="replace")
                result = subprocess.CompletedProcess(command, 124, stdout=partial + "\nCheck timed out after 600 seconds.\n")
            log = run_directory / f"{name}.log"
            log.write_text(result.stdout, encoding="utf-8")
            if name == "tests":
                observed, text_output = test_results(result.stdout)
                report["test_results"] = observed
                if result.returncode == 0 and observed["errors"]:
                    result.returncode = 1
                    report["error"] = "; ".join(observed["errors"])
                if result.returncode:
                    print(text_output, flush=True)
                    if observed["errors"]:
                        print("\n".join(observed["errors"]), flush=True)
                else:
                    for package, totals in observed["totals"].items():
                        print(f"ok {package}: {totals['pass']} passed, {totals['skip']} skipped", flush=True)
                    print(f"Verified all {len(REQUIRED_CONTRACTS)} required source contracts", flush=True)
            else:
                print(result.stdout, end="", flush=True)
            changes = changed_inputs(report["sdk_source_sha256"], source_hashes())
            changes += ["azerothcore/" + path for path in changed_inputs(report["header_sha256"], header_hashes(source))]
            if changes:
                report["input_changes"] = changes
                report["error"] = f"Inputs changed during {name}; rerun against a stable checkout: {', '.join(changes)}"
                print(report["error"], file=sys.stderr, flush=True)
                result.returncode = result.returncode or 1
            report["checks"].append({"name": name, "command": command,
                                     "exit_code": result.returncode, "log": log.name})
            code = result.returncode
            if code:
                break
        else:
            report["status"] = "passed"
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        report["error"] = str(error)
        print(f"Compatibility check failed: {error}", file=sys.stderr)
        code = 1
    finally:
        destination = run_directory / "report.json"
        write_report(destination, report)
        # Keep the familiar latest-result path, with logs relative to that file.
        # Each run also retains its own self-contained report and logs.
        latest = copy.deepcopy(report)
        latest["run_report"] = destination.relative_to(output).as_posix()
        for step in latest["checks"]:
            step["log"] = (run_directory / step["log"]).relative_to(output).as_posix()
        write_report(output / "report.json", latest)
        print(f"Compatibility {report['status']}: {destination}", flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

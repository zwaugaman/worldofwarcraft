"""Read spell metadata from an existing owned scenario; never launch or cast.

Example after the scenario owner adopts a candidate:
  python scripts/probe_cast_metadata.py --instance default --scenario raid \
    --character Branwyn --expect-exe <candidate-azsdk.exe> \
    --expect-sha256 <candidate-sha256> --output <report.json>
Reports include the observed process and executable-file SHA-256, not a claim
that the running image was built from the current source tree.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time

import windows_lab as lab


# SpellCastTimes.dbc entries checked against the installed 3.3.5 data. Negative
# entries also occur on ordinary hunter abilities, not only Auto Shot.
EXPECTED = {75: -1000000, 1510: -1000000, 1978: -1000000,
            3044: -1000000, 19434: -1000000, 133: 1500, 78: 0, 5019: 0}
QUERY = ("local samples={} for _,id in ipairs({" + ",".join(map(str, EXPECTED)) +
         "}) do samples[#samples+1]={requested_id=id,info=spells.info(id)} end "
         "return {schema_version=1,character=me.name(),samples=samples}")


def audit_metadata(value, character):
    if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
            or value["schema_version"] != 1):
        return ["Missing or invalid metadata probe result"]
    errors = []
    if value.get("character") != character:
        errors.append("Observed character differs from the requested character")
    samples = value.get("samples")
    if not isinstance(samples, list):
        return errors + ["Metadata samples are not an array"]
    seen = set()
    for sample in samples:
        if not isinstance(sample, dict):
            errors.append("Invalid metadata sample")
            continue
        spell_id = sample.get("requested_id")
        if type(spell_id) is not int or spell_id not in EXPECTED or spell_id in seen:
            errors.append(f"Unexpected or duplicate spell sample: {spell_id!r}")
            continue
        seen.add(spell_id)
        info = sample.get("info")
        if not isinstance(info, dict):
            errors.append(f"Spell {spell_id}: metadata unavailable")
            continue
        raw = EXPECTED[spell_id]
        for key, expected in (("id", spell_id), ("cast_ms", max(raw, 0)),
                              ("cast_time_raw_ms", raw), ("cast_time_special", raw < 0)):
            actual = info.get(key)
            if type(actual) is not type(expected) or actual != expected:
                errors.append(f"Spell {spell_id}: {key}={actual!r}, expected {expected!r}")
    for spell_id in EXPECTED.keys() - seen:
        errors.append(f"Spell {spell_id}: sample missing")
    return errors


def scenario_target(instance, scenario, character, expected_exe=None):
    if scenario not in ("raid", "leveling", "deadmines"):
        raise ValueError("Unknown scenario")
    name = lab.instance_name(instance)
    directory = lab.DEFAULT_LAB if name == "default" else lab.INSTANCES / name
    scenario_dir = directory / "scenarios" / scenario
    state = lab.read_json(scenario_dir / "state.json")
    plan = lab.read_json(scenario_dir / "plan.json")
    if character not in [actor["Char"] for actor in plan["scenario"]["Agents"]]:
        raise ValueError("Character is not in this scenario's saved roster")
    port = state["rpc_port"]
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid scenario RPC port")
    record = lab.read_json(directory / "processes.json").get("scenario-" + scenario)
    if not lab.record_owned(record) or lab.listener_pid(port) != record["pid"]:
        raise RuntimeError("Scenario RPC is not served by its recorded live process")
    if expected_exe is not None and Path(record["exe"]).resolve() != Path(expected_exe).resolve():
        raise RuntimeError(f"Live scenario executable differs from --expect-exe "
                           f"(observed {record['exe']}, expected {expected_exe}); no query sent")
    return {"instance": name, "scenario": scenario, "character": character,
            "rpc_port": port, "process": dict(record)}


def executable_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        while True:
            lab.time_budget()
            chunk = source.read(1024 * 1024)
            lab.time_budget()
            if not chunk:
                return digest.hexdigest()
            digest.update(chunk)


def probe(instance, scenario, character, expected_exe=None, timeout=15, *, expected_sha256=None):
    if not math.isfinite(timeout) or not 0 < timeout <= 30:
        raise ValueError("Timeout must be positive and at most 30 seconds")
    if expected_sha256 is not None:
        if (not isinstance(expected_sha256, str) or len(expected_sha256) != 64
                or any(c not in "0123456789abcdefABCDEF" for c in expected_sha256)):
            raise ValueError("Expected SHA-256 must contain exactly 64 hexadecimal characters")
        expected_sha256 = expected_sha256.lower()
    with lab.deadline_scope(time.monotonic() + timeout):
        target = scenario_target(instance, scenario, character, expected_exe)
        target["executable_sha256"] = executable_sha256(target["process"]["exe"])
        if expected_sha256 is not None and target["executable_sha256"] != expected_sha256:
            raise RuntimeError(f"Scenario executable SHA-256 differs from --expect-sha256 "
                               f"(observed {target['executable_sha256']}, expected {expected_sha256}); no query sent")
        if not lab.record_owned(target["process"]) or lab.listener_pid(target["rpc_port"]) != target["process"]["pid"]:
            raise RuntimeError("Scenario process changed before metadata query")
        request = {"jsonrpc": "2.0", "id": 1, "method": "script.eval",
                   "params": {"char": character, "code": QUERY}}
        status, body = lab.local_http("POST", target["rpc_port"], "/rpc",
            body=json.dumps(request).encode(), headers={"Content-Type": "application/json"},
            timeout=timeout, max_bytes=1024 * 1024)
        if status != 200:
            raise RuntimeError(f"Scenario returned HTTP {status}")
        envelope = json.loads(body)
        if (not isinstance(envelope, dict) or envelope.get("jsonrpc") != "2.0"
                or type(envelope.get("id")) is not int or envelope["id"] != 1):
            raise RuntimeError("Invalid JSON-RPC reply")
        if "error" in envelope:
            raise RuntimeError(f"Scenario RPC error: {envelope['error']}")
        result = envelope.get("result")
        if not isinstance(result, dict) or result.get("script_errors"):
            raise RuntimeError(f"Metadata query failed: {result!r}")
        # Discard results if the recorded process or listener changed mid-query.
        if not lab.record_owned(target["process"]) or lab.listener_pid(target["rpc_port"]) != target["process"]["pid"]:
            raise RuntimeError("Scenario process changed during metadata query")
        if executable_sha256(target["process"]["exe"]) != target["executable_sha256"]:
            raise RuntimeError("Scenario executable changed during metadata query")
        value = result.get("result")
        errors = audit_metadata(value, character)
        return {"schema_version": 1, "observed_at": datetime.now(timezone.utc).isoformat(),
                "ok": not errors, "target": target, "observation": value, "errors": errors}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", default="default", type=lab.instance_name)
    parser.add_argument("--scenario", choices=("raid", "leveling", "deadmines"), default="raid")
    parser.add_argument("--character", required=True)
    parser.add_argument("--expect-exe", type=Path)
    parser.add_argument("--expect-sha256", help="SHA-256 of the candidate executable file")
    parser.add_argument("--output", type=Path, help="atomically save the JSON report, including failures")
    parser.add_argument("--timeout", type=float, default=15)
    args = parser.parse_args(argv)
    try:
        report = probe(args.instance, args.scenario, args.character, args.expect_exe, args.timeout,
                       expected_sha256=args.expect_sha256)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, TimeoutError) as error:
        report = {"schema_version": 1, "observed_at": datetime.now(timezone.utc).isoformat(),
                  "ok": False, "error": str(error), "error_type": type(error).__name__}
    report["request"] = {"instance": args.instance, "scenario": args.scenario, "character": args.character,
                         "expected_executable": str(args.expect_exe) if args.expect_exe else None,
                         "expected_sha256": args.expect_sha256}
    if args.output is not None:
        try:
            lab.write_json(args.output, report)
        except (OSError, RuntimeError) as error:
            report["probe_ok"], report["ok"] = report["ok"], False
            report["evidence_write_error"] = str(error)
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

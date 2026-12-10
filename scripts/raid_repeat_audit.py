"""Review recorded Auto Shot requests and authoritative native hit targets.

Input must be a single-process Lua observer trace, with events.query timestamps
explicitly labeled game_ms. This never contacts a game or resolves a request.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys


def mapping(value):
    return value if isinstance(value, dict) else {}


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def identity(value):
    value = mapping(value)
    return tuple(value.get(k) for k in ("pid", "created", "exe"))


def audit(trace):
    if not isinstance(trace, dict) or trace.get("event_clock") != "game_ms" or trace.get("event_source") != "Lua events.query":
        raise ValueError("Requires explicitly labeled Lua game-time events; archive wall timestamps are a different clock")
    runtime = identity(trace.get("sdk_process"))
    if not all(runtime) or not isinstance(trace.get("observations"), list):
        raise ValueError("A single recorded SDK process and observation list are required")
    events, requests, lookups = {}, {}, {}
    gaps = []
    if trace.get("errors"):
        gaps.append("observer reported errors; complete event coverage is not established")
    for index, observation in enumerate(trace["observations"]):
        if not isinstance(observation, dict) or identity(observation.get("sdk_process")) != runtime:
            gaps.append(f"observation {index}: SDK process identity differs or is missing")
            continue
        value = mapping(observation.get("value"))
        for event in value.get("events", []):
            if not isinstance(event, dict) or type(event.get("seq")) is not int or event["seq"] <= 0 or not number(event.get("t")):
                gaps.append(f"observation {index}: malformed event identity or game time")
                continue
            prior = events.get(event["seq"])
            if prior is not None and prior != event:
                gaps.append(f"conflicting event sequence {event['seq']}")
            else:
                events[event["seq"]] = event
        for request in value.get("attempts", []):
            if not isinstance(request, dict) or request.get("op") != "auto_shot":
                continue
            request_id = request.get("request_id")
            if (type(request_id) is not int or request_id <= 0 or not number(request.get("requested_ms"))
                    or not isinstance(request.get("target"), str) or not request["target"]):
                gaps.append("Auto Shot lacks explicit request ID, requested target or request game time")
                continue
            prior = requests.get(request_id)
            if prior and any(prior.get(k) != request.get(k) for k in ("requested_ms", "target", "spell")):
                gaps.append(f"conflicting request identity {request_id}")
            else:
                requests[request_id] = request
        lookups.update(mapping(value.get("request_results")))
    ordered = sorted(events.values(), key=lambda e: e["seq"])
    cast_events = [e for e in ordered if e.get("type") == "cast_done" and mapping(e.get("data")).get("spell") == 75]
    resolutions = {}
    for event in ordered:
        data = mapping(event.get("data"))
        if event.get("type") == "result" and data.get("op") == "spells.cast" and mapping(data.get("args")).get("spell") == 75:
            request_id = data.get("id")
            if type(request_id) is not int:
                gaps.append("native result event lacks a request ID")
            elif request_id in resolutions:
                gaps.append(f"multiple native resolutions for request {request_id}")
            else:
                resolutions[request_id] = event
    checked = []
    for request_id, request in sorted(requests.items(), key=lambda pair: pair[1]["requested_ms"]):
        outcome = mapping(request.get("outcome"))
        row = {"request_id": request_id, "target": request["target"], "requested_ms": request["requested_ms"],
               "initial_wait_timed_out": mapping(outcome.get("error")).get("code") == "wait_timeout",
               "registry_result": lookups.get(str(request_id)), "status": "resolution_not_observed"}
        event = resolutions.get(request_id)
        if event:
            data = event["data"]
            row.update(result_event=event)
            if mapping(data.get("args")).get("target") != request["target"]:
                row["status"] = "request_target_conflict"
            elif data.get("ok") is False:
                row["status"] = "request_failed"
            elif data.get("ok") is not True:
                row["status"] = "resolution_incomplete"
            else:
                candidates = [e for e in cast_events if request["requested_ms"] <= e["t"] <= event["t"] and e["seq"] < event["seq"]]
                if not candidates:
                    row["status"] = "no_native_cast_in_request_window"
                else:
                    native = candidates[-1]
                    row["cast_event"] = native
                    targets = mapping(native.get("data")).get("hit_targets")
                    if not isinstance(targets, list) or not targets or any(not isinstance(t, str) for t in targets):
                        row["status"] = "authoritative_hit_targets_missing"
                    elif request["target"] not in targets:
                        row["status"] = "native_target_mismatch"
                    else:
                        row["status"] = "matching_target_observed"
        checked.append(row)
    counts = Counter(row["status"] for row in checked)
    matched = [row for row in checked if row["status"] == "matching_target_observed"]
    targets = sorted({row["target"] for row in matched})
    inconsistent = any(counts[s] for s in ("native_target_mismatch", "request_target_conflict"))
    incomplete = any(row["status"] not in ("matching_target_observed", "request_failed") for row in checked)
    if inconsistent:
        acceptance = "inconsistent_recorded_targets"
    elif gaps or incomplete:
        acceptance = "incomplete_trace"
    elif not matched:
        acceptance = "no_successful_native_requests_observed"
    elif len(targets) > 1:
        acceptance = "consistent_success_on_multiple_targets"
    else:
        acceptance = "consistent_single_target_only"
    return {"schema_version": 1, "scope": "recorded_auto_shot_request_windows", "acceptance": acceptance,
            "sdk_process": trace["sdk_process"], "sdk_sha256": trace.get("sdk_sha256"),
            "event_clock": "game_ms", "requests": checked, "counts": dict(counts),
            "observer_errors": trace.get("errors", []),
            "successful_targets": targets, "retarget_observed": len(targets) > 1,
            "initial_wait_timeouts": sum(r["initial_wait_timed_out"] for r in checked),
            "initial_timeouts_with_later_native_success": sum(r["initial_wait_timed_out"] for r in matched),
            "evidence_gaps": gaps,
            "limits": ["The latest captured native cast before resolution must name the requested target in authoritative hit_targets.",
                       "A matching native hit and a stopped initial wait are separate observations; registry truthiness does not prove completion.",
                       "This checks one recorded process; it does not verify current live state or an adversarial old-target packet test.",
                       "Missing events or metadata remain incomplete; no requested target is inferred from later controller state."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    try:
        raw = args.trace.read_bytes()
        result = audit(json.loads(raw))
        result["source"] = {"path": str(args.trace.resolve()), "sha256": hashlib.sha256(raw).hexdigest()}
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0 if result["acceptance"].startswith("consistent_") else 1
    except (OSError, ValueError, TypeError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

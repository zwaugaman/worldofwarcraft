"""Read retained preparation timing, failures and RPC costs without a game.

    python scripts/raid_pacing.py path/to/preparation --json

Legacy receipts keep unavailable outcomes and cleanup durations unknown.
Task completion timestamps are observations, not native action-end timestamps.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def nonnegative(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


def preparation_pacing(directory):
    phases, errors = [], []
    for path in sorted(Path(directory).glob("*-cleanup.json")):
        try:
            receipt = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(receipt, dict) or not isinstance(receipt.get("phase"), str):
                continue  # Other retained cleanup receipts are outside this scope.
            timing = receipt.get("timing") or {}
            scheduling = receipt.get("scheduling") or {}
            calls = scheduling.get("rpc_calls")
            if not isinstance(calls, dict) or any(type(calls.get(k)) is not int or calls[k] < 0
                                                  for k in ("start", "sample", "stop")):
                calls = None
            else:
                calls = {key: calls[key] for key in ("start", "sample", "stop")}
            code_bytes = scheduling.get("lua_request_code_bytes")
            if not isinstance(code_bytes, dict) or any(type(code_bytes.get(k)) is not int or code_bytes[k] < 0
                                                       for k in ("start", "sample", "stop")):
                code_bytes = None
            else:
                code_bytes = {key: code_bytes[key] for key in ("start", "sample", "stop")}
            starts = scheduling.get("actor_start_game_ms") or {}
            done = scheduling.get("task_done_observed_game_ms") or {}
            durations = {name: (stamp - starts[name]) / 1000 for name, stamp in done.items()
                         if nonnegative(stamp) is not None and nonnegative(starts.get(name)) is not None
                         and stamp >= starts[name]}
            last = max(durations, key=durations.get) if durations else None
            outcome = receipt.get("outcome")
            phases.append({"phase": receipt["phase"], "file": str(path),
                "outcome": outcome if outcome in ("completed", "failed") else None,
                "phase_game_seconds": nonnegative(timing.get("game_seconds")),
                "phase_wall_seconds": nonnegative(timing.get("wall_seconds")),
                "cleanup_wall_seconds": nonnegative(scheduling.get("cleanup_wall_seconds")),
                "total_wall_seconds": nonnegative(scheduling.get("total_wall_seconds")),
                "rpc_calls": calls, "lua_request_code_bytes": code_bytes, "last_observed_done_actor": last,
                "last_observed_done_after_game_seconds": durations.get(last),
                "phase_failure": receipt.get("phase_failure"),
                "cleanup_errors": receipt.get("errors", [])})
        except (OSError, ValueError, TypeError, AttributeError) as error:
            errors.append({"file": str(path), "error": str(error)})
    phases.sort(key=lambda row: row["phase_wall_seconds"] if row["phase_wall_seconds"] is not None else -1,
                reverse=True)
    return {"phases": phases, "read_errors": errors,
        "qualification": "Phase and cleanup costs are separate. Overlapping phases are not summed. "
                         "Observed completion includes sampling delay; it does not identify the cause of a wait or measure clear speed."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not args.directory.is_dir():
        parser.error("preparation directory does not exist")
    result = preparation_pacing(args.directory)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for row in result["phases"]:
            seconds = row["phase_wall_seconds"]
            duration = f"{seconds:.2f}s wall" if seconds is not None else "duration unknown"
            calls = sum(row["rpc_calls"].values()) if row["rpc_calls"] else "unknown"
            actor = row["last_observed_done_actor"] or "unknown"
            code_bytes = sum(row["lua_request_code_bytes"].values()) if row["lua_request_code_bytes"] is not None else "unknown"
            print(f'{row["phase"]}: {duration}; outcome={row["outcome"] or "unknown"}; RPCs={calls}; Lua code={code_bytes} bytes; last observed done={actor}')
        if not result["phases"]:
            print("No preparation timing receipts found.")
        for error in result["read_errors"]:
            print(f'Read error: {error["file"]}: {error["error"]}')
    return 1 if result["read_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

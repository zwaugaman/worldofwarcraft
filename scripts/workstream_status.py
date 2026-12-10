"""Read shared task claims and coordinator requests without contacting chats or games.

Run from any directory; --root selects another checkout. Output is text by
default or JSON with --json. Nothing is written or reassigned.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
TERMINAL = {"complete", "completed", "done", "closed", "cancelled", "canceled", "released"}
UNREADABLE = object()


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("expected an ISO timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include its timezone")
    return parsed.astimezone(timezone.utc)


def first(record, *names, default=""):
    return next((record[name] for name in names if record.get(name) not in (None, "")), default)


def path_label(path, root):
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def read_record(path, root, notices):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as error:
        notices.append({"level": "error", "source": path_label(path, root),
                        "message": f"Cannot read JSON: {error}"})
        return UNREADABLE


def observation(record, path, root, now, stale_seconds, notices):
    value = first(record, "observed_at", "updated_at")
    source = "record" if value else "file_mtime"
    try:
        observed = timestamp(value) if value else datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except (ValueError, OSError, OverflowError) as error:
        notices.append({"level": "error", "source": path_label(path, root),
                        "message": f"Invalid observation timestamp: {error}"})
        return {"observed_at": value, "timestamp_source": source, "age_seconds": None, "stale": True}
    age = (now - observed).total_seconds()
    if age < -60:
        notices.append({"level": "warning", "source": path_label(path, root),
                        "message": "Observation is in the future; check the recorded clock."})
    return {"observed_at": observed.isoformat(), "timestamp_source": source,
            "age_seconds": max(0, round(age, 1)), "stale": age > stale_seconds}


def claim_records(directory, root, now, stale_seconds, notices):
    records = []
    for folder in (directory / "claims", directory / "coordination"):
        if not folder.exists():
            continue
        for path in sorted(folder.glob("*.json")):
            if folder.name == "coordination":
                # This folder also holds check results and other artifacts.
                # Only its <thread-id>.json files are ownership claims.
                try:
                    uuid.UUID(path.stem)
                except ValueError:
                    continue
            raw = read_record(path, root, notices)
            if raw is UNREADABLE:
                continue
            if not isinstance(raw, dict) or not isinstance(raw.get("thread_id"), str) or not raw["thread_id"]:
                notices.append({"level": "error", "source": path_label(path, root),
                                "message": "Claim must be an object with a nonempty thread_id."})
                continue
            paths = raw.get("owned_paths", [])
            if not isinstance(paths, list) or any(not isinstance(value, str) or not value or "\0" in value for value in paths):
                notices.append({"level": "error", "source": path_label(path, root),
                                "message": "owned_paths must be a list of nonempty strings."})
                paths = []
            records.append({"thread_id": raw["thread_id"], "role": first(raw, "role", "scope", default="Unspecified"),
                            "scope": raw.get("scope", ""), "state": first(raw, "state", "status", default="unspecified"),
                            "owned_paths": paths, "source": path_label(path, root), "record": raw,
                            **observation(raw, path, root, now, stale_seconds, notices)})
    # Multiple records by one chat remain visible. They are not separate owners,
    # and no newer file implicitly revokes an older path claim.
    return sorted(records, key=lambda item: (item["thread_id"], item["source"]))


def request_records(path, root, notices):
    if not path.exists():
        return [], False, {}
    raw = read_record(path, root, notices)
    if raw is UNREADABLE:
        return [], True, {}
    metadata = {key: value for key, value in raw.items() if key != "requests"} if isinstance(raw, dict) else {}
    rows = raw.get("requests") if isinstance(raw, dict) else raw
    if isinstance(rows, dict):
        rows = [dict(value, id=key) if isinstance(value, dict) else value for key, value in rows.items()]
    if not isinstance(rows, list):
        notices.append({"level": "error", "source": path_label(path, root),
                        "message": "Request board must be a list or an object containing requests (list or id-keyed object)."})
        return [], True, metadata
    result = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            notices.append({"level": "error", "source": path_label(path, root),
                            "message": f"Request {index + 1} must be an object."})
            continue
        result.append(row)
    return result, True, metadata


def evidence_gaps(requests, root):
    gaps = []
    for index, record in enumerate(requests):
        name = first(record, "id", "request_id", default=str(index + 1))
        evidence = first(record, "evidence", "evidence_source", default=[])
        if not evidence:
            gaps.append({"request_id": name, "message": "No evidence recorded."})
            continue
        entries = evidence if isinstance(evidence, list) else [evidence]
        for entry in entries:
            path = entry.get("path") if isinstance(entry, dict) else entry if isinstance(entry, str) else None
            if not path or not isinstance(path, str) or "://" in path:
                continue
            candidate = Path(path.replace("\\", "/"))
            if not candidate.is_absolute():
                candidate = root / candidate
            try:
                if not candidate.exists():
                    gaps.append({"request_id": name, "path": path, "message": "Referenced path is missing."})
            except (OSError, ValueError) as error:
                gaps.append({"request_id": name, "path": path, "message": f"Cannot inspect referenced path: {error}"})
    return gaps


def normalized_claim(value, root):
    # A claim may qualify a section as "path.lua: settlement only". Report
    # possible file overlap; qualifiers do not establish independent locks.
    value = value.split(": ", 1)[0].replace("\\", "/").rstrip("/")
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = root / candidate
    return str(candidate.resolve()).replace("\\", "/").casefold()


def overlaps(claims, root, notices):
    result = []
    active = [record for record in claims if str(record["state"]).casefold() not in TERMINAL]
    paths = {}
    for record in active:
        paths[id(record)] = []
        for value in record["owned_paths"]:
            try:
                paths[id(record)].append((value, normalized_claim(value, root)))
            except (OSError, ValueError, RuntimeError) as error:
                notices.append({"level": "error", "source": record["source"],
                                "message": f"Cannot compare claimed path {value!r}: {error}"})
    seen = set()
    for index, left in enumerate(active):
        for right in active[index + 1:]:
            if left["thread_id"] == right["thread_id"]:
                continue
            for a, na in paths[id(left)]:
                for b, nb in paths[id(right)]:
                    if na == nb or na.startswith(nb + "/") or nb.startswith(na + "/"):
                        key = (left["thread_id"], right["thread_id"], na, nb)
                        if key not in seen:
                            result.append({"threads": [left["thread_id"], right["thread_id"]], "paths": [a, b]})
                            seen.add(key)
    return result


def collect(root=ROOT, *, now=None, stale_minutes=30):
    root = Path(root).resolve()
    now = now or datetime.now(timezone.utc)
    directory = root / "var/local/workstreams"
    notices = []
    claims = claim_records(directory, root, now, stale_minutes * 60, notices)
    board = directory / "coordination/requests.json"
    requests, recorded, metadata = request_records(board, root, notices)
    board_observation = observation(metadata, board, root, now, stale_minutes * 60, notices) if recorded and board.exists() else None
    if not directory.is_dir():
        notices.append({"level": "warning", "source": path_label(directory, root),
                        "message": "No shared workstream directory exists in this checkout."})
    return {"schema_version": 1, "generated_at": now.isoformat(),
            "source_directory": str(directory),
            "basis": "File records read sequentially; chat and process liveness and evidence contents are not verified.",
            "claims": claims, "requests": requests, "requests_recorded": recorded,
            "requests_source": path_label(board, root), "request_board_metadata": metadata,
            "request_board_observation": board_observation,
            "evidence_gaps": evidence_gaps(requests, root), "possible_overlaps": overlaps(claims, root, notices),
            "notices": notices}


def inline(value):
    if isinstance(value, str):
        return " ".join(value.split())
    return json.dumps(value, ensure_ascii=True, sort_keys=True)


def render(report):
    lines = [f"Shared workstreams: {report['generated_at']}", report["basis"], "", "Requests:"]
    observed = report["request_board_observation"]
    if observed:
        age = "unknown age" if observed["age_seconds"] is None else f"{observed['age_seconds'] / 60:.1f} minutes old"
        lines.append(f"  Board: {age}" + ("; STALE" if observed["stale"] else ""))
    if not report["requests_recorded"]:
        lines.append(f"  Not recorded yet: {report['requests_source']}")
    elif not report["requests"]:
        lines.append("  No readable request records. See notices below if present.")
    for index, record in enumerate(report["requests"]):
        name = first(record, "id", "request_id", default=str(index + 1))
        state = first(record, "state", "status", default="unspecified")
        owner = first(record, "implementation_owner_thread_id", "owner_thread_id", "owner", "owner_chat", default="unassigned")
        summary = first(record, "title", "summary", "request", "description", default="No summary recorded")
        lines.append(f"  {inline(name)} [{inline(state)}] owner={inline(owner)}")
        lines.append(f"    {inline(summary)}")
        for label, field in (("Audit owner", "audit_owner_thread_id"),
                             ("Verification owner", "verification_owner_thread_id"),
                             ("Integration owner", "integration_owner_thread_id"),
                             ("Runtime owner", "runtime_owner_thread_id")):
            value = record.get(field)
            if value:
                lines.append(f"    {label}: {inline(value)}")
        if owner == "unassigned":
            routed = record.get("routed_to_thread_id")
            proposed = record.get("proposed_owner_thread_id")
            if routed:
                lines.append(f"    Routed to: {inline(routed)}")
            elif proposed:
                lines.append(f"    Proposed owner: {inline(proposed)}")
        for label, names in (("Next", ("next_action", "next", "remaining")),
                             ("Blocked on", ("blocked_on", "blocker"))):
            value = first(record, *names)
            if value:
                lines.append(f"    {label}: {inline(value)}")
        evidence = first(record, "evidence", "evidence_source", default=[])
        count = len(evidence) if isinstance(evidence, list) else 1 if evidence else 0
        lines.append(f"    Evidence: {count} recorded reference(s); contents not verified")
    lines.extend(["", "Recorded claims:"])
    if not report["claims"]:
        lines.append("  None readable.")
    for record in report["claims"]:
        age = "unknown age" if record["age_seconds"] is None else f"{record['age_seconds'] / 60:.1f} minutes old"
        flags = "; STALE" if record["stale"] else ""
        lines.append(f"  {record['thread_id']} [{inline(record['state'])}] {inline(record['role'])}")
        lines.append(f"    {record['source']} ({age}; {record['timestamp_source']}{flags})")
        if record["owned_paths"]:
            lines.append("    Paths: " + "; ".join(record["owned_paths"]))
    lines.extend(["", "Possible overlapping claims:"])
    if not report["possible_overlaps"]:
        lines.append("  None among readable nonterminal claims. Unrecorded ownership is unknown.")
    for overlap in report["possible_overlaps"]:
        lines.append("  " + " / ".join(overlap["threads"]) + ": " + " | ".join(overlap["paths"]))
    lines.extend(["", "Evidence reference gaps:"])
    if not report["evidence_gaps"]:
        lines.append("  None detected in recorded references; this does not establish completion.")
    for gap in report["evidence_gaps"]:
        lines.append(f"  {inline(gap['request_id'])}: {gap['message']}" + (" " + gap["path"] if gap.get("path") else ""))
    if report["notices"]:
        lines.extend(["", "Notices:"])
        for notice in report["notices"]:
            lines.append(f"  {notice['level'].upper()} {notice['source']}: {notice['message']}")
    lines.extend(["", "Realm/actor lookup: python scripts/workstream_inventory.py --actor NAME --instance REALM --json"])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Checkout root (defaults to this script's checkout)")
    parser.add_argument("--json", action="store_true", help="Include complete original claim and request records as JSON")
    parser.add_argument("--stale-minutes", type=float, default=30, help="Mark older claims stale (default: 30)")
    args = parser.parse_args(argv)
    if args.stale_minutes < 0 or not args.stale_minutes < float("inf"):
        parser.error("--stale-minutes must be a finite nonnegative number")
    report = collect(args.root, stale_minutes=args.stale_minutes)
    print(json.dumps(report, indent=2, ensure_ascii=True) if args.json else render(report))
    return 2 if any(item["level"] == "error" for item in report["notices"]) else 0


if __name__ == "__main__":
    sys.exit(main())

"""Local, text-free chat discovery and review checkpoints (Python stdlib only).

CLI: begin, page, review, baseline, pending, coverage. All accept --state;
mutations accept --input JSON (or - for stdin). See --help and the delivered
recipe under var/local/workstreams/chat-scan/. No chat or runtime APIs are used.

Scope is always the explicit (source, host_id, archived, project_id) tuple.
Only a caller's explicit, validated complete-history review clears a version.
updated_at is an activity watermark, never a review time or liveness signal.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE = ROOT / "var/local/workstreams/chat-scan/state.json"
SCOPE_KEYS = ("source", "host_id", "archived", "project_id")


class LedgerError(ValueError):
    """Invalid input/state, or bounded persistence failure; never resets state."""


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def string(value, name):
    if not isinstance(value, str) or not value or "\0" in value:
        raise LedgerError(f"{name} must be a nonempty string without NUL")
    return value


def timestamp(value):
    string(value, "timestamp")
    try:
        # Also accepts the baseline's explicit UTC timestamp, never local time.
        parsed = datetime.fromisoformat(value.removesuffix(" UTC").replace("Z", "+00:00"))
        if value.endswith(" UTC"):
            parsed = parsed.replace(tzinfo=timezone.utc)
        if parsed.tzinfo is None:
            raise ValueError("timezone is required")
        return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError) as exc:
        raise LedgerError(f"invalid timezone-qualified timestamp: {value!r}") from exc


def scope(value):
    if not isinstance(value, dict) or set(value) != set(SCOPE_KEYS):
        raise LedgerError(f"scope requires exactly {', '.join(SCOPE_KEYS)}")
    result = {key: value[key] for key in SCOPE_KEYS}
    string(result["source"], "scope.source")
    for key in ("host_id", "project_id"):
        if result[key] is not None:
            string(result[key], f"scope.{key}")
    if result["archived"] is not None and type(result["archived"]) is not bool:
        raise LedgerError("scope.archived must be true, false, or explicit null (all)")
    return result


def cursor(value):
    if value is not None:
        string(value, "cursor")
    return value


def version(value):
    if not isinstance(value, dict) or "updated_at" not in value:
        raise LedgerError("version requires updated_at (explicit null means unknown)")
    updated = value["updated_at"]
    if updated is not None:
        try:
            if type(updated) in (int, float) or isinstance(updated, Decimal):
                seconds = Decimal(str(updated))
            elif isinstance(updated, str):
                # Numeric strings are accepted in ledger-exported versions.
                try:
                    seconds = Decimal(updated)
                except InvalidOperation:
                    dt = datetime.fromisoformat(timestamp(updated))
                    delta = dt - datetime(1970, 1, 1, tzinfo=timezone.utc)
                    seconds = Decimal(delta.days * 86400 + delta.seconds) + Decimal(delta.microseconds) / 1000000
            else:
                raise ValueError("expected epoch seconds or timezone-qualified ISO timestamp")
            if not seconds.is_finite():
                raise ValueError("non-finite epoch")
            updated = format(seconds.normalize(), "f")
            if Decimal(updated) == 0:
                updated = "0"
        except (ValueError, InvalidOperation, OverflowError) as exc:
            raise LedgerError("invalid activity updated_at") from exc
    token = value.get("activity_token")
    if token is not None:
        string(token, "activity_token")
    return {"updated_at": updated, "activity_token": token}


def ids(value, name):
    if not isinstance(value, list):
        raise LedgerError(f"{name} must be a list")
    return sorted(set(string(item, name) for item in value))


def boolean(value, name):
    if type(value) is not bool:
        raise LedgerError(f"{name} must be a boolean")
    return value


def normalize_begin(value):
    return {"scope": scope(value["scope"]), "scan_id": string(value["scan_id"], "scan_id"),
            "started_at": timestamp(value["started_at"])}


def normalize_page(value):
    result = {"scope": scope(value["scope"]), "scan_id": string(value["scan_id"], "scan_id"),
              "observed_at": timestamp(value["observed_at"]), "cursor": cursor(value["cursor"])}
    status = value.get("status", "ok")
    if status not in ("ok", "error", "incomplete"):
        raise LedgerError("page.status must be ok, error, or incomplete")
    if status == "ok" and "next_cursor" not in value:
        raise LedgerError("successful page requires explicit next_cursor; null means end")
    result.update(status=status, next_cursor=cursor(value.get("next_cursor")))
    rows = value.get("threads", [])
    if not isinstance(rows, list):
        raise LedgerError("threads must be a list")
    # Whitelist deliberately drops titles, text, status and unrelated metadata.
    normalized = [{"id": string(row["id"], "thread id"), "version": version(row)} for row in rows]
    result["threads"] = [json.loads(item) for item in sorted(set(canonical(row) for row in normalized))]
    if status != "ok":
        result["error_code"] = string(value.get("error_code", status), "error_code")
        if len(result["error_code"]) > 200:
            raise LedgerError("error_code must be at most 200 characters; store diagnostics separately")
    return result


def normalize_export_page(value, scan_id):
    """Adapt a retained discovery-pages export without reconstructing cursors.

    --scan-id supplies the already seeded scan. Ordinal is diagnostic only;
    continuity is established solely by the recorded request/response cursors.
    """
    string(scan_id, "scan_id")
    if value.get("schema_version") != 1:
        raise LedgerError("unsupported retained page schema")
    if "scan_id" in value and value["scan_id"] != scan_id:
        raise LedgerError("retained page scan_id conflicts with --scan-id")
    complete = boolean(value["discovery_complete"], "discovery_complete")
    next_cursor = cursor(value["next_cursor"])
    ordinal = value["page_ordinal"]
    if type(ordinal) is not int or ordinal < 1:
        raise LedgerError("page_ordinal must be a positive integer")
    if complete and next_cursor is not None:
        raise LedgerError("retained page declares completion with an unfinished cursor")
    incomplete = not complete and next_cursor is None
    return {"scope": value["scope"], "scan_id": scan_id, "observed_at": value["observed_at"],
            "cursor": value["requested_cursor"], "next_cursor": next_cursor, "threads": value["threads"],
            "status": "incomplete" if incomplete else "ok", "error_code": "export_missing_continuation"}


def normalize_review(value):
    if value.get("actual_review") is not True:
        raise LedgerError("recording a review requires actual_review: true")
    result = {"scope": scope(value["scope"]), "thread_id": string(value["thread_id"], "thread_id"),
              "review_id": string(value["review_id"], "review_id"),
              "observed_at": timestamp(value["observed_at"]), "reviewed_at": timestamp(value["reviewed_at"]),
              "version": version(value["version"]), "actual_review": True,
              "turn_cursor": cursor(value["turn_cursor"]), "next_turn_cursor": cursor(value["next_turn_cursor"]),
              "truncated": boolean(value.get("truncated", True), "truncated"),
              "history_complete": boolean(value.get("history_complete", False), "history_complete"),
              "complete": boolean(value.get("complete", False), "complete"),
              "empty_history_verified": boolean(value.get("empty_history_verified", False), "empty_history_verified")}
    if result["reviewed_at"] < result["observed_at"]:
        raise LedgerError("reviewed_at cannot precede the reviewed observation")
    if not isinstance(value["turns"], list):
        raise LedgerError("turns must be a list")
    turns = []
    for raw in value["turns"]:
        turn = {"turn_id": string(raw["turn_id"], "turn_id"),
                "observed_item_ids": ids(raw["observed_item_ids"], "observed_item_ids"),
                "reviewed_item_ids": ids(raw.get("reviewed_item_ids", []), "reviewed_item_ids"),
                "truncated_item_ids": ids(raw.get("truncated_item_ids", []), "truncated_item_ids"),
                "item_cursor": cursor(raw["item_cursor"]), "next_item_cursor": cursor(raw["next_item_cursor"])}
        if not set(turn["reviewed_item_ids"]) <= set(turn["observed_item_ids"]):
            raise LedgerError("reviewed items must have been observed")
        if not set(turn["truncated_item_ids"]) <= set(turn["observed_item_ids"]):
            raise LedgerError("truncated items must have been observed")
        if set(turn["reviewed_item_ids"]) & set(turn["truncated_item_ids"]):
            raise LedgerError("a truncated item cannot also be fully reviewed in the same slice")
        turns.append(turn)
    if len({turn["turn_id"] for turn in turns}) != len(turns):
        raise LedgerError("one slice per turn per review; use separate review_ids for additional slices")
    result["turns"] = sorted(turns, key=lambda row: row["turn_id"])
    if result["complete"]:
        if (not result["history_complete"] or result["truncated"] or result["turn_cursor"] is not None
                or result["next_turn_cursor"] is not None or result["version"]["updated_at"] is None
                or (not turns and not result["empty_history_verified"])):
            raise LedgerError("complete review needs a known version, explicit full history, and no missing/truncated turn slices")
        if any(turn["item_cursor"] is not None or turn["next_item_cursor"] is not None
               or turn["truncated_item_ids"] or turn["observed_item_ids"] != turn["reviewed_item_ids"] for turn in turns):
            raise LedgerError("complete review needs every observed item fully reviewed and no unfinished item cursors")
    return result


def _new_state():
    return {"schema_version": 1, "revision": 0, "sources": {}}


def _source(state, value):
    key = fingerprint(value)
    return key, state["sources"].setdefault(key, {"scope": value, "scans": {}, "chats": {}})


def _begin(state, value, seed=None):
    key, src = _source(state, value["scope"])
    record = {"started_at": value["started_at"], "seed": seed, "pages": {}}
    existing = src["scans"].get(value["scan_id"])
    if existing is not None:
        if existing["started_at"] != record["started_at"] or existing["seed"] != seed:
            raise LedgerError("scan_id already exists with a different start or aggregate; choose a new scan_id")
    else:
        src["scans"][value["scan_id"]] = record
    return {"source_fingerprint": key, "scan_id": value["scan_id"]}


def _observe(src, thread_id, activity, observed_at, discovery):
    chat = src["chats"].setdefault(thread_id, {"versions": {}, "reviews": {}})
    key = fingerprint(activity)
    record = chat["versions"].setdefault(key, {"version": activity, "first_observed_at": observed_at,
                                              "last_observed_at": observed_at, "discovered": False})
    record["first_observed_at"] = min(record["first_observed_at"], observed_at)
    record["last_observed_at"] = max(record["last_observed_at"], observed_at)
    record["discovered"] = record["discovered"] or discovery
    return key, chat


def _page(state, value):
    key, src = _source(state, value["scope"])
    scan = src["scans"].get(value["scan_id"])
    if scan is None:
        raise LedgerError("begin this scoped scan before ingesting pages")
    if scan["seed"] and (scan["seed"]["complete"] or scan["seed"]["next_cursor"] is None):
        raise LedgerError("aggregate has no resumable cursor; begin a fresh scan")
    rows = []
    for row in value["threads"]:
        vid, _ = _observe(src, row["id"], row["version"], value["observed_at"], True)
        rows.append({"thread_id": row["id"], "version_id": vid})
    response = {"status": value["status"], "next_cursor": value["next_cursor"], "rows": rows}
    if "error_code" in value:
        response["error_code"] = value["error_code"]
    group = scan["pages"].setdefault(fingerprint(value["cursor"]), {"cursor": value["cursor"], "responses": {}})
    rid = fingerprint(response)
    record = group["responses"].setdefault(rid, {**response, "first_observed_at": value["observed_at"],
                                               "last_observed_at": value["observed_at"]})
    record["first_observed_at"] = min(record["first_observed_at"], value["observed_at"])
    record["last_observed_at"] = max(record["last_observed_at"], value["observed_at"])
    return {"source_fingerprint": key, "scan_id": value["scan_id"], "response_id": rid, "rows": len(rows)}


def _review(state, value):
    key, src = _source(state, value["scope"])
    vid, chat = _observe(src, value["thread_id"], value["version"], value["observed_at"], False)
    record = {k: v for k, v in value.items() if k not in ("scope", "thread_id", "review_id")}
    record["version_id"] = vid
    existing = chat["reviews"].get(value["review_id"])
    if existing is not None and existing != record:
        raise LedgerError("review_id already exists with different evidence; use a new review_id")
    chat["reviews"][value["review_id"]] = record
    return {"source_fingerprint": key, "thread_id": value["thread_id"], "version_id": vid,
            "review_id": value["review_id"], "complete": value["complete"]}


def _scan_coverage(scan_id, scan):
    seed = scan["seed"]
    count = seed["pages_fetched"] if seed else 0
    current = seed["next_cursor"] if seed else None
    terminal = bool(seed and seed["complete"])
    issues = []
    visited = set()
    restart = bool(seed and not terminal and current is None)
    if restart:
        issues.append("incomplete_aggregate_without_cursor")
    while not terminal and not issues:
        key = fingerprint(current)
        if key in visited:
            issues.append("cursor_cycle")
            restart = True
            break
        group = scan["pages"].get(key)
        if group is None:
            issues.append("missing_page")
            break
        visited.add(key)
        successful = [row for row in group["responses"].values() if row["status"] == "ok"]
        if not successful:
            issues.append("failed_or_incomplete_page")
            break
        if len(successful) != 1:
            issues.append("conflicting_page_responses")
            restart = True
            break
        count += 1
        current = successful[0]["next_cursor"]
        terminal = current is None
    unlinked = [group["cursor"] for key, group in scan["pages"].items() if key not in visited]
    if unlinked:
        issues.append("unlinked_pages")
        restart = restart or terminal
    complete = terminal and not issues
    failures = sum(row["status"] != "ok" for group in scan["pages"].values() for row in group["responses"].values())
    return {"scan_id": scan_id, "started_at": scan["started_at"], "complete": complete,
            "end_observed": terminal, "basis": "normalized_aggregate_attestation" if seed else "recorded_page_chain",
            "page_chain_verified": complete and seed is None, "pages_covered": count,
            "issues": issues, "unlinked_cursors": unlinked, "failed_attempts_recorded": failures,
            "restart_required": restart,
            "next_request": None if complete or restart else {"scan_id": scan_id, "cursor": current}}


def coverage_report(state):
    sources = []
    for key, src in sorted(state["sources"].items()):
        scans = [_scan_coverage(sid, scan) for sid, scan in sorted(src["scans"].items())]
        latest_time = max((scan["started_at"] for scan in scans), default=None)
        latest = [scan for scan in scans if scan["started_at"] == latest_time]
        complete = len(latest) == 1 and latest[0]["complete"]
        sources.append({"source_fingerprint": key, "scope": src["scope"], "complete": complete,
                        "ambiguous_latest_scans": len(latest) > 1, "latest_scans": latest,
                        "older_incomplete_scans": [scan for scan in scans if scan not in latest and not scan["complete"]]})
    return {"revision": state["revision"], "complete": bool(sources) and all(src["complete"] for src in sources),
            "scope_count": len(sources), "sources": sources,
            "meaning": "Discovery coverage of registered scopes at their scan times; never message review or job liveness."}


def _current_versions(chat):
    known = [Decimal(row["version"]["updated_at"]) for row in chat["versions"].values()
             if row["version"]["updated_at"] is not None]
    maximum = max(known, default=None)
    return [(key, row) for key, row in sorted(chat["versions"].items())
            if row["version"]["updated_at"] is None or Decimal(row["version"]["updated_at"]) == maximum]


def _review_progress(reviews):
    # Union only inside an exact activity version. Never carry IDs across edits.
    turns = {}
    for review_id, review in reviews:
        for turn in review["turns"]:
            row = turns.setdefault(turn["turn_id"], {"observed": set(), "reviewed": set(), "truncated": set()})
            for field in row:
                row[field].update(turn[f"{field}_item_ids"])
    return [{"turn_id": key, "observed_item_ids": sorted(row["observed"]),
             "reviewed_item_ids": sorted(row["reviewed"]),
             "unreviewed_item_ids": sorted(row["observed"] - row["reviewed"]),
             "unresolved_truncated_item_ids": sorted(row["truncated"] - row["reviewed"])}
            for key, row in sorted(turns.items())]


def _version_reviewed(reviews, progress):
    full = [rev for _, rev in reviews if rev["complete"]]
    if not full:
        return False
    # A newly observed item in an unchanged/coarsely timestamped version must
    # not disappear behind an older complete flag. Nor can an older delayed
    # partial slice revoke a later, explicit complete-history review.
    if any(turn["unreviewed_item_ids"] or turn["unresolved_truncated_item_ids"] for turn in progress):
        return False
    full_turns = {turn["turn_id"] for rev in full for turn in rev["turns"]}
    if any(turn["turn_id"] not in full_turns for turn in progress):
        return False
    latest_full = max(rev["observed_at"] for rev in full)
    return not any(rev["observed_at"] > latest_full and
                   (rev["truncated"] or not rev["history_complete"] or rev["next_turn_cursor"] is not None
                    or any(turn["next_item_cursor"] is not None for turn in rev["turns"]))
                   for _, rev in reviews)


def pending_report(state):
    pending = []
    total = 0
    for skey, src in sorted(state["sources"].items()):
        for thread_id, chat in sorted(src["chats"].items()):
            total += 1
            outstanding = []
            for vid, row in _current_versions(chat):
                reviews = [(rid, rev) for rid, rev in sorted(chat["reviews"].items()) if rev["version_id"] == vid]
                progress = _review_progress(reviews)
                if row["version"]["updated_at"] is not None and _version_reviewed(reviews, progress):
                    continue
                outstanding.append({"version_id": vid, **row, "reason": "unknown_activity_version" if row["version"]["updated_at"] is None
                                    else "partial_review" if reviews else "unreviewed_activity",
                                    "turn_progress": progress,
                                    "review_slices": [{"review_id": rid, "turn_cursor": rev["turn_cursor"],
                                                       "next_turn_cursor": rev["next_turn_cursor"],
                                                       "truncated": rev["truncated"], "history_complete": rev["history_complete"],
                                                       "item_cursors": [{"turn_id": turn["turn_id"], "item_cursor": turn["item_cursor"],
                                                                         "next_item_cursor": turn["next_item_cursor"]} for turn in rev["turns"]]}
                                                      for rid, rev in reviews]})
            if outstanding:
                pending.append({"source_fingerprint": skey, "scope": src["scope"], "thread_id": thread_id,
                                "pending_versions": outstanding})
    return {"revision": state["revision"], "chat_count": total, "pending_count": len(pending),
            "fully_reviewed_current_count": total - len(pending), "chats": pending,
            "meaning": "Only exact versions with an explicit complete review are skippable; partial slices retain IDs and opaque cursors."}


def _baseline(state, payload, scan_id):
    observed = timestamp(payload["observed_at"])
    if payload.get("schema_version") != 1:
        raise LedgerError("unsupported baseline schema")
    scopes = []
    result = []
    for source in payload["sources"]:
        value = normalize_begin({"scope": source["scope"], "scan_id": scan_id, "started_at": observed})
        if value["scope"] in scopes:
            raise LedgerError("duplicate source scope in baseline")
        scopes.append(value["scope"])
        count = source["pages_fetched"]
        complete = boolean(source["discovery_complete"], "discovery_complete")
        next_cursor = cursor(source["next_cursor"])
        if (type(count) is not int or count < 0 or (count == 0 and next_cursor is not None)
                or (complete and (count == 0 or next_cursor is not None))):
            raise LedgerError("inconsistent aggregate page count/completion/cursor")
        seed = {"pages_fetched": count, "complete": complete, "next_cursor": next_cursor}
        info = _begin(state, value, seed)
        _, src = _source(state, value["scope"])
        normalized_rows = [(string(row["id"], "thread id"), version(row)) for row in source["threads"]]
        # An immutable aggregate import must not silently accept different rows.
        rows_digest = fingerprint(sorted((tid, fingerprint(ver)) for tid, ver in normalized_rows))
        scan = src["scans"][scan_id]
        if scan.get("aggregate_rows_fingerprint", rows_digest) != rows_digest:
            raise LedgerError("baseline scan_id reused with changed aggregate rows")
        scan["aggregate_rows_fingerprint"] = rows_digest
        for tid, ver in normalized_rows:
            _observe(src, tid, ver, observed, True)
        result.append({**info, "metadata_rows": len(normalized_rows)})
    reviews = payload.get("reviews", [])
    for index, raw in enumerate(reviews):
        candidates = [s for s in scopes if s["source"] == raw["source"] and s["host_id"] == raw["host_id"]
                      and raw["thread_id"] in state["sources"][fingerprint(s)]["chats"]]
        if len(candidates) != 1:
            raise LedgerError("baseline review scope is ambiguous or missing; normalize it explicitly")
        # Baseline observed IDs are partial evidence, not attestations that each
        # item was read in full. Preserve them without granting read checkpoints.
        _review(state, normalize_review({"scope": candidates[0], "thread_id": raw["thread_id"],
                "review_id": f"{scan_id}:partial:{index}", "version": {"updated_at": raw["thread_updated_at"]},
                "observed_at": observed, "reviewed_at": observed, "actual_review": True,
                "turn_cursor": None, "next_turn_cursor": raw["next_turn_cursor"], "truncated": True,
                "history_complete": False, "complete": False,
                "turns": [{"turn_id": turn["turn_id"], "observed_item_ids": turn["observed_item_ids"],
                           "reviewed_item_ids": [], "truncated_item_ids": [], "item_cursor": None,
                           "next_item_cursor": turn["next_item_cursor"]} for turn in raw["turns"]]}))
    return {"sources": result, "partial_reviews": len(reviews)}


def _transient(error):
    return isinstance(error, PermissionError) or getattr(error, "winerror", None) in (5, 32, 33) or error.errno in (errno.EACCES, errno.EAGAIN, errno.EBUSY, errno.EINTR, errno.EPERM)


def _retry_io(action, deadline):
    while True:
        try:
            return action()
        except OSError as exc:
            if not _transient(exc):
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LedgerError("bounded file access retry expired; state was not reset; replay idempotently") from exc
            time.sleep(min(0.025, remaining))


@contextmanager
def _locked(path, deadline):
    # The lock inode/file is stable and never unlinked or stolen by timestamp.
    # The OS releases the byte/advisory lock on process death.
    handle = _retry_io(lambda: open(path, "a+b"), deadline)
    acquired = False
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            _retry_io(lambda: handle.write(b"\0"), deadline)
            _retry_io(handle.flush, deadline)
        def acquire():
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        _retry_io(acquire, deadline)
        acquired = True
        yield
    finally:
        if acquired:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


class Ledger:
    """Single-file serialized read/modify/atomic-replace transactions.

    Caller IDs make retries idempotent. Locking, fresh reads, replace and
    verification share one bounded deadline. Local filesystems only.
    """

    def __init__(self, path=DEFAULT_STATE, timeout=5.0):
        self.path = Path(path).resolve()
        if not math.isfinite(timeout) or not 0 < timeout <= 60:
            raise LedgerError("timeout must be greater than zero and at most 60 seconds")
        self.timeout = timeout

    def _read(self, deadline):
        try:
            raw = _retry_io(lambda: self.path.read_text(encoding="utf-8-sig"), deadline)
        except FileNotFoundError:
            return _new_state()
        try:
            state = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise LedgerError("ledger JSON is corrupt; preserve it for recovery instead of resetting") from exc
        if (not isinstance(state, dict) or state.get("schema_version") != 1
                or type(state.get("revision")) is not int or not isinstance(state.get("sources"), dict)):
            raise LedgerError("unsupported or corrupt ledger schema; state was not reset")
        return state

    def _write(self, state, deadline):
        data = (json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
        descriptor, name = _retry_io(lambda: tempfile.mkstemp(prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent), deadline)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                _retry_io(lambda: handle.write(data), deadline)
                _retry_io(handle.flush, deadline)
                _retry_io(lambda: os.fsync(handle.fileno()), deadline)
            _retry_io(lambda: os.replace(name, self.path), deadline)
            try:
                written = _retry_io(self.path.read_bytes, deadline)
            except (LedgerError, OSError) as exc:
                raise LedgerError("commit verification did not finish; state may have committed; replay the same IDs") from exc
            if written != data:
                raise LedgerError("commit verification failed; state may have committed; replay idempotently")
        finally:
            try:
                Path(name).unlink(missing_ok=True)
            except OSError:
                pass  # Own abandoned temp is never a replacement for the ledger.

    def _transaction(self, action=None):
        deadline = time.monotonic() + self.timeout
        _retry_io(lambda: self.path.parent.mkdir(parents=True, exist_ok=True), deadline)
        with _locked(self.path.with_name(self.path.name + ".lock"), deadline):
            state = self._read(deadline)
            before = canonical(state)
            if action is None:
                return state
            result = action(state)
            if canonical(state) != before:
                state["revision"] += 1
                self._write(state, deadline)
            return {"revision": state["revision"], **result}

    def begin(self, payload):
        value = normalize_begin(payload)
        return self._transaction(lambda state: _begin(state, value))

    def page(self, payload, scan_id=None):
        if scan_id is not None:
            payload = normalize_export_page(payload, scan_id)
        value = normalize_page(payload)
        return self._transaction(lambda state: _page(state, value))

    def review(self, payload):
        value = normalize_review(payload)
        return self._transaction(lambda state: _review(state, value))

    def baseline(self, payload, scan_id):
        string(scan_id, "scan_id")
        return self._transaction(lambda state: _baseline(state, payload, scan_id))

    def pending(self):
        return pending_report(self._transaction())

    def coverage(self):
        return coverage_report(self._transaction())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("begin", "page", "review", "baseline", "pending", "coverage"))
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE, help="local ledger JSON path")
    parser.add_argument("--input", type=str, help="normalized JSON file; - reads stdin")
    parser.add_argument("--scan-id", help="required for baseline; with page, adapt a retained discovery-pages export")
    parser.add_argument("--timeout", type=float, default=5.0, help="one operation's lock and file retry deadline (0 < seconds <= 60)")
    args = parser.parse_args(argv)
    try:
        ledger = Ledger(args.state, args.timeout)
        if args.command in ("pending", "coverage"):
            if args.input or args.scan_id:
                raise LedgerError("read commands do not accept --input or --scan-id")
            output = getattr(ledger, args.command)()
        else:
            if not args.input:
                raise LedgerError("mutation requires --input")
            payload = json.loads(sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8-sig"))
            if not isinstance(payload, dict):
                raise LedgerError("input must be a JSON object")
            if args.command == "baseline":
                if not args.scan_id:
                    raise LedgerError("baseline requires --scan-id")
                output = ledger.baseline(payload, args.scan_id)
            elif args.command == "page":
                output = ledger.page(payload, args.scan_id)
            else:
                if args.scan_id:
                    raise LedgerError("scan_id is part of the normalized input for this command")
                output = getattr(ledger, args.command)(payload)
        print(json.dumps(output, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))
        return 0
    except (LedgerError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

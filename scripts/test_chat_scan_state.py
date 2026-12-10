"""Focused ledger invariants, using temporary local fixtures and real processes."""

from __future__ import annotations

from copy import deepcopy
import errno
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from chat_scan_state import (Ledger, LedgerError, _locked, fingerprint, main,
                             normalize_page, normalize_review, scope, version)

SCOPE = {"source": "codex", "host_id": "local", "archived": False, "project_id": None}
T0 = "2026-12-05T21:00:00Z"
T1 = "2026-12-05T21:01:00Z"
T2 = "2026-12-05T21:02:00Z"
T3 = "2026-12-05T21:03:00Z"


def begin(scan_id="scan", started_at=T0, source=None):
    return {"scope": deepcopy(source or SCOPE), "scan_id": scan_id, "started_at": started_at}


def page(cursor=None, next_cursor=None, rows=None, scan_id="scan", source=None, observed_at=T1, **kwargs):
    return {"scope": deepcopy(source or SCOPE), "scan_id": scan_id, "observed_at": observed_at,
            "cursor": cursor, "next_cursor": next_cursor,
            "threads": [{"id": "chat", "updated_at": 10}] if rows is None else rows, **kwargs}


def review(updated=10, complete=False, review_id="r1", source=None, observed_at=T1, **kwargs):
    return {"scope": deepcopy(source or SCOPE), "thread_id": "chat", "review_id": review_id,
            "version": {"updated_at": updated}, "observed_at": observed_at, "reviewed_at": T3,
            "actual_review": True, "turn_cursor": None, "next_turn_cursor": None,
            "truncated": not complete, "history_complete": complete, "complete": complete,
            "turns": [{"turn_id": "turn", "observed_item_ids": ["item"],
                       "reviewed_item_ids": ["item"] if complete else [], "truncated_item_ids": [],
                       "item_cursor": None, "next_item_cursor": None}], **kwargs}


def _writer(path, gate, index, count, shared=False):
    gate.wait(15)
    ledger = Ledger(path, timeout=20)
    for j in range(count):
        unique = f"worker-{index}-{j}"
        tid = "chat" if shared else unique
        updated = 10 if shared else index * count + j
        ledger.begin(begin(unique, T0))
        ledger.page(page(scan_id=unique, rows=[{"id": tid, "updated_at": updated}]))
        evidence = review(review_id=unique)
        if shared:
            evidence["turns"][0]["turn_id"] = unique
            evidence["turns"][0]["observed_item_ids"] = [unique]
        ledger.review({**evidence, "thread_id": tid, "version": {"updated_at": updated}})


def _lock_owner(lock_path, ready):
    with _locked(Path(lock_path), time.monotonic() + 10):
        ready.set()
        time.sleep(30)


def _windows_sharing_owner(path, share_mode, ready, release):
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(path, 0x80000000, share_mode, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        ready.set()
        release.wait(15)
    finally:
        kernel.CloseHandle(handle)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="chat-scan-test-")
        self.path = Path(self.temp.name) / "state.json"
        self.ledger = Ledger(self.path)
        self.ledger.begin(begin())

    def tearDown(self):
        self.temp.cleanup()

    def current(self):
        return self.ledger.coverage()["sources"][0]["latest_scans"][0]

    def pending_version(self):
        return self.ledger.pending()["chats"][0]["pending_versions"][0]

    def assert_unchanged_failure(self, action):
        before = self.path.read_bytes()
        with self.assertRaises((LedgerError, KeyError, TypeError)):
            action()
        self.assertEqual(before, self.path.read_bytes())

    def test_source_host_archive_project_and_null_separate_cursors_and_ids(self):
        scopes = [SCOPE, {**SCOPE, "source": "chatgpt"}, {**SCOPE, "host_id": "durable"},
                  {**SCOPE, "host_id": None}, {**SCOPE, "host_id": "null"},
                  {**SCOPE, "archived": True}, {**SCOPE, "archived": None},
                  {**SCOPE, "project_id": "project-a"}]
        for index, src in enumerate(scopes):
            self.ledger.begin(begin(source=src))
            self.ledger.page(page(source=src, next_cursor=f"opaque:{index}/+= \"\\"))
        coverage = self.ledger.coverage()
        self.assertEqual(8, coverage["scope_count"])
        self.assertEqual(8, self.ledger.pending()["pending_count"])
        for src in coverage["sources"]:
            index = scopes.index(src["scope"])
            self.assertEqual(f"opaque:{index}/+= \"\\", src["latest_scans"][0]["next_request"]["cursor"])
            self.assertEqual(fingerprint(src["scope"]), src["source_fingerprint"])
        self.ledger.review(review(complete=True))
        self.assertEqual(7, self.ledger.pending()["pending_count"])

    def test_scope_requires_explicit_filters_and_does_not_coerce(self):
        for bad in ({"source": "codex"}, {**SCOPE, "archived": "false"}, {**SCOPE, "host_id": ""},
                    {**SCOPE, "project_id": ""}, {**SCOPE, "unexpected": True}):
            with self.subTest(bad=bad), self.assertRaises(LedgerError):
                scope(bad)

    def test_version_normalizes_epoch_iso_fraction_and_rejects_invalid_values(self):
        self.assertEqual(version({"updated_at": 10}), version({"updated_at": "1970-01-01T00:00:10Z"}))
        self.assertEqual(version({"updated_at": 10}), version({"updated_at": 10.0}))
        self.assertEqual("10.123", version({"updated_at": "1970-01-01T01:00:10.123+01:00"})["updated_at"])
        for val in (True, float("nan"), "Infinity", "2026-12-05T21:00:00", [], {}):
            with self.subTest(value=val), self.assertRaises(LedgerError):
                version({"updated_at": val})

    def test_discovery_and_status_do_not_count_as_review_and_text_is_dropped(self):
        payload = page(rows=[{"id": "chat", "updated_at": 10, "status": "complete", "title": "SECRET TITLE",
                              "conversation_text": "SECRET CONVERSATION"}])
        self.ledger.page(payload)
        self.assertEqual("unreviewed_activity", self.pending_version()["reason"])
        self.assertTrue(self.current()["complete"])
        text = self.path.read_text()
        self.assertNotIn("SECRET", text)
        self.assertNotIn("status\": \"complete", text)

    def test_complete_review_and_identical_replay_skip_unchanged_chat(self):
        p = page()
        self.ledger.page(p)
        r = review(complete=True)
        self.ledger.review(r)
        revision = self.ledger.pending()["revision"]
        self.ledger.page(p)
        self.ledger.review(r)
        self.assertEqual(revision, self.ledger.pending()["revision"])
        self.assertEqual(0, self.ledger.pending()["pending_count"])
        self.ledger.begin(begin("next", T2))
        self.ledger.page(page(scan_id="next", observed_at=T2))
        self.assertEqual(0, self.ledger.pending()["pending_count"])

    def test_newer_activity_survives_delayed_review_and_older_page(self):
        self.ledger.page(page())
        self.ledger.begin(begin("new", T2))
        self.ledger.page(page(scan_id="new", rows=[{"id": "chat", "updated_at": 20}], observed_at=T2))
        self.ledger.review(review(complete=True))  # Late result for version 10.
        self.ledger.page(page(cursor="old-page", rows=[{"id": "chat", "updated_at": 5}], observed_at=T0))
        self.assertEqual("20", self.pending_version()["version"]["updated_at"])
        self.assertEqual("new", self.current()["scan_id"])
        self.ledger.review(review(20, complete=True, review_id="new-review", observed_at=T2))
        self.assertEqual(0, self.ledger.pending()["pending_count"])

    def test_review_observation_can_expose_newer_version_than_discovery(self):
        self.ledger.page(page())
        self.ledger.review(review(11))
        self.assertEqual("11", self.pending_version()["version"]["updated_at"])
        self.assertFalse(self.pending_version()["discovered"])
        self.assertEqual("partial_review", self.pending_version()["reason"])

    def test_equal_timestamp_changed_tokens_remain_independently_pending(self):
        self.ledger.page(page(rows=[{"id": "chat", "updated_at": 10, "activity_token": "a"},
                                    {"id": "chat", "updated_at": 10, "activity_token": "b"}]))
        self.ledger.review({**review(complete=True), "version": {"updated_at": 10, "activity_token": "a"}})
        versions = self.ledger.pending()["chats"][0]["pending_versions"]
        self.assertEqual(1, len(versions))
        self.assertEqual("b", versions[0]["version"]["activity_token"])

    def test_unknown_version_never_silently_skips(self):
        self.ledger.page(page(rows=[{"id": "chat", "updated_at": None}]))
        self.ledger.review(review(None))
        self.assertEqual("unknown_activity_version", self.pending_version()["reason"])
        self.assert_unchanged_failure(lambda: self.ledger.review(review(None, complete=True, review_id="bad")))

    def test_partial_review_keeps_exact_cursors_and_item_checkpoints(self):
        r = review(next_turn_cursor="opaque turns", turns=[{"turn_id": "turn", "observed_item_ids": ["a", "a", "b"],
                   "reviewed_item_ids": ["a"], "truncated_item_ids": ["b"], "item_cursor": "request items",
                   "next_item_cursor": "opaque items"}])
        self.ledger.review(r)
        self.ledger.review(r)
        pending = self.pending_version()
        self.assertEqual(["a"], pending["turn_progress"][0]["reviewed_item_ids"])
        self.assertEqual(["b"], pending["turn_progress"][0]["unreviewed_item_ids"])
        self.assertEqual(["b"], pending["turn_progress"][0]["unresolved_truncated_item_ids"])
        self.assertEqual("opaque turns", pending["review_slices"][0]["next_turn_cursor"])
        self.assertEqual("opaque items", pending["review_slices"][0]["item_cursors"][0]["next_item_cursor"])
        self.assertEqual(1, len(pending["review_slices"]))

    def test_later_full_item_review_resolves_truncation_without_erasing_other_ids(self):
        r = review(turns=[{"turn_id": "turn", "observed_item_ids": ["a", "b"], "reviewed_item_ids": ["a"],
                          "truncated_item_ids": ["b"], "item_cursor": None, "next_item_cursor": "older"}])
        self.ledger.review(r)
        r2 = review(review_id="r2", turns=[{"turn_id": "turn", "observed_item_ids": ["b"], "reviewed_item_ids": ["b"],
                                          "item_cursor": "older", "next_item_cursor": None}])
        self.ledger.review(r2)
        progress = self.pending_version()["turn_progress"][0]
        self.assertEqual(["a", "b"], progress["reviewed_item_ids"])
        self.assertEqual([], progress["unresolved_truncated_item_ids"])
        self.assertEqual(1, self.ledger.pending()["pending_count"])  # No full history attestation.

    def test_complete_review_rejects_truncation_missing_cursors_and_unread_items(self):
        base = review(complete=True)
        bad_values = [{**base, "truncated": True}, {**base, "history_complete": False},
                      {**base, "turn_cursor": "not-root"}, {**base, "next_turn_cursor": "more"},
                      {**base, "actual_review": False}, {**base, "turns": []}]
        for changes in ({"reviewed_item_ids": []}, {"next_item_cursor": "more"}, {"item_cursor": "middle"},
                        {"truncated_item_ids": ["item"]}):
            bad_values.append({**base, "turns": [{**base["turns"][0], **changes}]})
        for bad in bad_values:
            with self.subTest(bad=bad):
                self.assert_unchanged_failure(lambda: self.ledger.review(bad))
        self.ledger.review({**base, "turns": [], "empty_history_verified": True})
        self.assertEqual(0, self.ledger.pending()["pending_count"])

    def test_review_ids_are_immutable_and_text_never_stored(self):
        r = review(turns=[{**review()["turns"][0], "text": "SECRET MESSAGES"}], text="SECRET MESSAGES")
        self.ledger.review(r)
        self.assertNotIn("SECRET", self.path.read_text())
        self.assert_unchanged_failure(lambda: self.ledger.review({**r, "next_turn_cursor": "different"}))

    def test_new_items_in_same_version_are_pending_and_old_slices_do_not_revoke_later_full(self):
        self.ledger.review(review(complete=True))
        new_slice = review(review_id="new-slice", observed_at=T2,
                           turns=[{"turn_id": "turn", "observed_item_ids": ["item", "new"],
                                   "reviewed_item_ids": ["item"], "item_cursor": None, "next_item_cursor": None}])
        self.ledger.review(new_slice)
        self.assertEqual(["new"], self.pending_version()["turn_progress"][0]["unreviewed_item_ids"])
        full = review(complete=True, review_id="full-later", observed_at=T3,
                      turns=[{"turn_id": "turn", "observed_item_ids": ["item", "new"],
                              "reviewed_item_ids": ["item", "new"], "item_cursor": None, "next_item_cursor": None}])
        self.ledger.review(full)
        self.ledger.review(review(review_id="delayed", observed_at=T0))
        self.assertEqual(0, self.ledger.pending()["pending_count"])

    def test_newer_unknown_truncated_slice_cannot_hide_behind_old_full_flag(self):
        self.ledger.review(review(complete=True))
        self.ledger.review(review(review_id="later", observed_at=T2))
        self.assertEqual(1, self.ledger.pending()["pending_count"])

    def test_begin_before_network_work_is_incomplete_and_missing_cursor_not_end(self):
        self.assertFalse(self.current()["complete"])
        self.assertEqual({"scan_id": "scan", "cursor": None}, self.current()["next_request"])
        missing = page()
        del missing["next_cursor"]
        self.assert_unchanged_failure(lambda: self.ledger.page(missing))
        self.assertFalse(self.current()["complete"])

    def test_requires_explicit_begin_and_all_or_nothing_page_validation(self):
        self.assert_unchanged_failure(lambda: self.ledger.page(page(scan_id="unknown")))
        self.assert_unchanged_failure(lambda: self.ledger.page(page(rows=[{"id": "good", "updated_at": 1}, {"id": "bad"}])))
        self.assertEqual(0, self.ledger.pending()["chat_count"])

    def test_out_of_order_pages_missing_middle_and_replay_no_duplication(self):
        last = page(cursor="two", rows=[], next_cursor=None)
        self.ledger.page(last)
        self.ledger.page(page(next_cursor="one"))
        self.assertFalse(self.current()["complete"])
        self.assertEqual("one", self.current()["next_request"]["cursor"])
        self.assertIn("unlinked_pages", self.current()["issues"])
        self.ledger.page(page(cursor="one", next_cursor="two"))
        self.ledger.page(last)
        self.assertTrue(self.current()["complete"])
        self.assertTrue(self.current()["page_chain_verified"])
        self.assertEqual(3, self.current()["pages_covered"])
        self.assertEqual(1, self.ledger.pending()["chat_count"])

    def test_error_and_incomplete_page_only_resolve_after_successful_retry(self):
        self.ledger.page(page(next_cursor="retry"))
        self.ledger.page(page(cursor="retry", status="error", error_code="timeout", rows=[]))
        self.assertEqual("retry", self.current()["next_request"]["cursor"])
        self.assertIn("failed_or_incomplete_page", self.current()["issues"])
        self.ledger.page(page(cursor="retry", status="incomplete", rows=[{"id": "partial", "updated_at": 9}]))
        self.assertFalse(self.current()["complete"])
        self.assertEqual(2, self.ledger.pending()["chat_count"])
        self.ledger.page(page(cursor="retry", rows=[]))
        self.assertTrue(self.current()["complete"])
        self.assertEqual(2, self.current()["failed_attempts_recorded"])

    def test_conflicting_pages_cycles_and_orphans_never_claim_complete(self):
        self.ledger.page(page())
        self.ledger.page(page(next_cursor="different", rows=[{"id": "new", "updated_at": 20}]))
        self.assertIn("conflicting_page_responses", self.current()["issues"])
        self.assertTrue(self.current()["restart_required"])
        self.ledger.begin(begin("cycle", T2))
        self.ledger.page(page(scan_id="cycle", next_cursor="again"))
        self.ledger.page(page(scan_id="cycle", cursor="again", next_cursor="again"))
        self.assertIn("cursor_cycle", self.current()["issues"])
        self.ledger.begin(begin("orphan", T3))
        self.ledger.page(page(scan_id="orphan"))
        self.ledger.page(page(scan_id="orphan", cursor="detached", rows=[]))
        self.assertFalse(self.current()["complete"])
        self.assertTrue(self.current()["restart_required"])

    def test_delayed_old_scan_does_not_replace_new_head_and_unfinished_old_scan_retained(self):
        self.ledger.page(page(next_cursor="keep-me"))
        self.ledger.begin(begin("latest", T2))
        self.ledger.page(page(scan_id="latest"))
        self.ledger.begin(begin("delayed", T0))
        self.ledger.page(page(scan_id="delayed"))
        src = self.ledger.coverage()["sources"][0]
        self.assertEqual("latest", src["latest_scans"][0]["scan_id"])
        self.assertEqual("keep-me", src["older_incomplete_scans"][0]["next_request"]["cursor"])
        self.assertTrue(src["complete"])
        self.assert_unchanged_failure(lambda: self.ledger.begin(begin("latest", T3)))

    def test_tied_new_scans_coverage_ambiguous(self):
        self.ledger.page(page())
        self.ledger.begin(begin("tie", T0))
        self.ledger.page(page(scan_id="tie"))
        src = self.ledger.coverage()["sources"][0]
        self.assertTrue(src["ambiguous_latest_scans"])
        self.assertFalse(src["complete"])

    def test_aggregate_seed_preserves_cursor_and_labels_unproven_page_chain(self):
        payload = {"schema_version": 1, "observed_at": T1, "sources": [{"scope": SCOPE,
                   "pages_fetched": 11, "discovery_complete": False, "next_cursor": "exact opaque baseline cursor",
                   "threads": [{"id": "chat", "updated_at": 10}]}], "reviews": []}
        self.ledger.baseline(payload, "import")
        self.ledger.baseline(payload, "import")
        coverage = self.current()
        self.assertEqual(11, coverage["pages_covered"])
        self.assertFalse(coverage["complete"])
        self.assertFalse(coverage["page_chain_verified"])
        self.assertEqual("exact opaque baseline cursor", coverage["next_request"]["cursor"])
        self.ledger.page(page(scan_id="import", cursor="exact opaque baseline cursor", rows=[]))
        self.assertTrue(self.current()["complete"])
        self.assertEqual(12, self.current()["pages_covered"])
        self.assertFalse(self.current()["page_chain_verified"])
        changed = deepcopy(payload)
        changed["sources"][0]["threads"][0]["updated_at"] = 20
        self.assert_unchanged_failure(lambda: self.ledger.baseline(changed, "import"))

    def test_baseline_partial_review_never_counts_observed_items_as_fully_read(self):
        payload = {"schema_version": 1, "observed_at": "2026-12-05 21:01:00 UTC", "sources": [{"scope": SCOPE,
                   "pages_fetched": 1, "discovery_complete": True, "next_cursor": None,
                   "threads": [{"id": "chat", "updated_at": 10}]}],
                   "reviews": [{"source": "codex", "host_id": "local", "thread_id": "chat", "thread_updated_at": 11,
                                "next_turn_cursor": None, "turns": [{"turn_id": "turn", "observed_item_ids": ["a"], "next_item_cursor": None}]}]}
        self.ledger.baseline(payload, "import")
        self.assertEqual("11", self.pending_version()["version"]["updated_at"])
        self.assertEqual(["a"], self.pending_version()["turn_progress"][0]["unreviewed_item_ids"])
        self.assertTrue(self.pending_version()["review_slices"][0]["truncated"])
        self.assertTrue(self.current()["complete"])
        self.assertFalse(self.current()["page_chain_verified"])
        self.assert_unchanged_failure(lambda: self.ledger.page(page(scan_id="import")))

    def test_retained_page_import_uses_exact_cursor_and_keeps_aggregate_chain_unverified(self):
        seed = {"schema_version": 1, "observed_at": T1, "sources": [{"scope": SCOPE, "pages_fetched": 11,
                "discovery_complete": False, "next_cursor": "opaque:prefix", "threads": []}]}
        self.ledger.baseline(seed, "retained")
        exported = {"schema_version": 1, "scope": SCOPE, "observed_at": T2,
                    "requested_cursor": "opaque:prefix", "next_cursor": "opaque:next", "page_ordinal": 12,
                    "discovery_complete": False, "threads": [{"id": "chat", "updated_at": 1}]}
        self.ledger.page(exported, "retained")
        before = self.path.read_bytes()
        self.ledger.page(exported, "retained")
        self.assertEqual(before, self.path.read_bytes())
        scan = self.current()
        self.assertEqual("opaque:next", scan["next_request"]["cursor"])
        self.assertEqual(12, scan["pages_covered"])
        self.assertFalse(scan["page_chain_verified"])
        self.assertFalse(scan["complete"])
        bad = {**exported, "discovery_complete": True}
        self.assert_unchanged_failure(lambda: self.ledger.page(bad, "retained"))
        self.assert_unchanged_failure(lambda: self.ledger.page({**exported, "scan_id": "other"}, "retained"))
        # A missing continuation cannot be mistaken for an observed end.
        self.ledger.page({**exported, "requested_cursor": "opaque:next", "next_cursor": None,
                          "page_ordinal": 13}, "retained")
        self.assertFalse(self.current()["complete"])
        self.assertEqual("opaque:next", self.current()["next_request"]["cursor"])

    def test_retained_page_cli_does_not_need_rewritten_export(self):
        raw = {"schema_version": 1, "scope": SCOPE, "observed_at": T1,
               "requested_cursor": None, "next_cursor": None, "discovery_complete": True,
               "page_ordinal": 1, "threads": [{"id": "chat", "updated_at": 1}]}
        script = Path(__file__).with_name("chat_scan_state.py")
        p = subprocess.run([sys.executable, str(script), "page", "--state", str(self.path),
                            "--scan-id", "scan", "--input", "-"], input=json.dumps(raw),
                           text=True, capture_output=True, check=False)
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertTrue(self.current()["complete"])
        self.assertEqual(1, self.ledger.pending()["pending_count"])

    def test_inconsistent_baseline_missing_cursor_and_ambiguous_review_fail_safely(self):
        payload = {"schema_version": 1, "observed_at": T1, "sources": [{"scope": SCOPE, "pages_fetched": 1,
                   "discovery_complete": True, "next_cursor": "not-end", "threads": []}]}
        self.assert_unchanged_failure(lambda: self.ledger.baseline(payload, "bad"))
        payload["sources"][0].update(discovery_complete=False, next_cursor=None)
        self.ledger.baseline(payload, "gap")
        self.assertTrue(self.current()["restart_required"])
        self.assertFalse(self.current()["complete"])
        ambiguous = deepcopy(payload)
        ambiguous["sources"][0]["threads"] = [{"id": "chat", "updated_at": 1}]
        ambiguous["sources"].append({**deepcopy(ambiguous["sources"][0]), "scope": {**SCOPE, "project_id": "p"}})
        ambiguous["reviews"] = [{"source": "codex", "host_id": "local", "thread_id": "chat"}]
        self.assert_unchanged_failure(lambda: self.ledger.baseline(ambiguous, "ambiguous"))

    def test_zero_page_aggregate_cannot_claim_a_resumable_prefix(self):
        payload = {"schema_version": 1, "observed_at": T1, "sources": [{"scope": SCOPE, "pages_fetched": 0,
                   "discovery_complete": False, "next_cursor": "unproven-prefix", "threads": []}]}
        self.assert_unchanged_failure(lambda: self.ledger.baseline(payload, "zero"))

    def test_sharing_denials_retry_fresh_read_and_atomic_replace_without_losing_prior_data(self):
        real_read = Path.read_text
        real_replace = os.replace
        seen = {"read": 0, "replace": 0}
        def read(path, *args, **kwargs):
            if path == self.path and seen["read"] < 2:
                seen["read"] += 1
                raise PermissionError(errno.EACCES, "simulated sharing denial")
            return real_read(path, *args, **kwargs)
        def replace(*args, **kwargs):
            if seen["replace"] < 2:
                seen["replace"] += 1
                raise PermissionError(errno.EACCES, "simulated sharing denial")
            return real_replace(*args, **kwargs)
        with patch("chat_scan_state.Path.read_text", read), patch("chat_scan_state.os.replace", replace):
            self.ledger.page(page())
        self.assertEqual({"read": 2, "replace": 2}, seen)
        self.assertEqual(1, self.ledger.pending()["chat_count"])
        self.assertEqual(1, len(self.ledger.coverage()["sources"][0]["latest_scans"]))

    def test_persistent_sharing_failure_is_bounded_and_preserves_ledger(self):
        before = self.path.read_bytes()
        short = Ledger(self.path, timeout=0.08)
        start = time.monotonic()
        with patch("chat_scan_state.os.replace", side_effect=PermissionError(errno.EACCES, "sharing denial")):
            with self.assertRaises(LedgerError):
                short.page(page())
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual([], list(self.path.parent.glob("*.tmp")))
        short.page(page())
        self.assertEqual(1, short.pending()["chat_count"])

    @unittest.skipUnless(os.name == "nt", "native Windows file sharing")
    def test_native_windows_read_and_replace_sharing_denials_recover(self):
        ctx = multiprocessing.get_context("spawn")
        for share_mode in (0, 1):  # Deny read; then allow read but deny replace/delete.
            ready, release = ctx.Event(), ctx.Event()
            process = ctx.Process(target=_windows_sharing_owner, args=(str(self.path), share_mode, ready, release))
            process.start()
            timer = None
            try:
                self.assertTrue(ready.wait(10))
                timer = threading.Timer(0.2, release.set)
                timer.start()
                start = time.monotonic()
                self.ledger.page(page(cursor=f"native-{share_mode}", rows=[{"id": f"shared-{share_mode}", "updated_at": 1}]))
                self.assertGreaterEqual(time.monotonic() - start, 0.15)
            finally:
                release.set()
                if timer:
                    timer.join(3)
                process.join(10)
                if process.is_alive():
                    process.terminate()
                    process.join(5)
            self.assertEqual(0, process.exitcode)
        self.assertEqual(2, self.ledger.pending()["chat_count"])

    def test_post_replace_verification_failure_replays_without_duplicate_or_loss(self):
        with patch("chat_scan_state.Path.read_bytes", side_effect=PermissionError(errno.EACCES, "sharing denial")):
            with self.assertRaisesRegex(LedgerError, "may have committed"):
                Ledger(self.path, timeout=0.08).page(page())
        state = json.loads(self.path.read_text())
        self.assertEqual(2, state["revision"])
        self.ledger.page(page())
        self.assertEqual(2, self.ledger.pending()["revision"])
        self.assertEqual(1, self.ledger.pending()["chat_count"])

    def test_corrupt_json_or_schema_never_resets_or_overwrites(self):
        for data in (b'{"partial":', b'{"schema_version": 99, "revision": 1, "sources": {}}'):
            self.path.write_bytes(data)
            with self.assertRaises(LedgerError):
                self.ledger.begin(begin("other"))
            self.assertEqual(data, self.path.read_bytes())

    def test_os_lock_timeout_and_owner_death_release_without_stealing(self):
        ctx = multiprocessing.get_context("spawn")
        ready = ctx.Event()
        process = ctx.Process(target=_lock_owner, args=(str(self.path) + ".lock", ready))
        process.start()
        try:
            self.assertTrue(ready.wait(10))
            before = self.path.read_bytes()
            with self.assertRaises(LedgerError):
                Ledger(self.path, timeout=0.1).page(page())
            self.assertTrue(process.is_alive())
            self.assertEqual(before, self.path.read_bytes())
        finally:
            process.terminate()
            process.join(10)
        self.assertFalse(process.is_alive())
        self.ledger.page(page())
        self.assertTrue(self.current()["complete"])

    def test_concurrent_processes_do_not_lose_discovery_or_reviews(self):
        ctx = multiprocessing.get_context("spawn")
        gate = ctx.Event()
        workers, count = 4, 6
        processes = [ctx.Process(target=_writer, args=(str(self.path), gate, index, count)) for index in range(workers)]
        for process in processes:
            process.start()
        gate.set()
        try:
            for process in processes:
                process.join(35)
            self.assertEqual([0] * workers, [process.exitcode for process in processes])
        finally:
            for process in processes:
                if process.is_alive():
                    process.terminate()
                    process.join(5)
        pending = self.ledger.pending()
        self.assertEqual(workers * count, pending["chat_count"])
        self.assertEqual(workers * count, pending["pending_count"])
        self.assertTrue(all(c["pending_versions"][0]["reason"] == "partial_review" for c in pending["chats"]))
        state = json.loads(self.path.read_text())
        source = state["sources"][fingerprint(SCOPE)]
        self.assertEqual(1 + workers * count, len(source["scans"]))
        self.assertEqual(1 + 3 * workers * count, state["revision"])

    def test_concurrent_same_chat_slices_merge_without_duplicate_or_lost_ids(self):
        ctx = multiprocessing.get_context("spawn")
        gate = ctx.Event()
        workers, count = 4, 4
        processes = [ctx.Process(target=_writer, args=(str(self.path), gate, i, count, True)) for i in range(workers)]
        for process in processes:
            process.start()
        gate.set()
        try:
            for process in processes:
                process.join(35)
            self.assertEqual([0] * workers, [process.exitcode for process in processes])
        finally:
            for process in processes:
                if process.is_alive():
                    process.terminate()
                    process.join(5)
        pending = self.pending_version()
        self.assertEqual(workers * count, len(pending["review_slices"]))
        self.assertEqual(workers * count, len(pending["turn_progress"]))
        self.assertEqual({f"worker-{i}-{j}" for i in range(workers) for j in range(count)},
                         {turn["unreviewed_item_ids"][0] for turn in pending["turn_progress"]})
        self.assertEqual(1, self.ledger.pending()["chat_count"])

    def test_cli_mutation_read_stdin_and_error_exit(self):
        script = Path(__file__).with_name("chat_scan_state.py")
        p = subprocess.run([sys.executable, str(script), "page", "--state", str(self.path), "--input", "-"],
                           input=json.dumps(page()), text=True, capture_output=True, check=False)
        self.assertEqual(0, p.returncode, p.stderr)
        p = subprocess.run([sys.executable, str(script), "pending", "--state", str(self.path)],
                           text=True, capture_output=True, check=False)
        self.assertEqual(1, json.loads(p.stdout)["pending_count"])
        p = subprocess.run([sys.executable, str(script), "page", "--state", str(self.path), "--input", "-"],
                           input="{}", text=True, capture_output=True, check=False)
        self.assertEqual(2, p.returncode)
        self.assertIn("error", json.loads(p.stderr))
        self.assertEqual("", p.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)

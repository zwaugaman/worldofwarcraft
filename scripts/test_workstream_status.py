"""Shared-file status rendering, incomplete records and conservative ownership."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import workstream_status as status


class WorkstreamStatusTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="Workstream status hé ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.directory = self.root / "var/local/workstreams"
        self.now = datetime(2026, 12, 5, 22, tzinfo=timezone.utc)

    def write(self, relative, record):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record), encoding="utf-8-sig")
        os.utime(path, (self.now.timestamp(), self.now.timestamp()))
        return path

    def claim(self, thread, paths, *, state="working", folder="claims", **extra):
        record = {"thread_id": thread, "scope": "A bounded task", "state": state,
                  "owned_paths": paths, "observed_at": self.now.isoformat(), **extra}
        return self.write(f"var/local/workstreams/{folder}/{thread}.json", record)

    def board(self, rows, **extra):
        return self.write("var/local/workstreams/coordination/requests.json",
                          {"schema_version": 1, "updated_at": self.now.isoformat(), "requests": rows, **extra})

    def collect(self):
        return status.collect(self.root, now=self.now)

    def test_real_board_owner_and_next_action_are_visible_without_dumping_evidence(self):
        evidence = self.write("evidence.json", {"ok": True})
        record = {"id": "SDK-001", "title": "Keep the allocated rank", "state": "implementation_observed",
                  "implementation_owner_thread_id": "sdk-owner", "verification_owner_thread_id": "verifier",
                  "next_action": "Stage a candidate, then verify the native result.",
                  "acceptance": ["Source and native checks remain separate."],
                  "evidence": [{"path": str(evidence), "sha256": "recorded-not-rechecked"}]}
        self.board([record], coordinator_thread_id="coordinator")
        report = self.collect()
        rendered = status.render(report)
        self.assertIn("owner=sdk-owner", rendered)
        self.assertIn(record["next_action"], rendered)
        self.assertIn("Evidence: 1 recorded", rendered)
        self.assertNotIn("recorded-not-rechecked", rendered)
        self.assertEqual(report["requests"], [record])
        self.assertEqual(report["request_board_metadata"]["coordinator_thread_id"], "coordinator")
        self.assertEqual(report["evidence_gaps"], [])

    def test_recorded_roles_do_not_become_implementation_assignments(self):
        record = {"id": "SDK-AUDIT", "implementation_owner_thread_id": None,
                  "audit_owner_thread_id": "auditor", "verification_owner_thread_id": "verifier",
                  "integration_owner_thread_id": "integrator", "runtime_owner_thread_id": "realm-owner",
                  "routed_to_thread_id": "routing-destination",
                  "proposed_audit_owner_thread_id": "unaccepted-auditor"}
        self.board([record])
        report = self.collect()
        rendered = status.render(report)
        self.assertIn("SDK-AUDIT [unspecified] owner=unassigned", rendered)
        self.assertIn("Audit owner: auditor", rendered)
        self.assertIn("Verification owner: verifier", rendered)
        self.assertIn("Integration owner: integrator", rendered)
        self.assertIn("Runtime owner: realm-owner", rendered)
        self.assertIn("Routed to: routing-destination", rendered)
        self.assertNotIn("unaccepted-auditor", rendered)
        self.assertEqual(report["requests"], [record])

    def test_audit_owner_is_not_inferred_from_historical_or_proposed_roles(self):
        record = {"id": "PROPOSED", "audit_owner_thread_id": None,
                  "initial_static_audit_owner_thread_id": "historical-auditor",
                  "proposed_audit_owner_thread_id": "proposed-auditor",
                  "integration_owner_thread_id": ""}
        self.board([record])
        report = self.collect()
        rendered = status.render(report)
        self.assertIn("PROPOSED [unspecified] owner=unassigned", rendered)
        self.assertNotIn("Audit owner:", rendered)
        self.assertNotIn("Integration owner:", rendered)
        self.assertNotIn("historical-auditor", rendered)
        self.assertNotIn("proposed-auditor", rendered)
        self.assertEqual(report["requests"], [record])

    def test_coordinator_artifacts_are_not_claims(self):
        thread = "01a2481a-cca2-74c2-a9b7-a58fefb7bf4d"
        self.claim(thread, ["scripts/one.py"], folder="coordination")
        self.write("var/local/workstreams/coordination/inventory-acceptance.json", {"checks_passed": True})
        self.board([])
        report = self.collect()
        self.assertEqual(len(report["claims"]), 1)
        self.assertEqual(report["notices"], [])

    def test_same_owner_records_are_preserved_without_false_overlap(self):
        thread = "01a2481a-cca2-74c2-a9b7-a58fefb7bf4d"
        self.claim(thread, ["scripts/a.py"])
        self.claim(thread, ["scripts/a.py", "docs/a.md"], folder="coordination")
        report = self.collect()
        self.assertEqual(len(report["claims"]), 2)
        self.assertEqual(report["possible_overlaps"], [])

    def test_directory_case_slashes_and_section_claims_find_possible_conflicts(self):
        self.claim("first", ["azsdk/session/"])
        self.claim("second", ["AZSDK\\session\\act.lua: portal settling only"])
        self.claim("unrelated", ["azsdk/session-other/file.go"])
        self.claim("released", ["azsdk/session/act.lua"], state="released")
        conflicts = self.collect()["possible_overlaps"]
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(set(conflicts[0]["threads"]), {"first", "second"})

    def test_missing_evidence_is_distinct_from_thread_reference_and_success(self):
        self.board([{"id": "empty", "evidence": []},
                    {"id": "missing", "state": "verified", "evidence": [{"path": "gone.json"}]},
                    {"id": "message", "evidence": [{"kind": "thread_message", "thread_id": "peer"}]}])
        report = self.collect()
        self.assertEqual({gap["request_id"] for gap in report["evidence_gaps"]}, {"empty", "missing"})
        self.assertEqual(report["requests"][1]["state"], "verified")
        self.assertIn("contents are not verified", report["basis"])

    def test_stale_records_cannot_be_mistaken_for_verified_live_work(self):
        self.claim("old", [], state="running", observed_at=(self.now - timedelta(hours=2)).isoformat())
        report = self.collect()
        self.assertTrue(report["claims"][0]["stale"])
        self.assertEqual(report["claims"][0]["age_seconds"], 7200)
        self.assertIn("STALE", status.render(report))
        self.assertIn("liveness", report["basis"])

    def test_missing_timezone_and_future_observation_are_explicit(self):
        self.claim("bad-time", [], observed_at="2026-12-05T21:00:00")
        self.claim("future", [], observed_at=(self.now + timedelta(hours=1)).isoformat())
        report = self.collect()
        self.assertEqual({item["level"] for item in report["notices"]}, {"warning", "error"})

    def test_untimestamped_claim_uses_file_mtime_for_age(self):
        self.write("var/local/workstreams/claims/file-only.json",
                   {"thread_id": "file-only", "state": "working", "owned_paths": []})
        report = status.collect(self.root, now=self.now + timedelta(minutes=45))
        claim = report["claims"][0]
        self.assertEqual(claim["timestamp_source"], "file_mtime")
        self.assertEqual(claim["observed_at"], self.now.isoformat())
        self.assertEqual(claim["age_seconds"], 2700)
        self.assertTrue(claim["stale"])
        self.assertEqual(report["notices"], [])

    def test_invalid_claim_does_not_hide_other_owners(self):
        self.claim("valid", ["scripts/valid.py"])
        self.write("var/local/workstreams/claims/wrong-shape.json", [])
        self.claim("wrong-paths", "scripts/not-a-list.py")
        report = self.collect()
        self.assertIn("valid", {item["thread_id"] for item in report["claims"]})
        self.assertEqual(len(report["notices"]), 2)

    def test_json_null_and_invalid_path_claims_are_not_silently_dropped(self):
        self.write("var/local/workstreams/claims/null.json", None)
        self.claim("bad-path", ["scripts/bad\0name.py"])
        self.write("var/local/workstreams/coordination/requests.json", None)
        report = self.collect()
        self.assertEqual(len(report["notices"]), 3)
        self.assertTrue(all(item["level"] == "error" for item in report["notices"]))
        self.assertTrue(report["requests_recorded"])

    def test_id_keyed_requests_and_invalid_rows_remain_distinguishable(self):
        self.board({"A": {"title": "First"}, "B": None})
        report = self.collect()
        self.assertEqual(report["requests"], [{"id": "A", "title": "First"}])
        self.assertEqual(report["notices"][0]["level"], "error")

    def test_missing_board_is_not_a_claim_that_no_requests_exist(self):
        report = self.collect()
        self.assertFalse(report["requests_recorded"])
        self.assertIn("Not recorded yet", status.render(report))

    def test_cli_from_another_directory_is_read_only_and_json_is_lossless(self):
        self.claim("owner", ["scripts/task.py"], custom_field={"preserve": True})
        self.board([{"id": "request", "title": "A request", "custom_gate": "keep this"}])
        before = {path.relative_to(self.root): hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in self.root.rglob("*") if path.is_file()}
        result = subprocess.run([sys.executable, str(Path(status.__file__).resolve()),
                                 "--root", str(self.root), "--json"], cwd=self.root.parent,
                                capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["claims"][0]["record"]["custom_field"], {"preserve": True})
        self.assertEqual(report["requests"][0]["custom_gate"], "keep this")
        after = {path.relative_to(self.root): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_cli_reports_partially_written_json_and_returns_nonzero(self):
        path = self.board([])
        path.write_text('{"requests": [', encoding="utf-8")
        result = subprocess.run([sys.executable, str(Path(status.__file__).resolve()),
                                 "--root", str(self.root), "--json"],
                                capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["requests_recorded"])
        self.assertIn("Cannot read JSON", report["notices"][0]["message"])


if __name__ == "__main__":
    unittest.main()

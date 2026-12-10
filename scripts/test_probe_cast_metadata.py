import copy
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import probe_cast_metadata as probe


def metadata():
    return {"schema_version": 1, "character": "Branwyn", "samples": [
        {"requested_id": spell_id, "info": {"id": spell_id, "cast_ms": duration,
         "cast_time_raw_ms": raw, "cast_time_special": special}}
        for spell_id, duration, raw, special in [
            (75, 0, -1000000, True), (1510, 0, -1000000, True),
            (1978, 0, -1000000, True), (3044, 0, -1000000, True),
            (19434, 0, -1000000, True), (133, 1500, 1500, False),
            (78, 0, 0, False), (5019, 0, 0, False)]]}


class CastMetadataAuditTests(unittest.TestCase):
    def test_signed_special_and_ordinary_metadata_pass(self):
        self.assertEqual(probe.audit_metadata(metadata(), "Branwyn"), [])

    def test_legacy_overflow_and_missing_fields_do_not_pass(self):
        value = metadata()
        info = value["samples"][0]["info"]
        info["cast_ms"] = 4293967296
        del info["cast_time_raw_ms"], info["cast_time_special"]
        self.assertEqual(len(probe.audit_metadata(value, "Branwyn")), 3)

    def test_normal_cast_time_and_types_are_verified(self):
        for index, key, invalid in ((5, "cast_ms", 0), (0, "cast_time_special", 1),
                                     (6, "cast_ms", False), (0, "id", 5019)):
            with self.subTest(index=index, key=key):
                value = metadata()
                value["samples"][index]["info"][key] = invalid
                self.assertTrue(probe.audit_metadata(value, "Branwyn"))

    def test_missing_duplicate_and_wrong_character_are_failures(self):
        value = metadata()
        value["samples"][1] = copy.deepcopy(value["samples"][0])
        errors = probe.audit_metadata(value, "AnotherActor")
        self.assertTrue(any("character" in error for error in errors))
        self.assertTrue(any("duplicate" in error for error in errors))
        self.assertTrue(any("1510: sample missing" in error for error in errors))

    def test_malformed_or_missing_spell_does_not_certify_candidate(self):
        for value in (None, {}, {**metadata(), "schema_version": True}, {"schema_version": 1},
                      {"schema_version": 1, "samples": [None]}):
            self.assertTrue(probe.audit_metadata(value, "Branwyn"))
        value = metadata()
        value["samples"][0]["info"] = None
        self.assertTrue(probe.audit_metadata(value, "Branwyn"))


class CastMetadataTransportTests(unittest.TestCase):
    def setUp(self):
        self.target = {"instance": "default", "scenario": "raid", "character": "Branwyn",
                       "rpc_port": 19080, "process": {"pid": 123, "exe": "candidate.exe"}}
        self.reply = {"jsonrpc": "2.0", "id": 1, "result": {"result": metadata()}}

    def call(self, reply=None, owned=True, listener=123, expected_sha256=None, digests=None):
        with (patch.object(probe, "scenario_target", return_value=copy.deepcopy(self.target)),
              patch.object(probe, "executable_sha256", return_value="a" * 64, side_effect=digests),
              patch.object(probe.lab, "record_owned", return_value=owned,
                           side_effect=owned if isinstance(owned, list) else None),
              patch.object(probe.lab, "listener_pid", return_value=listener,
                           side_effect=listener if isinstance(listener, list) else None),
              patch.object(probe.lab, "local_http", return_value=(200, json.dumps(reply or self.reply).encode())) as request):
            report = probe.probe("default", "raid", "Branwyn", expected_sha256=expected_sha256)
            sent = json.loads(request.call_args.kwargs["body"])
            self.assertEqual(sent["method"], "script.eval")
            self.assertEqual(sent["params"], {"char": "Branwyn", "code": probe.QUERY})
            return report

    def test_report_preserves_observation_and_process(self):
        report = self.call()
        self.assertTrue(report["ok"])
        self.assertEqual(report["observation"], metadata())
        self.assertEqual(report["target"], {**self.target, "executable_sha256": "a" * 64})

    def test_matching_expected_digest_accepts_uppercase(self):
        self.assertTrue(self.call(expected_sha256="A" * 64)["ok"])

    def test_changed_process_or_listener_discards_reply(self):
        for owned, listener in ((False, 123), (True, 456)):
            with self.subTest(owned=owned, listener=listener):
                with self.assertRaisesRegex(RuntimeError, "changed"):
                    self.call(owned=owned, listener=listener)

    def test_changed_process_or_listener_after_query_discards_reply(self):
        for owned, listener in (([True, False], 123), (True, [123, 456])):
            with self.subTest(owned=owned, listener=listener):
                with self.assertRaisesRegex(RuntimeError, "during"):
                    self.call(owned=owned, listener=listener)

    def test_executable_changed_during_query_discards_reply(self):
        with self.assertRaisesRegex(RuntimeError, "executable changed during"):
            self.call(digests=["a" * 64, "b" * 64])

    def test_wrong_executable_digest_does_not_send_query(self):
        with (patch.object(probe, "scenario_target", return_value=copy.deepcopy(self.target)),
              patch.object(probe, "executable_sha256", return_value="a" * 64),
              patch.object(probe.lab, "local_http") as request):
            with self.assertRaisesRegex(RuntimeError, "SHA-256 differs"):
                probe.probe("default", "raid", "Branwyn", expected_sha256="b" * 64)
            request.assert_not_called()

    def test_invalid_digest_is_rejected_before_inspection(self):
        with patch.object(probe, "scenario_target") as target:
            for digest in ("", "a" * 63, "g" * 64, 123):
                with self.subTest(digest=digest):
                    with self.assertRaises(ValueError):
                        probe.probe("default", "raid", "Branwyn", expected_sha256=digest)
            target.assert_not_called()

    def test_rpc_and_script_errors_are_not_success(self):
        for reply in ({"jsonrpc": "2.0", "id": 1, "error": {"message": "busy"}},
                      {"jsonrpc": "2.0", "id": 1, "result": {"script_errors": ["timeout"]}},
                      {"jsonrpc": "2.0", "id": True, "result": {"result": metadata()}}):
            with self.subTest(reply=reply):
                with self.assertRaises(RuntimeError):
                    self.call(reply=reply)

    def test_unexpected_candidate_does_not_send_query(self):
        state = {"rpc_port": 19080}
        plan = {"scenario": {"Agents": [{"Char": "Branwyn"}]}}
        record = {"scenario-raid": {"pid": 123, "exe": str(Path("old.exe").resolve())}}
        with (patch.object(probe.lab, "read_json", side_effect=[state, plan, record]),
              patch.object(probe.lab, "record_owned", return_value=True),
              patch.object(probe.lab, "listener_pid", return_value=123),
              patch.object(probe.lab, "local_http") as request):
            with self.assertRaisesRegex(RuntimeError, "differs"):
                probe.probe("default", "raid", "Branwyn", Path("new.exe"))
            request.assert_not_called()

    def test_invalid_deadline_is_rejected_before_inspection(self):
        for timeout in (0, -1, float("nan"), float("inf"), 31):
            with self.subTest(timeout=timeout):
                with self.assertRaises(ValueError):
                    probe.probe("default", "raid", "Branwyn", timeout=timeout)


class CastMetadataEvidenceTests(unittest.TestCase):
    def test_executable_digest_reads_real_file_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidate.exe"
            path.write_bytes(b"abc")
            self.assertEqual(probe.executable_sha256(path),
                             "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

    def test_success_report_is_saved_and_printed_identically(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evidence" / "report.json"
            stdout = io.StringIO()
            result = {"schema_version": 1, "ok": True, "target": {"executable_sha256": "a" * 64}}
            with patch.object(probe, "probe", return_value=result) as run, redirect_stdout(stdout):
                code = probe.main(["--character", "Branwyn", "--expect-sha256", "a" * 64,
                                   "--output", str(path)])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), json.loads(stdout.getvalue()))
            self.assertEqual(run.call_args.kwargs["expected_sha256"], "a" * 64)

    def test_failed_probe_still_saves_requested_target_and_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            with patch.object(probe, "probe", side_effect=RuntimeError("candidate mismatch")), redirect_stdout(io.StringIO()):
                code = probe.main(["--character", "Branwyn", "--output", str(path)])
            report = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(code, 1)
            self.assertFalse(report["ok"])
            self.assertEqual(report["error"], "candidate mismatch")
            self.assertEqual(report["request"]["character"], "Branwyn")
            self.assertIn("observed_at", report)

    def test_failed_evidence_write_is_not_a_successful_cli_exit(self):
        stdout = io.StringIO()
        with (patch.object(probe, "probe", return_value={"schema_version": 1, "ok": True}),
              patch.object(probe.lab, "write_json", side_effect=PermissionError("locked")),
              redirect_stdout(stdout)):
            code = probe.main(["--character", "Branwyn", "--output", "report.json"])
        report = json.loads(stdout.getvalue())
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])
        self.assertTrue(report["probe_ok"])
        self.assertEqual(report["evidence_write_error"], "locked")


if __name__ == "__main__":
    unittest.main()

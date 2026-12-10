"""Atomic report writes without retaining another complete JSON document."""
import json
from pathlib import Path
import tempfile
import tracemalloc
import unittest
from unittest.mock import patch

import windows_lab as lab


class JsonMemoryTests(unittest.TestCase):
    def test_streamed_output_matches_existing_json_bytes(self):
        values = [None, {"folder": "世界 🌍", "lines": "a\nb\t\"c", "values": [True, False, -0.0, 1e100]},
                  {"actors": [{"name": "Leeroy", "nested": {"t": index}} for index in range(40)]}]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, value in enumerate(values):
                expected, actual = root / "expected.json", root / f"actual-{index}.json"
                expected.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
                lab.write_json(actual, value)
                self.assertEqual(actual.read_bytes(), expected.read_bytes())

    def test_report_encoding_peak_does_not_scale_with_complete_document(self):
        if tracemalloc.is_tracing():
            self.skipTest("An external memory tracer owns the session")
        value = {"events": [{"t": index, "detail": "event-" * 60 + str(index)} for index in range(2000)]}
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            tracemalloc.start()
            try:
                lab.write_json(target, value)
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            self.assertGreater(target.stat().st_size, 500_000)
            self.assertLess(peak, 256 * 1024)
            self.assertEqual(lab.read_json(target), value)

    def test_partial_encoding_failure_preserves_previous_report_and_removes_temp(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            target.write_bytes(b'{"previous": true}\n')
            with self.assertRaises(TypeError):
                lab.write_json(target, {"already_encoded": ["x" * 500] * 200, "unsupported": {1, 2}})
            self.assertEqual(target.read_bytes(), b'{"previous": true}\n')
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_replacement_failure_preserves_previous_report_and_removes_temp(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            target.write_bytes(b'{"previous": true}\n')
            with patch.object(Path, "replace", side_effect=PermissionError("held reader")), \
                    patch.object(lab.time, "monotonic", side_effect=[0, 6]), self.assertRaises(PermissionError):
                lab.write_json(target, {"new": True})
            self.assertEqual(target.read_bytes(), b'{"previous": true}\n')
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()

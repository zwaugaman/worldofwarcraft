"""Focused port-discovery regressions; all IO stays in an owned temporary lab."""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import windows_lab as lab
from scenario import reserve_scenario_ports


class PortDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="scenario-port-discovery-")
        self.root = Path(self.temporary.name).resolve()
        self.assertEqual(self.root.parent, Path(tempfile.gettempdir()).resolve())
        self.assertFalse(Path(self.temporary.name).is_symlink())
        self.addCleanup(self.temporary.cleanup)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.inside_lock = False
        self.locks = []
        self.reads = []
        self.writes = []
        self.probes = []
        self.unavailable = set()
        self.defaults = {"auth": 3724, "world": 8085}
        self.stack.enter_context(patch.object(lab, "DEFAULT_LAB", self.root))
        self.stack.enter_context(patch.object(lab, "DEFAULT_PORTS", self.defaults))
        self.stack.enter_context(patch.object(lab, "file_lock", self.locked))
        self.stack.enter_context(patch.object(lab, "read_json", self.read_json))
        self.stack.enter_context(patch.object(lab, "write_json", self.write_json))
        self.stack.enter_context(patch.object(lab, "port_available", self.port_available))

    def owned_path(self, path):
        path = Path(path).resolve()
        self.assertTrue(path.is_relative_to(self.root))
        return path

    @contextmanager
    def locked(self, path, timeout):
        self.assertEqual(Path(path), self.root / "scenarios" / ".ports.lock")
        self.assertEqual(timeout, 15)
        self.assertFalse(self.inside_lock)
        self.locks.append((str(path), timeout))
        self.inside_lock = True
        try:
            yield
        finally:
            self.inside_lock = False

    def read_json(self, path):
        self.assertTrue(self.inside_lock)
        path = self.owned_path(path)
        self.reads.append(path)
        return json.loads(path.read_text(encoding="utf-8"))

    def write_json(self, path, state):
        self.assertTrue(self.inside_lock)
        path = self.owned_path(path)
        self.writes.append((path, dict(state)))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state), encoding="utf-8")

    def port_available(self, port):
        self.assertTrue(self.inside_lock)
        self.probes.append(port)
        return port not in self.unavailable

    def fixture(self, relative, state):
        path = self.owned_path(self.root / relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state), encoding="utf-8")
        return path

    def reserve(self, initial=None):
        path = self.root / "instances" / "new" / "scenarios" / "candidate" / "state.json"
        return path, reserve_scenario_ports(path, {} if initial is None else initial)

    def test_default_and_named_layouts_reserve_both_rpc_and_viewer(self):
        default = self.fixture("scenarios/default/state.json", {"rpc_port": 19080, "viewer_port": 19083})
        named = self.fixture("instances/other/scenarios/party/state.json", {"rpc_port": 19084, "viewer_port": 19087})
        _, state = self.reserve()
        self.assertEqual((state["rpc_port"], state["viewer_port"]), (19088, 19089))
        self.assertEqual(set(self.reads), {default, named})
        self.assertEqual(len(self.locks), 1)

    def test_default_reservations_and_both_listener_conflicts_survive(self):
        self.defaults["configured_rpc"] = 19080
        self.defaults["configured_viewer"] = 19083
        self.unavailable.update({19084, 19087})
        _, state = self.reserve()
        self.assertEqual((state["rpc_port"], state["viewer_port"]), (19088, 19089))
        self.assertNotIn(19080, self.probes)
        self.assertNotIn(19082, self.probes)
        self.assertIn(19084, self.probes)
        self.assertIn(19086, self.probes)
        self.assertIn(19087, self.probes)
        self.assertEqual(self.probes[-2:], [19088, 19089])

    def test_unrelated_directory_trees_are_not_visited(self):
        self.fixture("scenarios/valid/state.json", {"rpc_port": 19180, "viewer_port": 19181})
        self.fixture("instances/other/scenarios/valid/state.json", {"rpc_port": 19182, "viewer_port": 19183})
        branches = [
            self.root / "tools",
            self.root / "client",
            self.root / "data",
            self.root / "instances" / "other" / "assets",
        ]
        for branch in branches:
            decoy = branch / "nested" / "scenarios" / "poison" / "state.json"
            decoy.parent.mkdir(parents=True, exist_ok=True)
            decoy.write_text("invalid JSON must never be opened", encoding="utf-8")
        original_scandir = os.scandir
        visited = []

        def guarded_scandir(path):
            resolved = Path(path).resolve()
            visited.append(resolved)
            if any(resolved.is_relative_to(branch) for branch in branches):
                raise AssertionError("traversed unrelated directory: " + str(resolved))
            return original_scandir(path)

        with ExitStack() as traversal:
            traversal.enter_context(patch.object(os, "scandir", guarded_scandir))
            # Python 3.13 captures scandir on its globber at import time.
            globber = getattr(Path, "_globber", None)
            if globber is not None:
                traversal.enter_context(patch.object(globber, "scandir", staticmethod(guarded_scandir)))
            _, state = self.reserve()
        self.assertEqual((state["rpc_port"], state["viewer_port"]), (19080, 19081))
        self.assertTrue(visited)
        self.assertFalse(any(p.is_relative_to(branch) for p in visited for branch in branches))
        self.assertEqual(len(self.reads), 2)

    def test_persisted_state_reuse_does_not_scan_probe_or_write(self):
        state = {"rpc_port": 19200, "viewer_port": 19201, "phase": "ready", "marker": "keep"}
        path = self.fixture("instances/new/scenarios/candidate/state.json", state)
        initial = {"rpc_port": 19400, "viewer_port": 19401, "marker": "ignore"}
        with patch.object(Path, "glob", side_effect=AssertionError("reuse attempted discovery")):
            result = reserve_scenario_ports(path, initial)
        self.assertEqual(result, state)
        self.assertEqual(self.reads, [path])
        self.assertEqual(self.probes, [])
        self.assertEqual(self.writes, [])
        self.assertEqual(initial["marker"], "ignore")

    def test_preallocated_initial_state_keeps_legacy_no_write_behavior(self):
        initial = {"rpc_port": 19210, "viewer_port": 19211, "phase": "ready", "marker": "keep"}
        before = dict(initial)
        with patch.object(Path, "glob", side_effect=AssertionError("reuse attempted discovery")):
            path, result = self.reserve(initial)
        self.assertEqual(result, before)
        self.assertEqual(initial, before)
        self.assertIsNot(result, initial)
        self.assertFalse(path.exists())
        self.assertEqual(self.reads + self.probes + self.writes, [])

    def test_new_reservation_preserves_initial_metadata_and_writes_once(self):
        initial = {"phase": "draft", "marker": {"owner": "fixture"}}
        before = json.loads(json.dumps(initial))
        path, result = self.reserve(initial)
        self.assertEqual(initial, before)
        self.assertEqual(result["phase"], "planned")
        self.assertEqual(result["marker"], before["marker"])
        self.assertEqual(result["viewer_port"], result["rpc_port"] + 1)
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.writes[0][0], path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), result)

    def test_original_last_port_pair_is_still_allocatable(self):
        self.unavailable.update(range(19080, 19498))
        _, state = self.reserve()
        self.assertEqual((state["rpc_port"], state["viewer_port"]), (19498, 19499))
        self.assertTrue(all(19080 <= p < 19500 for p in self.probes))

    def test_original_range_exhaustion_does_not_write_state(self):
        self.unavailable.update(range(19080, 19500))
        with self.assertRaisesRegex(RuntimeError, "No free scenario ports"):
            self.reserve({"marker": "keep"})
        self.assertEqual(self.writes, [])
        self.assertEqual(self.probes[-1], 19498)
        self.assertLessEqual(len(self.probes), 420)


if __name__ == "__main__":
    unittest.main()


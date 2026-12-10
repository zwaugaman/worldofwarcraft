"""Resource-map regressions; all fixtures are temporary, with no game commands."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import windows_lab as lab
import workstream_inventory as inventory


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.exe = str(self.root / "fixture.exe")
        self.created = 134409700000000000
        self.identities = {}
        self.listeners = {}

    def write(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def record(self, pid):
        record = {"pid": pid, "exe": self.exe, "created": self.created + pid}
        self.identities[pid] = {"exe": record["exe"], "created": record["created"]}
        return record

    def scenario(self, base="", pid=100, port=19080, actors=("Garwin",)):
        prefix = (base + "/") if base else ""
        self.write(prefix + "processes.json", {"scenario-raid": self.record(pid)})
        self.write(prefix + "scenarios/raid/state.json", {"rpc_port": port, "viewer_port": port + 1})
        self.write(prefix + "scenarios/raid/plan.json", {"scenario": {"Agents": [{"Char": a} for a in actors]}})
        self.write(prefix + "scenarios/raid/clients.json", {"listen": f"127.0.0.1:{port}",
                   "characters": [{"name": a, "password": "do-not-export"} for a in actors]})
        self.listeners[port] = pid

    def named_realm(self, name="raid-b", ports=None):
        self.write(f"instances/{name}/instance.json", {"version": 1, "name": name,
                   "ports": ports or dict(zip(lab.DEFAULT_PORTS, range(20000, 20006)))})

    def collect(self):
        return inventory.collect(self.root, identity_probe=self.identities.get,
                                 listener_probe=lambda: self.listeners)

    def test_same_character_names_in_two_realms_require_qualification(self):
        self.scenario()
        self.named_realm()
        self.scenario("instances/raid-b", pid=200, port=19084)
        result = self.collect()
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["conflicts"], [])
        self.assertEqual([a["name"] for a in result["ambiguous_names"]], ["Garwin"])
        self.assertEqual(inventory.resolve_actor(result, "gArWiN")["status"], "ambiguous")
        resolved = inventory.resolve_actor(result, "Garwin", "raid-b")
        self.assertEqual(resolved["status"], "unique")
        self.assertEqual(resolved["matches"][0]["url"], "http://127.0.0.1:19084/rpc")
        self.assertEqual(resolved["matches"][0]["state"], "verified")

    def test_reused_pid_with_same_executable_is_not_verified(self):
        self.scenario()
        self.identities[100]["created"] += 1
        result = self.collect()
        realm = result["realms"][0]
        self.assertEqual(realm["processes"]["scenario-raid"]["identity_state"], "mismatch")
        self.assertEqual(inventory.resolve_actor(result, "Garwin")["matches"][0]["state"], "identity_unverified")

    def test_listener_must_belong_to_the_exact_recorded_process(self):
        self.scenario()
        self.listeners[19080] = 999
        endpoint = inventory.resolve_actor(self.collect(), "Garwin")["matches"][0]
        self.assertEqual(endpoint["state"], "listener_mismatch")
        self.assertEqual(endpoint["listener_pid"], 999)

    def test_roster_config_port_mismatch_cannot_verify_the_route(self):
        self.scenario()
        self.write("scenarios/raid/clients.json", {"listen": "127.0.0.1:19084",
                   "characters": [{"name": "Garwin"}]})
        result = self.collect()
        endpoint = inventory.resolve_actor(result, "Garwin")["matches"][0]
        self.assertEqual(endpoint["state"], "configuration_mismatch")
        self.assertEqual(endpoint["transport_state"], "verified")
        self.assertIs(endpoint["configured_listen_matches"], False)
        self.assertEqual(result["errors"][0]["error"], "configured_listen_mismatch")
        with patch.object(inventory, "collect", return_value=result), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(inventory.main(["--actor", "Garwin"]), 1)

    def test_default_client_configuration_is_checked_against_manifest_port(self):
        port = lab.DEFAULT_PORTS["clients"]
        self.write("processes.json", {"clients": self.record(101)})
        self.listeners[port] = 101
        self.write("azsdk.json", {"listen": f"127.0.0.1:{port + 1}",
                   "characters": [{"name": "Defaultactor"}]})
        endpoint = inventory.resolve_actor(self.collect(), "Defaultactor")["matches"][0]
        self.assertEqual(endpoint["state"], "configuration_mismatch")
        self.assertEqual(endpoint["transport_state"], "verified")

    def test_remote_or_malformed_listen_is_not_a_verified_local_route(self):
        self.scenario()
        for listen in ("192.0.2.10:19080", "https://name:secret@127.0.0.1:19080",
                       {"port": 19080}, 19080, "127.0.0.1:not-a-port"):
            with self.subTest(listen=listen):
                self.write("scenarios/raid/clients.json", {"listen": listen,
                           "characters": [{"name": "Garwin"}]})
                result = self.collect()
                endpoint = inventory.resolve_actor(result, "Garwin")["matches"][0]
                self.assertEqual(endpoint["state"], "configuration_mismatch")
                self.assertEqual(endpoint["transport_state"], "verified")
                self.assertNotIn("secret", json.dumps(result))

    def test_local_listen_forms_preserve_verified_endpoints(self):
        self.scenario()
        for listen in ("127.0.0.1:19080", "0.0.0.0:19080", ":19080", "localhost:19080"):
            with self.subTest(listen=listen):
                self.write("scenarios/raid/clients.json", {"listen": listen,
                           "characters": [{"name": "Garwin"}]})
                result = self.collect()
                endpoint = inventory.resolve_actor(result, "Garwin")["matches"][0]
                self.assertEqual(endpoint["state"], "verified")
                self.assertIs(endpoint["configured_listen_matches"], True)
                self.assertEqual(result["errors"], [])

    def test_missing_listen_remains_an_unobserved_configuration_check(self):
        self.scenario()
        self.write("scenarios/raid/clients.json", {"characters": [{"name": "Garwin"}]})
        endpoint = inventory.resolve_actor(self.collect(), "Garwin")["matches"][0]
        self.assertIsNone(endpoint["configured_listen_matches"])
        self.assertEqual(endpoint["transport_state"], "verified")

    def test_inaccessible_identity_is_unavailable_not_stopped(self):
        self.scenario()
        self.identities.clear()
        result = self.collect()
        self.assertEqual(result["realms"][0]["processes"]["scenario-raid"]["identity_state"], "unavailable")
        self.assertEqual(inventory.resolve_actor(result, "Garwin")["matches"][0]["state"], "identity_unverified")

    def test_missing_listener_does_not_infer_logged_out_or_dead_actors(self):
        self.scenario()
        self.listeners.clear()
        endpoint = inventory.resolve_actor(self.collect(), "Garwin")["matches"][0]
        self.assertEqual(endpoint["actors"], ["Garwin"])
        self.assertEqual(endpoint["state"], "no_listener")
        self.assertNotIn("alive", endpoint)
        self.assertNotIn("online", endpoint)

    def test_native_listener_failure_remains_unknown(self):
        self.scenario()
        result = inventory.collect(self.root, identity_probe=self.identities.get,
                                   listener_probe=Mock(side_effect=OSError("unavailable")))
        self.assertEqual(inventory.resolve_actor(result, "Garwin")["matches"][0]["state"], "listener_unknown")
        self.assertEqual(result["errors"][0]["source"], "native_listeners")

    def test_invalid_manifest_does_not_hide_other_realms(self):
        self.scenario()
        self.write("instances/broken/instance.json", {"ports": {"world": "bad"}})
        self.assertEqual(len(self.collect()["errors"]), 1)
        self.assertEqual(inventory.resolve_actor(self.collect(), "Garwin")["status"], "unique")

    def test_partial_state_is_explicit_and_other_endpoints_survive(self):
        self.scenario()
        self.write("scenarios/unfinished/plan.json", {"scenario": {"Agents": [{"Char": "Pending"}]}})
        path = self.root / "scenarios/unfinished/state.json"
        path.write_text('{"rpc_port":', encoding="utf-8")
        result = self.collect()
        self.assertTrue(result["errors"])
        self.assertEqual(inventory.resolve_actor(result, "Garwin")["status"], "unique")
        self.assertEqual(inventory.resolve_actor(result, "Pending")["status"], "not_found")

    def test_overlap_of_port_declarations_is_reported_even_when_inactive(self):
        self.scenario(port=lab.DEFAULT_PORTS["clients"])
        result = self.collect()
        conflicts = [c for c in result["conflicts"] if c["kind"] == "port_configuration_overlap"]
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["port"], lab.DEFAULT_PORTS["clients"])

    def test_same_realm_actor_configurations_are_an_overlap_not_separate_realms(self):
        self.scenario()
        self.write("azsdk.json", {"characters": [{"name": "GARWIN"}]})
        result = self.collect()
        self.assertEqual(result["ambiguous_names"], [])
        self.assertEqual(result["conflicts"][0]["kind"], "actor_configuration_overlap")
        self.assertEqual(inventory.resolve_actor(result, "Garwin", "default")["status"], "ambiguous")

    def test_legacy_approximate_start_time_is_not_exact_verification(self):
        self.scenario()
        record = {"pid": 100, "exe": self.exe,
                  "started": self.identities[100]["created"] / 10_000_000 - 11_644_473_600}
        self.write("processes.json", {"scenario-raid": record})
        result = self.collect()
        self.assertEqual(result["realms"][0]["processes"]["scenario-raid"]["identity_state"], "legacy_match")
        self.assertEqual(inventory.resolve_actor(result, "Garwin")["matches"][0]["state"], "identity_unverified")

    def test_plan_roster_is_labelled_when_client_config_does_not_exist(self):
        self.scenario()
        (self.root / "scenarios/raid/clients.json").unlink()
        result = self.collect()
        self.assertTrue(inventory.resolve_actor(result, "Garwin")["matches"][0]["roster_source"].endswith("plan.json"))

    def test_collection_never_selects_launches_mutates_or_sends_rpc(self):
        self.scenario()
        before = {str(p): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        forbidden = {name: Mock(side_effect=AssertionError(name))
                     for name in ("select_instance", "write_json", "rpc", "run", "spawn", "terminate_owned")}
        with patch.multiple(lab, **forbidden):
            result = self.collect()
        after = {str(p): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertNotIn("do-not-export", json.dumps(result))
        self.assertNotIn("password", json.dumps(result))
        self.assertEqual(lab.INSTANCE, "default")

    def test_one_native_listener_snapshot_and_cached_process_identity(self):
        self.scenario()
        self.write("processes.json", {"scenario-raid": self.record(100), "another-record": self.record(100)})
        identities = Mock(side_effect=self.identities.get)
        listeners = Mock(return_value=self.listeners)
        inventory.collect(self.root, identity_probe=identities, listener_probe=listeners)
        listeners.assert_called_once_with()
        identities.assert_called_once_with(100)

    def test_cli_actor_resolution_exit_codes(self):
        self.scenario()
        result = self.collect()
        with patch.object(inventory, "collect", return_value=result), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(inventory.main(["--actor", "Garwin", "--json"]), 0)
            self.assertEqual(inventory.main(["--actor", "Missing"]), 2)
            self.assertEqual(inventory.main(["--instance", "missing"]), 2)

    def test_nonexistent_root_is_an_error_and_does_not_probe_native_state(self):
        identities, listeners = Mock(), Mock()
        result = inventory.collect(self.root / "missing", identity_probe=identities, listener_probe=listeners)
        self.assertEqual(result["realms"], [])
        self.assertEqual(result["errors"][0]["error"], "lab_directory_unavailable")
        identities.assert_not_called()
        listeners.assert_not_called()
        with patch.object(inventory, "collect", return_value=result), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(inventory.main([]), 1)


if __name__ == "__main__":
    unittest.main()

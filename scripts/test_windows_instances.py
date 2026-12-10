"""Isolation and lifecycle regressions; no game servers are launched here."""

import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import windows_lab as lab


@unittest.skipUnless(os.name == "nt", "Native Windows launcher")
class InstanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        keys = ("DEFAULT_LAB", "INSTANCES", "INSTANCE", "LAB", "SERVER", "BINARIES", "LOGS", "RECORD", "SIM_CLOCK", "PORTS")
        previous = {key: getattr(lab, key) for key in keys}
        self.addCleanup(lambda: [setattr(lab, key, value) for key, value in previous.items()])
        lab.DEFAULT_LAB = Path(self.temp.name)
        lab.INSTANCES = lab.DEFAULT_LAB / "instances"
        lab.BINARIES = lab.DEFAULT_LAB / "server"
        lab.select_instance()

    def test_default_keeps_original_paths_and_ports(self):
        self.assertEqual(lab.LAB, lab.DEFAULT_LAB)
        self.assertEqual(lab.RECORD, lab.DEFAULT_LAB / "processes.json")
        self.assertEqual(lab.PORTS, lab.DEFAULT_PORTS)
        self.assertFalse(lab.INSTANCES.exists())

    def test_names_cannot_escape_or_alias_instance_directories(self):
        for name in ("../other", "a/b", "a\\b", "", ".", "UPPER", "a b", "con", "com1", "nul", "a" * 41):
            with self.subTest(name=name), self.assertRaises(argparse.ArgumentTypeError):
                lab.select_instance(name, create=True)
        self.assertFalse(lab.INSTANCES.exists())

    def test_two_worlds_have_distinct_persistent_ports_and_clocks(self):
        ports = []
        paths = []
        for name, speed in (("slow", 0.5), ("fast", 2)):
            lab.select_instance(name, create=True)
            ports.append(lab.PORTS.copy())
            paths.append((lab.LAB, lab.RECORD, lab.SIM_CLOCK))
            lab.SIM_CLOCK.parent.mkdir(parents=True)
            lab.SIM_CLOCK.write_text(f"LEEROY_SIM_CLOCK_V1 {speed} 100 200")
        self.assertFalse(set(ports[0].values()) & set(ports[1].values()))
        self.assertFalse(set(ports[0].values()) & set(lab.DEFAULT_PORTS.values()))
        self.assertTrue(all(a != b for a, b in zip(*paths)))
        lab.select_instance("slow")
        self.assertEqual(lab.PORTS, ports[0])
        self.assertEqual(lab.clock_state()["speed"], 0.5)
        lab.select_instance("fast")
        self.assertEqual(lab.clock_state()["speed"], 2)

    def test_unknown_status_and_stop_do_not_create_worlds(self):
        for command in ("status", "stop"):
            with self.subTest(command=command), self.assertRaisesRegex(RuntimeError, "Unknown instance"):
                lab.main([command, "--instance", "missing"])
        self.assertFalse(lab.INSTANCES.exists())

    def test_busy_ports_are_skipped_during_allocation(self):
        with patch.object(lab, "port_available", side_effect=lambda port: port != 20000):
            lab.select_instance("next", create=True)
        self.assertNotIn(20000, lab.PORTS.values())

    def test_simultaneous_creations_do_not_allocate_the_same_ports(self):
        source = str(Path(lab.__file__).parent)
        program = ("import json,sys; from pathlib import Path; "
                   "sys.path.insert(0,sys.argv[1]); import windows_lab as lab; "
                   "lab.DEFAULT_LAB=Path(sys.argv[2]); lab.INSTANCES=lab.DEFAULT_LAB/'instances'; "
                   "lab.select_instance(sys.argv[3],create=True); print(json.dumps(lab.PORTS))")
        commands = [[sys.executable, "-c", program, source, self.temp.name, name] for name in ("one", "two")]
        processes = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      text=True, creationflags=subprocess.CREATE_NO_WINDOW) for command in commands]
        try:
            outputs = [process.communicate(timeout=30) for process in processes]
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        for process, (_, error) in zip(processes, outputs):
            self.assertEqual(process.returncode, 0, error)
        self.assertFalse(set(json.loads(outputs[0][0]).values()) & set(json.loads(outputs[1][0]).values()))

    def test_new_instance_resolves_paths_only_after_parent_exists(self):
        resolve = Path.resolve

        def stable_parent(path, *args, **kwargs):
            if path == lab.INSTANCES or path.parent == lab.INSTANCES:
                self.assertTrue(lab.INSTANCES.is_dir(), "resolving a concurrently created Windows ancestor is unstable")
            return resolve(path, *args, **kwargs)

        with patch.object(Path, "resolve", stable_parent):
            lab.select_instance("stable-parent", create=True)
        self.assertTrue((lab.LAB / "instance.json").is_file())

    def test_operation_lock_prevents_two_mutations_of_one_world(self):
        lab.select_instance("locked", create=True)
        with lab.file_lock(lab.LAB / ".operation.lock"):
            with self.assertRaisesRegex(RuntimeError, "Another launcher"):
                with lab.file_lock(lab.LAB / ".operation.lock"):
                    self.fail("The same instance was locked twice")
            with lab.file_lock(lab.LAB / "other.lock"):
                pass

    def test_environment_does_not_inherit_another_world(self):
        with patch.dict(os.environ, {"LEEROY_SIM_CLOCK": "foreign-clock", "LEEROY_SIM_SPEED": "10", "LEEROY_DB_ADDR": "foreign:1234"}):
            lab.select_instance("local", create=True)
            environment = lab.environment(0.5)
            self.assertEqual(environment["LEEROY_DB_ADDR"], f"127.0.0.1:{lab.PORTS['mysql']}")
            self.assertEqual(environment["LEEROY_SIM_CLOCK"], str(lab.SIM_CLOCK))
            self.assertEqual(environment["LEEROY_SIM_SPEED"], "0.5")
            self.assertNotIn("LEEROY_SIM_CLOCK", lab.environment())
            self.assertNotIn("LEEROY_SIM_SPEED", lab.environment())

    def test_sql_uses_selected_database_port(self):
        lab.select_instance("sql", create=True)
        with patch.object(lab, "run", return_value=subprocess.CompletedProcess([], 0, "ok\n")) as run:
            self.assertEqual(lab.sql("SELECT 1"), "ok")
        arguments = run.call_args.args[0]
        self.assertIn(f"--port={lab.PORTS['mysql']}", arguments)
        self.assertEqual(arguments[1], "--no-defaults")

    def test_unowned_port_blocks_start_and_stop_without_control_requests(self):
        lab.select_instance("protected", create=True)
        with patch.object(lab, "check_simulation_start"), \
             patch.object(lab, "listeners", return_value={lab.PORTS["mysql"]: 123}), \
             patch.object(lab, "owned", return_value=False), \
             patch.object(lab, "configure") as configure, \
             patch.object(lab, "soap") as soap, \
             patch.object(lab, "run") as run:
            for operation in (lab.start, lab.stop):
                with self.assertRaisesRegex(RuntimeError, "unowned PID 123"):
                    operation()
            configure.assert_not_called()
            soap.assert_not_called()
            run.assert_not_called()

    def test_soap_port_must_belong_to_the_owned_world(self):
        lab.select_instance("soap", create=True)
        lab.write_json(lab.RECORD, {"world": {"pid": 123, "exe": str(Path(sys.executable).resolve()), "created": 1}})
        with patch.object(lab, "listeners", return_value={lab.PORTS["soap"]: 123}), \
             patch.object(lab, "owned", side_effect=lambda service, snapshot=None: service == "world"):
            lab.preflight_ports()

    def test_reused_pid_is_not_owned_even_with_same_executable(self):
        lab.select_instance("pid", create=True)
        executable = str(Path(sys.executable).resolve())
        lab.write_json(lab.RECORD, {"clients": {"pid": 123, "exe": executable, "created": 111}})
        with patch.object(lab, "process_identity", return_value={"exe": executable, "created": 222}), \
             patch.object(lab, "run") as run:
            self.assertFalse(lab.owned("clients"))
            lab.terminate_owned("clients")
            run.assert_not_called()

    def test_stopped_world_reuses_saved_speed_when_omitted(self):
        lab.select_instance("saved", create=True)
        lab.SIM_CLOCK.parent.mkdir(parents=True)
        lab.SIM_CLOCK.write_text("LEEROY_SIM_CLOCK_V1 2 100 200")
        with patch.dict(os.environ, {}, clear=True), patch.object(lab, "_start") as start, \
             patch.object(lab, "status"), contextlib.redirect_stdout(io.StringIO()):
            lab.main(["start", "--instance", "saved"])
        start.assert_called_once_with(2, mode=None)

    def test_existing_database_is_never_reinitialized(self):
        lab.select_instance("existing", create=True)
        (lab.LAB / "mysql-data/mysql").mkdir(parents=True)
        with patch.object(lab, "run") as run:
            lab.initialize_mysql()
            run.assert_not_called()
        lab.write_json(lab.LAB / "database-ready.json", {})
        with patch.object(lab, "sql") as sql:
            lab.provision_mysql()
            sql.assert_called_once_with("SELECT 1;")

    def test_incomplete_database_is_not_overwritten(self):
        lab.select_instance("partial", create=True)
        data = lab.LAB / "mysql-data"
        data.mkdir()
        (data / "important-file").write_text("keep")
        with patch.object(lab, "run") as run, self.assertRaisesRegex(RuntimeError, "Incomplete MySQL initialization"):
            lab.initialize_mysql()
        run.assert_not_called()
        self.assertEqual((data / "important-file").read_text(), "keep")

    def test_listener_identity_matches_a_real_local_socket(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            self.assertEqual(lab.listener_pid(listener.getsockname()[1]), os.getpid())

    def test_damaged_clock_in_one_instance_does_not_damage_another(self):
        lab.select_instance("broken", create=True)
        lab.SIM_CLOCK.parent.mkdir(parents=True)
        lab.SIM_CLOCK.write_text("damaged clock")
        with self.assertRaisesRegex(RuntimeError, "Invalid simulation clock"):
            lab.clock_state()
        lab.select_instance("healthy", create=True)
        self.assertIsNone(lab.clock_state())

    def test_list_is_read_only_and_restores_selection(self):
        lab.select_instance("listed", create=True)
        with patch.object(lab, "listeners", return_value={}), patch.object(lab, "owned", return_value=False), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            lab.list_instances()
        self.assertEqual([item["instance"] for item in json.loads(output.getvalue())], ["default", "listed"])
        self.assertEqual(lab.INSTANCE, "listed")
        self.assertFalse(lab.RECORD.exists())

    def test_status_uses_one_listener_snapshot_without_network_probes(self):
        lab.select_instance("quiet", create=True)
        with patch.object(lab, "listeners", return_value={}) as listeners, \
             patch.object(lab.socket, "create_connection", side_effect=AssertionError("status contacted a service")):
            self.assertEqual(lab.status_data()["state"], "stopped")
            listeners.assert_called_once()
            listeners.reset_mock()
            with contextlib.redirect_stdout(io.StringIO()):
                lab.list_instances()
            listeners.assert_called_once()

    def test_status_does_not_confuse_an_owned_process_with_a_foreign_listener(self):
        lab.select_instance("conflict", create=True)
        lab.write_json(lab.RECORD, {"world": {"pid": 123, "exe": str(Path(sys.executable).resolve()), "created": 1}})
        with patch.object(lab, "listeners", return_value={lab.PORTS["world"]: 456}), \
             patch.object(lab, "owned", return_value=True):
            status = lab.status_data(include_sessions=False)
        self.assertEqual(status["state"], "port conflict/unmanaged")
        self.assertFalse(status["services"]["world"]["ready"])
        self.assertEqual(status["services"]["world"]["listener_pid"], 456)

    def test_launch_modes_persist_and_define_only_required_services(self):
        lab.select_instance("minimal", create=True)
        self.assertEqual(lab.launch_mode(), "full")
        for mode, expected in (("server", ("mysql", "auth", "world", "soap")),
                               ("headless", ("mysql", "auth", "world", "soap", "clients"))):
            lab.write_json(lab.LAB / "launch.json", {"version": 1, "mode": mode})
            self.assertEqual(lab.launch_mode(), mode)
            self.assertEqual(lab.expected_services(), expected)
        lab.write_json(lab.LAB / "launch.json", {"version": 1, "mode": "wrong"})
        with self.assertRaisesRegex(RuntimeError, "Invalid launch"):
            lab.launch_mode()

    def test_running_world_mode_change_refuses_before_mutations(self):
        lab.select_instance("live", create=True)
        with patch.object(lab, "records", return_value={"world": {"pid": 123}}), \
             patch.object(lab, "owned", return_value=True), patch.object(lab, "configure") as configure:
            with self.assertRaisesRegex(RuntimeError, "stop it before changing"):
                lab.start(1, mode="server")
        configure.assert_not_called()
        self.assertFalse((lab.LAB / "launch.json").exists())

    def test_server_mode_is_healthy_without_sdk_or_viewer_listeners(self):
        lab.select_instance("bare", create=True)
        lab.write_json(lab.LAB / "launch.json", {"version": 1, "mode": "server"})
        rec = {"mysql": {"pid": 1}, "auth": {"pid": 2}, "world": {"pid": 3}}
        snapshot = {lab.PORTS[name]: rec["world" if name == "soap" else name]["pid"]
                    for name in lab.expected_services()}
        with patch.object(lab, "records", return_value=rec), patch.object(lab, "owned", return_value=True):
            status = lab.status_data(listener_snapshot=snapshot)
        self.assertEqual(status["state"], "running")
        self.assertFalse(status["services"]["clients"]["expected"])
        self.assertFalse(status["services"]["viewer"]["expected"])

    def test_hidden_child_has_no_console_or_inherited_input(self):
        result = lab.run([sys.executable, "-c", "import ctypes,sys; print(int(bool(ctypes.windll.kernel32.GetConsoleWindow()))); print(repr(sys.stdin.read()))"],
                         capture_output=True, text=True, timeout=10)
        self.assertEqual(result.stdout.splitlines(), ["0", "''"])
        piped = lab.run([sys.executable, "-c", "import sys; print(sys.stdin.read())"], input="piped", capture_output=True, text=True)
        self.assertEqual(piped.stdout.strip(), "piped")

    def test_concurrent_helper_spawns_keep_every_record_and_reuse_one_service(self):
        lab.select_instance("ledger", create=True)
        source = str(Path(lab.__file__).parent)
        payload = "import os,sys,time; open(sys.argv[1],'a').write(str(os.getpid())+'\\n'); time.sleep(20)"
        program = ("import sys; from pathlib import Path; "
                   "sys.path.insert(0,sys.argv[1]); import windows_lab as lab; "
                   "lab.DEFAULT_LAB=Path(sys.argv[2]); lab.INSTANCES=lab.DEFAULT_LAB/'instances'; "
                   "lab.select_instance('ledger'); lab.spawn(sys.argv[3],[sys.executable,'-c',sys.argv[4],str(lab.LAB/(sys.argv[3]+'.pids'))])")
        names = ("one", "two", "three", "shared", "shared", "four")
        processes = [subprocess.Popen([sys.executable, "-c", program, source, self.temp.name, name, payload],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      **lab.hidden_process_options()) for name in names]
        try:
            outputs = [process.communicate(timeout=30) for process in processes]
            for process, (_, error) in zip(processes, outputs):
                self.assertEqual(process.returncode, 0, error)
            self.assertEqual(set(lab.records()), set(names))
            self.assertTrue(all(lab.owned(name) for name in set(names)))
            # Popen returning and ledger publication precede the child's own
            # Python startup. Wait for its acknowledgement instead of racing it.
            marker = lab.LAB / "shared.pids"
            acknowledged = []
            deadline = time.monotonic() + 10
            while not acknowledged and time.monotonic() < deadline:
                try:
                    acknowledged = marker.read_text().splitlines()
                except OSError:
                    pass
                if not acknowledged:
                    time.sleep(0.05)
            self.assertEqual(len(acknowledged), 1)
            self.assertFalse(lab.headless_state()["visible_windows"])
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.wait()
            for name in lab.records():
                lab.terminate_owned(name)

    def test_scenario_uses_the_realm_operation_lock(self):
        import scenario
        lab.select_instance("locked", create=True)
        with lab.file_lock(lab.LAB / ".operation.lock"), \
             patch.object(sys, "argv", ["scenario.py", "start", "raid", "--instance", "locked"]), \
             patch.object(scenario, "Scenario") as constructor:
            with self.assertRaisesRegex(RuntimeError, "Another launcher"):
                scenario.main()
        constructor.assert_not_called()

    def test_server_clock_check_does_not_require_the_sdk_binary(self):
        lab.select_instance("engine", create=True)
        binary = lab.LAB / "worldserver.exe"
        binary.write_bytes(b"LEEROY_SIM_SPEED")
        def executable(name):
            self.assertEqual(name, "worldserver", "Server mode tried to load the SDK")
            return binary
        with patch.object(lab, "listening", return_value=False), patch.object(lab, "runtime_binary", side_effect=executable):
            lab.check_simulation_start(2, clients=False)

    def test_stop_cleans_all_owned_helper_services_in_this_ledger(self):
        lab.select_instance("cleanup", create=True)
        rec = {name: {"pid": i} for i, name in enumerate(("mysql", "world", "auth", "clients", "viewer", "scenario-raid", "probe"), 1)}
        with patch.object(lab, "preflight_ports"), patch.object(lab, "records", return_value=rec), \
             patch.object(lab, "owned", return_value=False), patch.object(lab, "terminate_owned") as terminate, \
             contextlib.redirect_stdout(io.StringIO()):
            lab.stop()
        self.assertEqual({call.args[0] for call in terminate.call_args_list}, set(rec) - {"mysql", "world"})

    def test_in_world_status_does_not_hide_an_unready_script_engine(self):
        lab.select_instance("warming", create=True)
        sessions = [{"char": name, "status": "in_world"} for name in lab.CHARACTERS]
        with patch.object(lab, "rpc", return_value=sessions), \
             patch.object(lab, "evaluate", side_effect=RuntimeError("not in the world yet (status in_world)")):
            readiness = lab.client_readiness()
        self.assertFalse(readiness["ready"])
        self.assertIn("not in the world yet", readiness["error"])

    def test_readiness_requires_new_state_from_each_current_client(self):
        lab.select_instance("recording", create=True)
        started = time.time()
        events = lab.LAB / "events"
        events.mkdir()
        sessions = [{"char": name, "status": "in_world"} for name in lab.CHARACTERS]
        for name in lab.CHARACTERS:
            (events / f"{name}.events.jsonl").write_text(json.dumps({"type": "state", "t": (started - 5) * 1000}))
        with patch.object(lab, "rpc", return_value=sessions), \
             patch.object(lab, "records", return_value={"clients": {"started": started}}), \
             patch.object(lab, "evaluate", side_effect=lambda name, code, timeout=40: {"result": name}):
            self.assertFalse(lab.client_readiness()["ready"])
            for name in lab.CHARACTERS:
                (events / f"{name}.events.jsonl").write_text(json.dumps({"type": "state", "t": time.time() * 1000}) + '\n{"t":')
            self.assertTrue(lab.client_readiness()["ready"])


if __name__ == "__main__":
    unittest.main()

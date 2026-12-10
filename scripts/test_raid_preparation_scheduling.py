"""Preparation follows task progress with bounded, drained actor concurrency."""

from collections import Counter
from pathlib import Path
import json
import re
import tempfile
from threading import Barrier, Event, Lock, current_thread
import time
import unittest
from unittest.mock import patch

from raid_concurrency import Raid
from raid_tactics import prepare_phase


def operation(code):
    return re.search(r'return control\.(start|sample|stop)\("([a-z0-9]+)"', code).groups()


def offline_raid(count=2):
    # Use the production worker implementation, with no realm files or RPCs.
    raid = Raid.__new__(Raid)
    raid.name = "offline-preparation"
    raid.actors = [{"Char": f"Actor{i:02d}"} for i in range(count)]
    raid._actor_pool = None
    raid._actor_scopes = 0
    raid._actor_lock = Lock()
    raid.io_deadline = None
    return raid


def reply(raid, name, action, owner, *, done=True, now_ms=1000):
    task_id = next(i + 1 for i, a in enumerate(raid.actors) if a["Char"] == name)
    if action == "start":
        return {"task_id": task_id, "started_ms": 0, "simulation_speed": 1}
    if action == "stop":
        return {"owner": owner, "stopped": True, "task_ids": [task_id]}
    return {"owned": True, "state": {"owner": owner, "done": done},
            "tasks": [], "task_id": task_id, "now_ms": now_ms, "simulation_speed": 1}


class PreparationSchedulingTests(unittest.TestCase):
    def run_phase(self, raid, directory):
        return prepare_phase(raid, {a["Char"]: {} for a in raid.actors}, directory, "rest")

    def test_forty_actors_share_ten_workers_through_start_sample_and_cleanup(self):
        raid = offline_raid(40)
        barrier = Barrier(10)
        seen, calls = set(), Counter()
        lock = Lock()

        def lua(name, code):
            action, owner = operation(code)
            with lock:
                seen.add(current_thread())
                calls[action] += 1
            barrier.wait(timeout=2)
            return reply(raid, name, action, owner)

        raid.lua = lua
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(len(self.run_phase(raid, Path(root))), 40)
            saved = json.loads((Path(root) / "rest-cleanup.json").read_text())
        self.assertEqual(calls, {"start": 40, "sample": 40, "stop": 40})
        self.assertEqual(len(seen), 10)
        self.assertFalse(any(thread.is_alive() for thread in seen))
        self.assertIsNone(raid._actor_pool)
        self.assertEqual(saved["errors"], [])

    def test_completed_actors_are_rechecked_at_the_end_instead_of_every_poll(self):
        raid = offline_raid(10)
        counts = Counter()
        lock = Lock()

        def lua(name, code):
            action, owner = operation(code)
            with lock:
                counts[action, name] += 1
                count = counts[action, name]
            done = name != "Actor09" or count >= 6
            return reply(raid, name, action, owner, done=done)

        raid.lua = lua
        with tempfile.TemporaryDirectory() as root, patch("raid_tactics.time.sleep"):
            self.run_phase(raid, Path(root))
            saved = json.loads((Path(root) / "rest-cleanup.json").read_text())
        self.assertEqual(counts["sample", "Actor09"], 6)
        self.assertTrue(all(counts["sample", f"Actor{i:02d}"] == 2 for i in range(9)))
        scheduling = saved["scheduling"]
        self.assertEqual(scheduling["rpc_calls"]["sample"], 24)
        self.assertEqual(scheduling["final_rechecks"], 9)
        self.assertEqual(scheduling["poll_rounds"], 6)

    def test_an_old_done_state_cannot_hide_changed_ownership_at_final_check(self):
        raid = offline_raid()
        counts = Counter()

        def lua(name, code):
            action, owner = operation(code)
            counts[action, name] += 1
            if action == "sample" and name == "Actor00" and counts[action, name] > 1:
                return {"owned": False}
            return reply(raid, name, action, owner,
                         done=name == "Actor00" or counts[action, name] >= 3)

        raid.lua = lua
        with tempfile.TemporaryDirectory() as root, patch("raid_tactics.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "ownership changed"):
                self.run_phase(raid, Path(root))
        self.assertEqual(counts["stop", "Actor00"], 1)
        self.assertEqual(counts["stop", "Actor01"], 1)

    def test_failed_start_drains_the_other_start_before_owned_cleanup(self):
        raid = offline_raid()
        both = Barrier(2)
        completed = Event()
        stopped = []
        failure = TimeoutError("start response lost")
        real_sleep = time.sleep

        def lua(name, code):
            action, owner = operation(code)
            if action == "start":
                both.wait(timeout=2)
                if name == "Actor00":
                    raise failure
                real_sleep(.02)
                completed.set()
            if action == "stop":
                self.assertTrue(completed.is_set(), "cleanup raced a live start callback")
                stopped.append(name)
            return reply(raid, name, action, owner)

        raid.lua = lua
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(TimeoutError) as caught:
                self.run_phase(raid, Path(root))
            saved = json.loads((Path(root) / "rest-cleanup.json").read_text())
        self.assertIs(caught.exception, failure)
        self.assertEqual(set(stopped), {"Actor00", "Actor01"})
        self.assertEqual(saved["remote_task_ids"]["Actor00"], [1])
        self.assertNotIn("Actor00", saved["task_ids"])

    def test_subset_configuration_never_starts_or_stops_other_actors(self):
        raid = offline_raid(5)
        called = []

        def lua(name, code):
            action, owner = operation(code)
            called.append((action, name))
            return reply(raid, name, action, owner)

        raid.lua = lua
        with tempfile.TemporaryDirectory() as root:
            prepare_phase(raid, {"Actor03": {}}, Path(root), "pets")
        self.assertEqual({name for action, name in called}, {"Actor03"})

    def test_interrupt_in_cleanup_dispatch_finishes_unstarted_stops_once(self):
        raid = offline_raid()
        stopped = Counter()
        interruption = KeyboardInterrupt()

        def lua(name, code):
            action, owner = operation(code)
            if action == "stop":
                stopped[name] += 1
            return reply(raid, name, action, owner)

        raid.lua = lua
        each = raid.each
        batches = []

        def dispatch(fn):
            batches.append(True)
            if len(batches) == 3:
                fn(raid.actors[0])
                raise interruption
            return each(fn)

        raid.each = dispatch
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(KeyboardInterrupt) as caught:
                self.run_phase(raid, Path(root))
            saved = json.loads((Path(root) / "rest-cleanup.json").read_text())
        self.assertIs(caught.exception, interruption)
        self.assertEqual(stopped, {"Actor00": 1, "Actor01": 1})
        self.assertEqual(saved["errors"][0]["stage"], "dispatch_stop_tasks")
        self.assertEqual(len(saved["acknowledged"]), 2)

    def test_initial_start_order_is_not_inferred_from_reply_order(self):
        raid = offline_raid()
        later_replied = Event()

        def lua(name, code):
            action, owner = operation(code)
            value = reply(raid, name, action, owner, now_ms=2000)
            if action == "start":
                if name == "Actor00":
                    self.assertTrue(later_replied.wait(timeout=2))
                    value["started_ms"] = 0
                else:
                    value["started_ms"] = 1000
                    later_replied.set()
            return value

        raid.lua = lua
        with tempfile.TemporaryDirectory() as root:
            self.run_phase(raid, Path(root))
            saved = json.loads((Path(root) / "rest-cleanup.json").read_text())
        self.assertEqual(saved["timing"]["game_seconds"], 2)
        self.assertEqual(saved["scheduling"]["actor_start_game_ms"], {"Actor00": 0, "Actor01": 1000})


if __name__ == "__main__":
    unittest.main()

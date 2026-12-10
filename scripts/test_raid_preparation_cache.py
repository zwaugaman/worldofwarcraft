"""Capture production Python requests for direct SDK Lua protocol checks."""

from collections import Counter
import json
from pathlib import Path
import tempfile
from threading import Lock
import unittest
from unittest.mock import patch

from raid_tactics import prepare_phase
from test_raid_preparation_scheduling import offline_raid, operation, reply


ROOT = Path(__file__).resolve().parents[1]
OWNER = "a" * 32
DRIVER = 'raid_prepare_state={done=false,proof="full driver evidence"};task.spawn("prepare",function() wait(0);raid_prepare_state.done=true end)'
FIXTURE = ROOT / "internal/raidphase/testdata/python-lua-cache.json"


def captured_protocol():
    """Use real preparation dispatch; retain helper once rather than per RPC."""
    raid = offline_raid(1)
    control = (ROOT / "scripts/raid_prepare_control.lua").read_text(encoding="utf-8")
    raid.source_scripts = {"raid_prepare.lua": DRIVER, "raid_prepare_control.lua": control}
    codes = {}

    def lua(name, code):
        action, owner = operation(code)
        codes[action] = code
        return reply(raid, name, action, owner)

    raid.lua = lua
    with tempfile.TemporaryDirectory() as root, patch("raid_tactics.uuid.uuid4") as new_owner:
        new_owner.return_value.hex = OWNER
        prepare_phase(raid, {"Actor00": {}}, Path(root), "cache")
    prefix = "local control=(function()\n" + control + "\nend)(); "
    assert codes["start"].startswith(prefix) and codes["stop"].startswith(prefix)
    return {"owner": OWNER, "control": control, "driver": DRIVER,
            "start_suffix": codes["start"][len(prefix):], "sample": codes["sample"],
            "stop_suffix": codes["stop"][len(prefix):]}


class PreparationCacheTests(unittest.TestCase):
    def test_sdk_fixture_matches_requests_generated_by_python(self):
        self.assertEqual(json.loads(FIXTURE.read_text(encoding="utf-8")), captured_protocol())

    def test_real_driver_requests_are_smaller_without_changing_rpc_counts(self):
        for count in (10, 40):
            with self.subTest(actors=count):
                raid = offline_raid(count)
                calls, code_bytes, previous_bytes, lock = Counter(), Counter(), Counter(), Lock()
                control = (ROOT / "scripts/raid_prepare_control.lua").read_text(encoding="utf-8")
                driver = (ROOT / "scripts/raid_prepare.lua").read_text(encoding="utf-8")
                prefix = "local control=(function()\n" + control + "\nend)(); "

                def lua(name, code):
                    action, owner = operation(code)
                    with lock:
                        calls[action, name] += 1
                        index = calls[action, name]
                        code_bytes[action] += len(code.encode("utf-8"))
                        if action == "start":
                            previous = prefix + 'return control.start("' + owner + '",{},function()\n' + driver + '\nend)'
                        else:
                            previous = prefix + 'return control.' + action + '("' + owner + '")'
                        previous_bytes[action] += len(previous.encode("utf-8"))
                    return reply(raid, name, action, owner, done=name != raid.actors[-1]["Char"] or index >= 6)

                raid.lua = lua
                with tempfile.TemporaryDirectory() as root, patch("raid_tactics.time.sleep"):
                    prepare_phase(raid, {a["Char"]: {} for a in raid.actors}, Path(root), "rest")
                    receipt = json.loads((Path(root) / "rest-cleanup.json").read_text())
                self.assertEqual(receipt["outcome"], "completed")
                self.assertEqual(receipt["scheduling"]["rpc_calls"], {"start": count, "sample": 2*count+4, "stop": count})
                self.assertEqual(receipt["scheduling"]["lua_request_code_bytes"], code_bytes)
                self.assertLess(sum(code_bytes.values()), sum(previous_bytes.values()))
                self.assertLess(code_bytes["sample"], previous_bytes["sample"])

    def test_lost_replies_still_count_prepared_code_and_never_retry(self):
        for lost in ("start", "sample", "stop"):
            with self.subTest(operation=lost):
                raid = offline_raid(1)
                calls, code_bytes = Counter(), Counter()

                def lua(name, code):
                    action, owner = operation(code)
                    calls[action] += 1
                    code_bytes[action] += len(code.encode("utf-8"))
                    if action == lost:
                        raise TimeoutError("reply lost")
                    return reply(raid, name, action, owner)

                raid.lua = lua
                with tempfile.TemporaryDirectory() as root:
                    with self.assertRaises((RuntimeError, TimeoutError)):
                        prepare_phase(raid, {"Actor00": {"label": "雪😀"}}, Path(root), "lost")
                    receipt = json.loads((Path(root) / "lost-cleanup.json").read_text())
                self.assertEqual(receipt["outcome"], "failed")
                self.assertEqual(calls[lost], 1)
                self.assertEqual(calls["stop"], 1)
                self.assertEqual(receipt["scheduling"]["lua_request_code_bytes"], {key: code_bytes[key] for key in ("start", "sample", "stop")})


if __name__ == "__main__":
    unittest.main()

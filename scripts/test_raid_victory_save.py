import contextlib
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from raid_tactics import save_victory


class VictorySaveTests(unittest.TestCase):
    def fixture(self):
        raid=SimpleNamespace(name="sandbox",directory=Path("realm"),sdk_pin=Path("sdk.exe"),owner="owned")
        scenario=SimpleNamespace(service="scenario-raid",names=["Tank","Healer"],state={},
            lua=Mock(return_value=True),stop=Mock(),offline=Mock(return_value=True),save=Mock())
        return raid,scenario

    def test_normal_save_preserves_kill_without_actor_repair_or_restage(self):
        raid,scenario=self.fixture()
        with patch("raid_tactics.lab.select_instance"),patch("scenario.Scenario",return_value=scenario), \
            patch("raid_tactics.lab.file_lock",return_value=contextlib.nullcontext()), \
            patch("raid_tactics.lab.records",return_value={"scenario-raid":{"exe":str(raid.sdk_pin)}}), \
            patch("raid_tactics.lab.record_owned",return_value=True),patch("raid_tactics.lab.write_json") as write, \
            patch("raid_tactics.lab.soap") as soap:
            result=save_victory(raid,Path("evidence"),{"kill_evidence":{"native":True}})
        self.assertTrue(result["saved"])
        self.assertEqual(scenario.lua.call_count,2)
        scenario.stop.assert_called_once()
        scenario.save.assert_called_once()
        soap.assert_not_called()
        write.assert_called_once()
        self.assertEqual(scenario.state["last_victory"],result)

    def test_changed_owner_blocks_logout_before_any_actor_mutation(self):
        raid,scenario=self.fixture()
        scenario.lua.side_effect=RuntimeError("another controller owns this actor")
        with patch("raid_tactics.lab.select_instance"),patch("scenario.Scenario",return_value=scenario), \
            patch("raid_tactics.lab.file_lock",return_value=contextlib.nullcontext()), \
            patch("raid_tactics.lab.records",return_value={"scenario-raid":{"exe":str(raid.sdk_pin)}}), \
            patch("raid_tactics.lab.record_owned",return_value=True):
            with self.assertRaisesRegex(RuntimeError,"another controller"):
                save_victory(raid,Path("evidence"),{"kill_evidence":{}})
        scenario.stop.assert_not_called()
        scenario.save.assert_not_called()


if __name__=="__main__":unittest.main()

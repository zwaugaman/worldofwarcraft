import contextlib
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from urllib.error import URLError

from raid_tactics import restore_scenario


class RestorationTests(unittest.TestCase):
    def fixture(self):
        order=[]
        scenario=SimpleNamespace(service="scenario-raid",names=["Tank","Healer"],path=Path("plan.json"),
            state={"event_policy":"per_launch","event_stream":{"id":"fresh"}},
            lua=Mock(return_value={"combat":False}),offline=Mock(return_value=True),
            stop=Mock(side_effect=lambda:order.append("save_offline")),
            tool=Mock(side_effect=lambda *a:order.append("repair")),
            start=Mock(side_effect=lambda:order.append("launch") or {
                "live_verified":True,"characters":{"Tank":{"alive":True,"health":{"current":100,"max":100}}},
                "viewer":"local","recorded_at":"now"}))
        return scenario,order

    def run_restore(self,scenario,active=True):
        with patch("scenario.Scenario",return_value=scenario),patch("raid_tactics.lab.select_instance"), \
            patch("raid_tactics.lab.file_lock",return_value=contextlib.nullcontext()), \
            patch("raid_tactics.lab.owned",return_value=active),patch("raid_tactics.lab.soap") as soap, \
            patch("raid_tactics.lab.write_json") as write:
            restore_scenario("sandbox","receipt.json","owned")
            soap.assert_not_called()
            return write

    def test_save_precedes_offline_repair_with_no_live_revive(self):
        scenario,order=self.fixture();write=self.run_restore(scenario)
        self.assertEqual(order,["save_offline","repair","launch"])
        scenario.tool.assert_called_once_with("apply",scenario.path,"--hub","--position-only","--restore")
        self.assertTrue(write.call_args.args[1]["restored"])

    def test_already_saved_roster_can_resume_without_live_rpc(self):
        scenario,order=self.fixture();self.run_restore(scenario,active=False)
        scenario.lua.assert_not_called();self.assertEqual(order,["save_offline","repair","launch"])

    def test_combat_or_unknown_state_blocks_mutations(self):
        for value in ({"combat":True},{},None):
            with self.subTest(value=value):
                scenario,_=self.fixture();scenario.lua.return_value=value
                with self.assertRaisesRegex(RuntimeError,"not confirmed out of combat"):
                    self.run_restore(scenario)
                scenario.stop.assert_not_called();scenario.tool.assert_not_called()

    def test_changed_owner_blocks_all_mutations(self):
        scenario,_=self.fixture();scenario.lua.side_effect=RuntimeError("another controller")
        with self.assertRaisesRegex(RuntimeError,"another controller"):self.run_restore(scenario)
        scenario.stop.assert_not_called();scenario.tool.assert_not_called()

    def test_no_offline_proof_blocks_database_repair(self):
        scenario,_=self.fixture();scenario.offline.return_value=False
        with self.assertRaisesRegex(RuntimeError,"logout/save was not confirmed"):
            self.run_restore(scenario)
        scenario.tool.assert_not_called();scenario.start.assert_not_called()

    def test_online_roster_without_owned_sdk_cannot_be_adopted(self):
        scenario,_=self.fixture();scenario.offline.return_value=False
        with self.assertRaisesRegex(RuntimeError,"online without the owned"):
            self.run_restore(scenario,active=False)
        scenario.stop.assert_not_called();scenario.tool.assert_not_called()

    def test_failed_native_postcondition_does_not_claim_restoration(self):
        scenario,_=self.fixture();scenario.start.side_effect=None
        scenario.start.return_value={"live_verified":False,"characters":{}}
        with self.assertRaisesRegex(RuntimeError,"restoration was not verified"):
            self.run_restore(scenario)

    def test_transient_buffer_refusal_retries_only_read_only_guard(self):
        scenario,order=self.fixture();error=OSError("socket buffers unavailable");error.winerror=10055
        scenario.lua.side_effect=[URLError(error),{"combat":False},{"combat":False}]
        with patch("raid_tactics.time.sleep") as sleep:
            write=self.run_restore(scenario)
        sleep.assert_called_once_with(.25)
        self.assertEqual(order,["save_offline","repair","launch"])
        self.assertEqual(write.call_args.args[1]["observation_retries"][0]["winerror"],10055)
        self.assertEqual(scenario.lua.call_count,3)
        self.assertTrue(all("return {combat=me.in_combat()}" in call.args[1] for call in scenario.lua.call_args_list))

    def test_persistent_buffer_refusal_fails_before_mutation(self):
        scenario,_=self.fixture();error=OSError("socket buffers unavailable");error.winerror=10055
        scenario.lua.side_effect=URLError(error)
        with patch("raid_tactics.time.sleep"):
            with self.assertRaises(URLError):self.run_restore(scenario)
        self.assertEqual(scenario.lua.call_count,2)
        scenario.stop.assert_not_called();scenario.tool.assert_not_called()

    def test_other_transport_errors_are_not_replayed(self):
        scenario,_=self.fixture();scenario.lua.side_effect=URLError(OSError("connection refused"))
        with self.assertRaises(URLError):self.run_restore(scenario)
        self.assertEqual(scenario.lua.call_count,1)
        scenario.stop.assert_not_called()


if __name__=="__main__":unittest.main()

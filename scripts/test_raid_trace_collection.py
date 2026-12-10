import copy
import unittest
from unittest.mock import Mock,patch

from raid_tactics import TacticalRaid,Raid


class ControllerTraceTests(unittest.TestCase):
    def test_detailed_trace_is_collected_after_stop_and_filtered_to_measured_end(self):
        raid=object.__new__(TacticalRaid)
        raid.owner="trial";raid.io_deadline=None;raid.seconds=.4
        sample={"actors":{"Tank":{"now_ms":1500,"health":{"current":100,"max":100},"probe":{"started_ms":1000,"actions":1}}}}
        trace={"attempts":[{"at_ms":1200,"elapsed_ms":100},
            {"at_ms":1300,"elapsed_ms":500},{"at_ms":1200,"completed_ms":1600}],
            "spellbook":{"Heal":{"known":True}},"initial":{"position":{"x":1}}}
        def stopped(instance,value):
            instance.end=copy.deepcopy(value);instance.done=True
        def collect(fn,stage):
            self.assertTrue(raid.done)
            self.assertEqual(stage,"controller_trace")
            return {"Tank":trace},[]
        raid.collect=collect
        with patch.object(Raid,"finish",new=stopped):
            raid.finish(sample)
        actor=raid.end["actors"]["Tank"]
        self.assertEqual(actor["probe"]["attempts"],[trace["attempts"][0]])
        self.assertEqual(actor["controller_trace"]["excluded_late_entries"],2)
        self.assertEqual(actor["health"],sample["actors"]["Tank"]["health"])
        self.assertNotIn("attempts",sample["actors"]["Tank"]["probe"])
        self.assertIsNone(raid.io_deadline)


if __name__=="__main__":
    unittest.main()

"""A failed role startup must close the owned encounter before others fight alone."""
import unittest
from unittest.mock import patch

from raid_tactics import TacticalRaid


class EngagementEndingTests(unittest.TestCase):
    def fixture(self,probe):
        raid=object.__new__(TacticalRaid)
        raid.actors=[{"Char":"Tank"},{"Char":"Healer"}]
        sample={"actors":{"Tank":{"alive":True,"now_ms":26000,"probe":{"done":False}},
                          "Healer":{"alive":True,"now_ms":26000,"probe":probe}}}
        return raid,sample

    def test_failed_support_ends_the_active_tank_window(self):
        raid,sample=self.fixture({"done":True,"reason":"tank_not_established"})
        with patch("raid_tactics.Raid.window_complete",return_value=False):
            with self.assertRaisesRegex(RuntimeError,"Healer.*initial engagement"):
                raid.window_complete(sample)
        self.assertEqual(raid.engagement_failure["character"],"Healer")
        self.assertEqual(raid.engagement_failure["reason"],"tank_not_established")

    def test_explicit_pull_failure_ends_before_the_other_role_deadline(self):
        error={"stage":"pull_readiness","code":"cooldown","observed_ms":6000}
        raid,sample=self.fixture({"done":True,"reason":"initial_engagement_failed","engagement_error":error})
        with patch("raid_tactics.Raid.window_complete",return_value=False):
            with self.assertRaisesRegex(RuntimeError,"initial engagement"):
                raid.window_complete(sample)
        self.assertEqual(raid.engagement_failure["error"],error)

    def test_normal_role_completion_is_not_an_engagement_error(self):
        raid,sample=self.fixture({"done":True,"reason":"bounded_window"})
        with patch("raid_tactics.Raid.window_complete",return_value=False):
            self.assertFalse(raid.window_complete(sample))
        self.assertFalse(hasattr(raid,"engagement_failure"))

    def test_unverified_escape_ends_instead_of_continuing_an_unsafe_move(self):
        error={"stage":"stationary_escape","code":"no_verified_dry_escape_route"}
        raid,sample=self.fixture({"movement_error":error})
        with patch("raid_tactics.Raid.window_complete",return_value=False):
            with self.assertRaisesRegex(RuntimeError,"unsafe movement policy"):
                raid.window_complete(sample)
        self.assertEqual(raid.movement_failure,{"character":"Healer","error":error})


if __name__=="__main__":unittest.main()

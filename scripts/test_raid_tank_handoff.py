"""Owned, native-backed tank startup facts gate the supporting controllers."""
import copy
import unittest
from unittest.mock import Mock

from raid_tactics import TacticalRaid,tank_engagement_proof


class TankHandoffTests(unittest.TestCase):
    def fixture(self):
        raid=object.__new__(TacticalRaid)
        raid.owner="trial";raid.boss="boss";raid.actors=[{"Char":"Tank"},{"Char":"Healer"}]
        actor={"guid":"7","alive":True,"now_ms":1800,"probe_owner":"trial","probe":{
            "owner":"trial","started_ms":1000,"pull_threat":{"landed":2,"heavy_landed":1,"ended_ms":1300},
            "engagement":{"ready":{"at_ms":1600,"control":{"boss":"boss","target":"7","t":1500}}}}}
        return raid,{"actors":{"Tank":actor,"Healer":{"guid":"8","alive":True}}}

    def test_phase_fact_contains_native_control_and_exact_owned_identities(self):
        raid,sample=self.fixture();proof=tank_engagement_proof(raid,sample)
        self.assertEqual(proof["main_guid"],"7")
        self.assertEqual(proof["boss_guid"],"boss")
        self.assertEqual(proof["source"],"owned_mt_seed_and_melee")
        self.assertIn("not a current",proof["meaning"])

    def test_another_owner_cannot_publish_a_prior_phase(self):
        for path in ("probe_owner","owner"):
            raid,sample=self.fixture();actor=sample["actors"]["Tank"]
            (actor if path=="probe_owner" else actor["probe"])[path]="other"
            self.assertIsNone(tank_engagement_proof(raid,sample))

    def test_wrong_melee_target_or_boss_and_preseed_melee_are_not_control(self):
        for change in ({"target":"8"},{"boss":"other"},{"t":1200},{"t":1900}):
            raid,sample=self.fixture();sample["actors"]["Tank"]["probe"]["engagement"]["ready"]["control"].update(change)
            self.assertIsNone(tank_engagement_proof(raid,sample))
        for value in (0,1,True,float("nan"),float("inf")):
            raid,sample=self.fixture();sample["actors"]["Tank"]["probe"]["pull_threat"]["landed"]=value
            self.assertIsNone(tank_engagement_proof(raid,sample))
        for value in (0,False,float("nan"),float("inf")):
            raid,sample=self.fixture();sample["actors"]["Tank"]["probe"]["pull_threat"]["heavy_landed"]=value
            self.assertIsNone(tank_engagement_proof(raid,sample))

    def snapshot_fixture(self,refused=False):
        raid,sample=self.fixture()
        raid.name="sandbox";raid.state={"boss_guid":"boss"};raid.strategy="stationary"
        raid.armed=True;raid.start_ms=1000;raid.capture_packets=Mock()
        rows=copy.deepcopy(sample["actors"])
        for name,row in rows.items():
            row.update(health={"current":100,"max":100},position={"map":533,"x":0,"y":0,"z":287},in_combat=True)
            row["boss"]={"guid":"boss","entry":15956} if name=="Tank" else None
        publications=[]
        def collect(fn,stage):
            if stage=="snapshot":return copy.deepcopy(rows),[]
            self.assertEqual(stage,"initial_engagement_publication")
            publications.append(stage)
            return {"Tank":True,"Healer":not refused},[]
        raid.collect=collect
        return raid,publications

    def test_startup_fact_is_published_once_and_cleanup_snapshots_are_read_only(self):
        raid,calls=self.snapshot_fixture()
        raid.snapshot(allow_partial=True);self.assertEqual(calls,[])
        raid.snapshot();raid.snapshot()
        self.assertEqual(len(calls),1)
        self.assertEqual(raid.engagement_publication["acknowledged"],["Tank","Healer"])

    def test_failed_publication_is_an_error_before_the_remaining_roles_continue(self):
        raid,_=self.snapshot_fixture(refused=True)
        with self.assertRaisesRegex(RuntimeError,"every role"):
            raid.snapshot()
        self.assertEqual(raid.engagement_publication["acknowledged"],["Tank"])


if __name__=="__main__":unittest.main()

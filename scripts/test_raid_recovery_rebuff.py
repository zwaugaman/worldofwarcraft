"""Owned MT-self recovery observations must precede ordinary combat rebuffs."""
import copy
import math
import os
import time
from pathlib import Path
import unittest
from unittest.mock import patch

import raid_tactics


class FakeRaid:
    owner="owner"
    name="isolated-realm"
    armed=True
    start_ms=1000
    actors=[{"Char":"Tank"},{"Char":"Caster"}]

    def __init__(self):
        self.owner="owner";self.name="isolated-realm";self.armed=True;self.start_ms=1000
        self.actors=[{"Char":"Tank"},{"Char":"Caster"}]
        self.reads=[];self.publications=[];self.failed_peer=False
        self.tick(10000)

    def tick(self,at,count=1,auras=None):
        self.sample={"actors":{"Tank":{"guid":"7","probe_owner":self.owner,"alive":True,
            "health":{"current":90,"max":100},"now_ms":at,
            "probe":{"owner":self.owner,"started_ms":1000,"battle_resurrections":count,"done":False}}},"errors":[]}
        self.observed={"owner":self.owner,"guid":"7","alive":True,"health":{"current":90,"max":100},
            "position":{"x":0,"y":0,"z":0},"observed_ms":at,"started_ms":1000,"recovery":count,
            "source":"owned_mt_self_auras","auras":auras if auras is not None else [{"spell":71,"harmful":False}]}
        return self.sample

    def lua(self,name,code):
        if "local a=me.auras()" in code:
            self.reads.append((name,code))
            return copy.deepcopy(self.observed)
        self.publications.append((name,code))
        return not (self.failed_peer and name=="Caster")

    def collect(self,fn,stage):
        return {a["Char"]:fn(a) for a in self.actors},[]


class RecoveryPublisherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source=os.environ.get("LEEROY_RECOVERY_PUBLISHER_SOURCE")
        if source:
            namespace={"math":math,"time":time,"lab":raid_tactics.lab,"lua_value":raid_tactics.lua_value}
            exec(compile(Path(source).read_text(),source,"exec"),namespace)
            cls.publish=staticmethod(namespace["publish_mt_recovery"])
        else:
            cls.publish=staticmethod(raid_tactics.publish_mt_recovery)

    def test_two_positive_self_reads_settle_absence_with_owner_and_game_clock(self):
        r=FakeRaid();first=self.publish(r,r.sample)
        self.assertIsNone(first["fact"]["missing"]["fortitude"])
        second=self.publish(r,r.tick(11000))
        f=second["fact"]
        self.assertTrue(f["missing"]["fortitude"])
        self.assertEqual((f["owner"],f["main_guid"],f["source"],f["clock"]),("owner","7","owned_mt_self_auras","game_ms"))
        self.assertEqual((f["expires_ms"],f["request_until_ms"],f["window_until_ms"]),(13500,30000,45000))
        self.assertEqual(len(r.reads),2)
        self.assertTrue(all('concurrency_probe_owner~="owner"' in c and 'main_guid~="7"' in c for _,c in r.publications))

    def test_partial_preparation_wrong_owner_or_dead_snapshot_never_reads(self):
        changes=[lambda r:r.sample.update(errors=[{"error":"unknown"}]),
                 lambda r:r.sample["actors"]["Tank"].update(probe_owner="other"),
                 lambda r:r.sample["actors"]["Tank"]["probe"].update(owner="other"),
                 lambda r:r.sample["actors"]["Tank"].update(alive=False),
                 lambda r:r.sample["actors"]["Tank"]["probe"].update(battle_resurrections=0),
                 lambda r:r.sample["actors"]["Tank"]["probe"].update(battle_resurrections=1.5)]
        for change in changes:
            with self.subTest(change=change):
                r=FakeRaid();change(r)
                self.assertIsNone(self.publish(r,r.sample));self.assertEqual(r.reads,[])

    def test_native_identity_counter_and_clock_must_match(self):
        for field,value in [("owner","foreign"),("guid","8"),("recovery",2),("alive",False),
                            ("source","peer_cache"),("observed_ms",9999),("started_ms",0)]:
            with self.subTest(field=field):
                r=FakeRaid();r.observed[field]=value
                self.assertEqual(self.publish(r,r.sample)["state"],"self_observation_rejected")
                self.assertEqual(r.publications,[])

    def test_empty_or_malformed_aura_cache_never_means_missing(self):
        for auras in [[],{},[{}],[{"spell":71}],[{"spell":71,"harmful":True}],
                      [{"spell":71,"harmful":False,"caster":True}]]:
            with self.subTest(auras=auras):
                r=FakeRaid();r.observed["auras"]=auras
                receipt=self.publish(r,r.sample)
                self.assertIn("unknown",receipt["state"]);self.assertEqual(r.publications,[])

    def test_group_equivalence_and_sanctuary_component_distinction(self):
        r=FakeRaid();auras=[{"spell":x,"harmful":False} for x in [48162,48470,25898,25899]]
        f=self.publish(r,r.tick(10000,auras=auras))["fact"]
        self.assertTrue(all(v is False for v in f["missing"].values()))
        r=FakeRaid();auras=[{"spell":71,"harmful":False},{"spell":67480,"harmful":False}]
        self.publish(r,r.tick(10000,auras=auras));f=self.publish(r,r.tick(11000,auras=auras))["fact"]
        self.assertTrue(f["missing"]["sanctuary"])
        self.assertEqual(f["equivalents"]["sanctuary"],[20911,25899])

    def test_query_is_throttled_and_expired_recovery_stops_extra_reads(self):
        r=FakeRaid();self.publish(r,r.sample)
        self.assertEqual(self.publish(r,r.tick(10500))["state"],"throttled")
        self.assertEqual(len(r.reads),1)
        self.assertEqual(self.publish(r,r.tick(46000))["state"],"recovery_window_expired")
        self.assertEqual(len(r.reads),1)

    def test_old_snapshot_cannot_reset_valid_recovery_window(self):
        r=FakeRaid();self.publish(r,r.tick(10000,count=2))
        self.assertEqual(self.publish(r,r.tick(11000,count=1))["state"],"stale_recovery_snapshot")
        self.assertEqual(self.publish(r,r.tick(46000,count=2))["state"],"recovery_window_expired")

    def test_unconfirmed_future_counter_does_not_poison_native_recovery(self):
        r=FakeRaid();self.publish(r,r.sample)
        r.tick(11000,count=99);r.observed["recovery"]=1
        self.assertEqual(self.publish(r,r.sample)["state"],"self_observation_rejected")
        receipt=self.publish(r,r.tick(12000,count=2))
        self.assertEqual(receipt["fact"]["recovery"],2)
        self.assertEqual(receipt["fact"]["first_observed_ms"],12000)

    def test_unknown_read_breaks_missing_stability(self):
        r=FakeRaid();self.publish(r,r.sample)
        r.tick(11000);r.observed["auras"]=[];self.publish(r,r.sample)
        f=self.publish(r,r.tick(12000))["fact"]
        self.assertIsNone(f["missing"]["kings"])
        self.assertTrue(self.publish(r,r.tick(13000))["fact"]["missing"]["kings"])

    def test_partial_publication_is_not_reported_as_all_acknowledged(self):
        r=FakeRaid();r.failed_peer=True
        result=self.publish(r,r.sample)
        self.assertEqual(result["state"],"publication_partial")
        self.assertEqual(result["acknowledged"],["Tank"])

    def test_extra_reads_are_wall_bounded_and_do_not_extend_a_parent_deadline(self):
        r=FakeRaid();budgets=[];read=r.lua
        def bounded_read(name,code):
            budgets.append(raid_tactics.lab.time_budget(30))
            return read(name,code)
        r.lua=bounded_read
        self.publish(r,r.sample)
        self.assertEqual(len(budgets),3)
        self.assertTrue(all(0<budget<=2 for budget in budgets))
        self.assertEqual(raid_tactics.lab.time_budget(30),30)
        budgets.clear()
        with raid_tactics.lab.deadline_scope(time.monotonic()+.5):
            self.publish(r,r.tick(11000))
        self.assertEqual(len(budgets),3)
        self.assertTrue(all(0<budget<=.5 for budget in budgets))

    def test_snapshot_publishes_recovery_after_startup_before_packet_capture(self):
        if os.environ.get("LEEROY_RECOVERY_PUBLISHER_SOURCE"):
            self.skipTest("Shared snapshot seam is verified after the private helper proof")
        r=object.__new__(raid_tactics.TacticalRaid)
        r.actors=[{"Char":"Tank"},{"Char":"Caster"}];r.owner="owner";r.name="isolated";r.boss="boss"
        r.state={};r.armed=True;r.start_ms=1000;r.strategy="stationary"
        actor={"guid":"7","alive":True,"probe_owner":"owner","now_ms":8000,
            "health":{"current":90,"max":100},"position":{"x":0,"y":0,"z":0},"in_combat":True,
            "boss":{"guid":"boss","entry":15956},"probe":{"owner":"owner","started_ms":1000,
                "pull_threat":{"landed":2,"heavy_landed":1,"ended_ms":5000},
                "engagement":{"ready":{"at_ms":6000,"control":{"t":5500,"boss":"boss","target":"7"}}}}}
        stages=[]
        def collect(fn,stage):
            stages.append(stage)
            if stage=="snapshot":return {"Tank":copy.deepcopy(actor)},[]
            return {a["Char"]:fn(a) for a in r.actors},[]
        r.collect=collect;r.lua=lambda *args:True;r.capture_packets=lambda:stages.append("capture")
        def publication(raid,sample):
            self.assertIn("engagement_publication",sample)
            stages.append("recovery")
            return {"state":"test_only"}
        with patch("raid_tactics.publish_mt_recovery",side_effect=publication):
            sample=r.snapshot()
        self.assertEqual(stages,["snapshot","initial_engagement_publication","recovery","capture"])
        self.assertEqual(sample["recovery_publication"]["state"],"test_only")
        stages.clear()
        with patch("raid_tactics.publish_mt_recovery") as publication:
            partial=r.snapshot(allow_partial=True)
            publication.assert_not_called()
        self.assertEqual(stages,["snapshot","capture"])
        self.assertNotIn("recovery_publication",partial)


if __name__=="__main__":unittest.main()

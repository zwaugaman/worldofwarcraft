import copy
import unittest
from unittest import mock

from raid_tactics import TacticalRaid,talent_plan, lua_value, compact_sample, projected_anchor,platform_deviation,confirmed_native_kill,role_positions,outer_ledge_route


class TalentPlanTests(unittest.TestCase):
    def fixture(self):
        main=[{"id":i+1,"name":f"Main{i}","rank":0,"max_rank":5,"row":i} for i in range(10)]
        main.append({"id":11,"name":"Capstone","rank":0,"max_rank":1,"row":10,"requires":"Main9 rank 5"})
        secondary=[{"id":i+21,"name":f"Secondary{i}","rank":0,"max_rank":5,"row":i} for i in range(4)]
        observed={"points":71,"trees":[{"name":"Main","talents":main},{"name":"Secondary","talents":secondary}]}
        policy=[{"tree":"Main","points":51,"priority":["Capstone",*(t["name"] for t in reversed(main[:-1]))]},
                {"tree":"Secondary","points":20,"priority":[t["name"] for t in reversed(secondary)]}]
        return observed,policy

    def test_native_row_and_dependency_gates_are_satisfied_before_capstone(self):
        observed,policy=self.fixture()
        saved=copy.deepcopy(observed)
        plan=talent_plan(observed,policy)
        self.assertEqual(plan["talents"][:5],[1]*5)
        self.assertEqual(plan["talents"][50],11)
        self.assertEqual(plan["trees"],{"Main":51,"Secondary":20})
        self.assertEqual(len(plan["talents"]),71)
        self.assertEqual(observed,saved)

    def test_same_completed_build_is_idempotent(self):
        observed,policy=self.fixture()
        for tree in observed["trees"]:
            for talent in tree["talents"]:
                talent["rank"]=talent["max_rank"]
        observed["points"]=0
        self.assertEqual(talent_plan(observed,policy)["talents"],[])

    def test_invalid_policy_or_existing_build_is_rejected_before_actions(self):
        observed,policy=self.fixture()
        policy[0]["priority"].insert(0,"Removed talent")
        with self.assertRaisesRegex(ValueError,"Unknown policy"):
            talent_plan(observed,policy)
        observed,policy=self.fixture()
        observed["trees"].append({"name":"Other","talents":[{"id":99,"name":"Other","rank":1,"max_rank":5,"row":0}]})
        observed["points"]=70
        with self.assertRaisesRegex(ValueError,"never resets"):
            talent_plan(observed,policy)

    def test_unsatisfied_prerequisite_does_not_become_an_infinite_plan(self):
        observed,policy=self.fixture()
        observed["trees"][0]["talents"][-1]["requires"]="Missing rank 1"
        with self.assertRaisesRegex(ValueError,"cannot fill"):
            talent_plan(observed,policy)

    def test_lua_config_rejects_nonfinite_numbers(self):
        with self.assertRaises(ValueError):
            lua_value({"seconds":float("inf")})
        self.assertEqual(lua_value([True,False,None]),"{true,false,nil}")


class EvidenceAndPositionTests(unittest.TestCase):
    def test_unconfirmed_phase_ends_through_owned_runner_cleanup(self):
        raid=object.__new__(TacticalRaid);raid.actors=[{"Char":"Tank"}]
        sample={"actors":{"Tank":{"alive":True,"probe":{"phase_observation_error":"aura never observed"}}}}
        with mock.patch("raid_tactics.Raid.window_complete",return_value=False):
            with self.assertRaisesRegex(RuntimeError,"unsafe phase observation"):
                raid.window_complete(sample)

    def test_snapshot_uses_one_rich_boss_query_and_cached_peer_presence(self):
        raid=object.__new__(TacticalRaid)
        raid.name="sandbox";raid.state={"boss_guid":"boss"};raid.boss="boss";raid.armed=True
        raid.actors=[{"Char":"Tank"},{"Char":"Healer"},{"Char":"Damage"}]
        raid.capture_packets=mock.Mock()
        def read(name,code):
            return {"now_ms":1000,"alive":True,"health":{"current":100,"max":100},
                "position":{"map":533,"x":0,"y":0,"z":287},"in_combat":False,
                "boss":{"guid":"boss","entry":15956} if name=="Tank" else None,"boss_known":True}
        raid.lua=mock.Mock(side_effect=read)
        raid.collect=lambda fn,stage:({a["Char"]:fn(a) for a in raid.actors},[])
        result=raid.snapshot()
        self.assertEqual(result["boss"]["guid"],"boss")
        self.assertEqual(sum("local boss=units.get" in call.args[1] for call in raid.lua.call_args_list),1)
        self.assertEqual(sum("units.observe" in call.args[1] for call in raid.lua.call_args_list),2)

    def test_pack_caster_starts_inside_party_aura_range_of_the_tank(self):
        import math
        actors=[{"Char":"Hunter","Class":"hunter"}]
        p=role_positions(actors,{"Hunter":"DPS"},{})["Hunter"]
        tank=outer_ledge_route()[0]
        self.assertLess(math.dist([p["x"],p["y"]],[tank["x"],tank["y"]]),35)
        self.assertAlmostEqual(math.hypot(p["x"]-3273.376709,p["y"]+3475.876709),30)

    def test_only_current_exact_native_kill_credit_closes_the_window(self):
        raid=object.__new__(TacticalRaid)
        raid.actors=[{"Char":"Tank"},{"Char":"Healer"}];raid.boss="boss"
        proof={"clock":"game_ms","since_seq":4,"event":{"seq":5,"t":1234,"type":"party_kill",
            "data":{"victim":{"guid":"boss","entry":15956}}}}
        actor={"alive":True,"probe":{"started_ms":1000,"native_kill":proof}}
        sample={"actors":{"Tank":actor,"Healer":{"alive":True,"probe":{"done":False}}}}
        with mock.patch("raid_tactics.Raid.window_complete",return_value=False):
            self.assertTrue(raid.window_complete(sample))
        for change in ({"clock":"unix_wall_ms"},{"since_seq":5},
            {"event":{**proof["event"],"t":999}},
            {"event":{**proof["event"],"data":{"victim":{"guid":"other","entry":15956}}}},
            {"event":{**proof["event"],"data":{"victim":{"guid":"boss","entry":16573}}}},
            {"event":{**proof["event"],"data":[]}}):
            changed=copy.deepcopy(actor);changed["probe"]["native_kill"].update(change)
            self.assertFalse(confirmed_native_kill(changed,"boss"))

    def test_invalid_boss_height_records_diagnostics_and_ends_instead_of_idling(self):
        raid=object.__new__(TacticalRaid)
        raid.arena_floor=287.1;raid.capture_packets=mock.Mock()
        sample={"boss":{"z":214.8},"wall_time":1000}
        with mock.patch("raid_tactics.Raid.window_complete",return_value=False):
            with self.assertRaisesRegex(RuntimeError,"encounter floor"):
                raid.window_complete(sample)
        raid.capture_packets.assert_called_once_with(force=True)
        self.assertEqual(raid.encounter_anomaly["observed_z"],214.8)
        self.assertIn("unclassified",raid.encounter_anomaly["interpretation"])

    def test_only_a_verified_full_wipe_closes_resurrection_waits(self):
        raid=object.__new__(TacticalRaid)
        raid.actors=[{"Char":"Tank"},{"Char":"Healer"}]
        sample={"actors":{"Tank":{"alive":False},"Healer":{"alive":True}}}
        with mock.patch("raid_tactics.Raid.window_complete",return_value=False):
            self.assertFalse(raid.window_complete(sample))
            sample["actors"]["Healer"]={}
            self.assertFalse(raid.window_complete(sample))
            sample["actors"]["Healer"]={"alive":False}
            self.assertTrue(raid.window_complete(sample))

    def test_traversable_route_still_rejects_the_lower_slime_floor(self):
        route={"ok":True,"data":{"status":"verified","waypoints":[{"z":287.1},{"z":284.2}]}}
        with self.assertRaisesRegex(ValueError,"slime trench"):
            platform_deviation(route,287.1)
        route["data"]["waypoints"][1]["z"]=287.097
        self.assertLess(platform_deviation(route,287.1),.01)
        for point in ({},{"z":float("nan")},{"z":None}):
            route["data"]["waypoints"]=[point]
            with self.assertRaisesRegex(ValueError,"unknown"):
                platform_deviation(route,287.1)

    def test_time_series_compaction_preserves_native_final_snapshot(self):
        sample={"realm":"default","actors":{"Tank":{"alive":True,"health":{"current":100,"max":100},
            "probe":{"attempts":[{"large":"trace"}],"initial":{"stats":{}},"spellbook":{},"failures":{"miss":1},"done":False}}}}
        compact=compact_sample(sample)
        self.assertNotIn("attempts",compact["actors"]["Tank"]["probe"])
        self.assertIn("attempts",sample["actors"]["Tank"]["probe"])
        compact["actors"]["Tank"]["probe"]["failures"]["miss"]=999
        self.assertEqual(sample["actors"]["Tank"]["probe"]["failures"]["miss"],1)

    def test_short_partial_path_is_a_new_anchor_that_requires_recheck(self):
        point={"x":10,"y":20,"z":30}
        route={"ok":False,"data":{"status":"partial","reason":"route_unreachable",
            "legs":[{"floor_valid":True,"gap":3,"vertical_gap":0}],
            "waypoints":[{"map":533,"x":7,"y":20,"z":30}]}}
        chosen,projected=projected_anchor(point,route)
        self.assertTrue(projected)
        self.assertEqual(chosen,{"x":7,"y":20,"z":30})
        route["data"]["reason"]="route_timeout"
        with self.assertRaises(ValueError):
            projected_anchor(point,route)
        route["data"]["reason"]="route_unreachable"
        route["data"]["legs"][0]["gap"]=8
        with self.assertRaises(ValueError):
            projected_anchor(point,route)


if __name__=="__main__":
    unittest.main()

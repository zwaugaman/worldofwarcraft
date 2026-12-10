import math
import unittest

from raid_tactics import stationary_positions,validate_guard_support


class StationaryPositionTests(unittest.TestCase):
    def fixture(self):
        rows=[("Tank","warrior","Tank"),("Off","paladin","Tank"),
              ("Priest","priest","Healer"),("Paladin","paladin","Healer"),("Druid","druid","Healer"),
              ("Rogue","rogue","DPS"),("Mage","mage","DPS"),("Lock","warlock","DPS"),
              ("Hunter","hunter","DPS"),("Shaman","shaman","DPS")]
        return [{"Char":n,"Class":c} for n,c,_ in rows],{n:r for n,_,r in rows}

    def test_all_requested_anchors_stay_on_inner_platform(self):
        actors,roles=self.fixture();points=stationary_positions(actors,roles)
        center=(3273.376709,-3475.876709)
        self.assertEqual((points["Tank"]["x"],points["Tank"]["y"]),center)
        for point in points.values():
            self.assertLessEqual(math.dist((point["x"],point["y"]),center),39)

    def test_ranged_and_healers_have_nominal_safe_range_at_initial_contact(self):
        actors,roles=self.fixture();points=stationary_positions(actors,roles)
        # This checks the requested layout at an eastern six-yard boss contact.
        # Live floor, pursuit, aura and spell checks remain required separately.
        for offset in (6,12):
            boss=(3273.376709+offset,-3475.876709)
            for actor in actors:
                if roles[actor["Char"]]=="Healer" or roles[actor["Char"]]=="DPS" and actor["Class"]!="rogue":
                    point=points[actor["Char"]];distance=math.dist((point["x"],point["y"]),boss)
                    self.assertGreaterEqual(distance,30)
                    self.assertLessEqual(distance,40 if actor["Class"]=="hunter" else 39)

    def test_all_ranged_and_healer_points_share_guard_acquisition_area(self):
        actors,roles=self.fixture();points=stationary_positions(actors,roles)
        off=points["Off"]
        for actor in actors:
            if roles[actor["Char"]]=="Healer" or roles[actor["Char"]]=="DPS" and actor["Class"]!="rogue":
                point=points[actor["Char"]]
                self.assertLess(math.dist((point["x"],point["y"]),(off["x"],off["y"])),27)

    def test_offtank_stays_in_range_of_both_observed_northern_healers(self):
        actors,roles=self.fixture();point=stationary_positions(actors,roles)["Off"]
        # V16: the eastern off-tank stood 51-55yd from these native self poses.
        # This is planned reachability; native floor/range checks still gate GO.
        healers=((3269.2,-3446.7),(3273.4,-3446.9))
        for healer in healers:
            self.assertLess(math.dist((point["x"],point["y"]),healer),15)

    def test_offtank_projection_margin_preserves_the_swarm_buffer(self):
        actors,roles=self.fixture();point=stationary_positions(actors,roles)["Off"]
        for offset in (6,12):
            boss=(3273.376709+offset,-3475.876709)
            # Triangle inequality covers the existing maximum5yd projection.
            self.assertGreater(math.dist((point["x"],point["y"]),boss)-5,30)

    def test_guard_support_rejects_the_observed_unreachable_tank_layout(self):
        configs={"Off":{"role":"Tank","stationary":True,"main":False},
                 "Priest":{"role":"Healer"},"Druid":{"role":"Healer"}}
        nav={name:{"chosen":[{"x":x,"y":y,"z":287.2}]} for name,(x,y) in
             {"Off":(3316.2,-3475.7),"Priest":(3269.2,-3446.7),"Druid":(3273.4,-3446.9)}.items()}
        with self.assertRaisesRegex(ValueError,"fewer than two"):
            validate_guard_support(nav,configs)
        self.assertFalse(any(v["within_planned_range"] for v in nav["Off"]["healer_support"]["healers"]))

    def test_guard_support_checks_native_chosen_points_and_keeps_unknown_eligibility(self):
        configs={"Off":{"role":"Tank","stationary":True,"main":False},
                 "Priest":{"role":"Healer","anchor":{"x":999,"y":999}},
                 "Druid":{"role":"Healer","anchor":{"x":999,"y":999}}}
        nav={name:{"chosen":[{"x":x,"y":y,"z":287.2}]} for name,(x,y) in
             {"Off":(0,36),"Priest":(-5,30),"Druid":(0,30)}.items()}
        validate_guard_support(nav,configs)
        self.assertIn("not live spell eligibility",nav["Off"]["healer_support"]["source"])
        self.assertEqual(sum(v["within_planned_range"] for v in nav["Off"]["healer_support"]["healers"]),2)


if __name__=="__main__":unittest.main()

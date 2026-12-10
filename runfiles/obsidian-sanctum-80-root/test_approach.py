import unittest
from controller import approach_point,POINTS


class ApproachTests(unittest.TestCase):
    def test_resumed_tenebron_starts_at_the_central_staging_point(self):
        r={};p=approach_point(30452,{'x':3228.6,'y':385.9,'z':65.5},r)
        self.assertEqual(p,{'x':3228.6,'y':450.0,'z':59.63})

    def test_northbound_route_then_uses_the_west_platform(self):
        r={};p=approach_point(30452,{'x':3228.6,'y':450.0,'z':59.63},r)
        self.assertEqual(p,POINTS[30449]);self.assertTrue(r['central_approach_reached'])

    def test_reaching_the_west_platform_releases_the_northbound_route(self):
        r={'central_approach_reached':True}
        self.assertEqual(approach_point(30452,{'x':3137.6,'y':512.9,'z':89.3},r),POINTS[30452])
        self.assertTrue(r['west_approach_reached'])

    def test_other_goal_does_not_revisit_the_west_platform(self):
        self.assertEqual(approach_point(30451,{'x':3239,'y':657,'z':86},{}),POINTS[30451])

    def test_same_horizontal_place_on_the_lower_floor_is_not_west_arrival(self):
        r={'central_approach_reached':True}
        self.assertEqual(approach_point(30452,{'x':3145,'y':521,'z':58.6},r),POINTS[30449])
        self.assertFalse(r.get('west_approach_reached',False))


if __name__=='__main__':unittest.main()

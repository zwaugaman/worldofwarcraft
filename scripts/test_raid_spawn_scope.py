import unittest
from raid_spawn_clearance import audit_spawn_clearance

class SpawnScopeTests(unittest.TestCase):
    def audit(self,rows=None,units=None,**extra):
        return audit_spawn_clearance(rows if rows is not None else [[1,16163,3000],[2,16163,3000]],1000000,{16163},600,[] if units is None else units,spawn_ids={1,2},bounds={'x':(2700,2890),'y':(-3180,-3030),'z':(265,280)},**extra)
    def test_exact_static_set_required_even_when_entry_coverage_matches(self):
        self.assertTrue(self.audit()['passed'])
        self.assertFalse(self.audit([[1,16163,3000]])['passed'])
        self.assertFalse(self.audit([[1,16163,3000],[3,16163,3000]])['passed'])
    def test_known_other_floor_is_not_room_contradiction(self):
        unit={'entry':16163,'health':100,'position':{'x':2800,'y':-3100,'z':298}}
        self.assertTrue(self.audit(units=[unit])['passed'])
        unit['position']['z']=267
        self.assertFalse(self.audit(units=[unit])['passed'])
    def test_unknown_pose_and_health_cannot_exclude_a_possible_hostile(self):
        for unit in ({'entry':16163,'health':100},{'entry':16163,'position':{'x':2800,'y':-3100,'z':267}}):
            with self.subTest(unit):self.assertFalse(self.audit(units=[unit])['passed'])
    def test_horizon_still_strict(self):
        self.assertFalse(self.audit([[1,16163,1600],[2,16163,3000]])['passed'])
    def test_scope_validation(self):
        for ids,bounds in [(set(),None),({True},None),([1,True],None),(1,None),({1},{'z':(265,280)}),({1},{'x':(0,1),'y':(0,1),'z':(float('nan'),2)})]:
            with self.subTest(ids=ids,bounds=bounds),self.assertRaises(ValueError):audit_spawn_clearance([],1000,{16163},spawn_ids=ids,bounds=bounds)

if __name__=='__main__':unittest.main()

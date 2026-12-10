import unittest
from raid_spawn_clearance import audit_spawn_clearance

class SpawnClearanceTests(unittest.TestCase):
 def audit(self,rows=None,units=None):return audit_spawn_clearance(rows if rows is not None else [['1','16018','2000']],1000000,{16018},500,[] if units is None else units)
 def test_future_instance_respawn_passes(self):self.assertTrue(self.audit()['passed'])
 def test_missing_respawn_fails(self):self.assertFalse(self.audit([['1','16018','NULL']])['passed'])
 def test_exact_horizon_is_not_beyond(self):self.assertFalse(self.audit([['1','16018','1500']])['passed'])
 def test_empty_spawn_set_fails(self):self.assertFalse(self.audit([])['passed'])
 def test_missing_required_type_fails(self):self.assertFalse(audit_spawn_clearance([['1','16018','2000']],1000000,{16018,16020},500,[])['passed'])
 def test_duplicate_static_spawn_fails(self):self.assertFalse(self.audit([['1','16018','2000'],['1','16018','2000']])['passed'])
 def test_living_cache_contradicts_persisted_death(self):self.assertFalse(self.audit(units=[{'entry':16018,'health':100}])['passed'])
 def test_unknown_life_is_not_dead(self):self.assertFalse(self.audit(units=[{'entry':16018}])['passed'])
 def test_observed_zero_is_retained(self):self.assertTrue(self.audit(units=[{'entry':16018,'health':0}])['passed'])
 def test_unknown_scan_fails(self):self.assertFalse(audit_spawn_clearance([['1','16018','2000']],1000000,{16018},500,None)['passed'])
 def test_invalid_clock_rejected(self):
  for t in [True,float('nan'),-1]:
   with self.subTest(t=t),self.assertRaises(ValueError):audit_spawn_clearance([],t,{16018},0,[])

if __name__=='__main__':unittest.main()

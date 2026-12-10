import unittest
from raid_spawn_clearance import audit_spawn_clearance

class ClearanceRemaining(unittest.TestCase):
 def audit(self,rows,units=None):
  return audit_spawn_clearance(rows,1000000,(16145,16146),710,[]if units is None else units,spawn_ids=(11,12))
 def test_required_horizon_is_distinct_from_actual_remaining_time(self):
  r=self.audit([('11','16145','1842'),('12','16146','1900')])
  self.assertTrue(r['passed']);self.assertEqual(r['minimum_remaining_seconds'],710)
  self.assertEqual(r['required_remaining_game_seconds'],710);self.assertEqual(r['earliest_remaining_game_seconds'],842)
 def test_expired_known_respawn_is_a_negative_remaining_time(self):
  r=self.audit([('11','16145','999'),('12','16146','1900')])
  self.assertFalse(r['passed']);self.assertTrue(r['respawn_times_complete']);self.assertEqual(r['earliest_remaining_game_seconds'],-1)
 def test_unknown_missing_malformed_or_duplicate_rows_have_no_complete_minimum(self):
  for rows in ([('11','16145','NULL'),('12','16146','1900')],[('12','16146','1900')],[('11','16145','bad'),('12','16146','1900')],[('11','16145','1842'),('11','16146','1900')]):
   with self.subTest(rows=rows):
    r=self.audit(rows);self.assertFalse(r['passed']);self.assertFalse(r['respawn_times_complete']);self.assertIsNone(r['earliest_remaining_game_seconds'])
 def test_positive_live_contradiction_does_not_erase_known_respawn_observations(self):
  r=self.audit([('11','16145','1842'),('12','16146','1900')],[{'entry':16145,'health':10}])
  self.assertFalse(r['passed']);self.assertEqual(r['earliest_remaining_game_seconds'],842);self.assertTrue(r['respawn_times_complete'])

if __name__=='__main__':unittest.main()

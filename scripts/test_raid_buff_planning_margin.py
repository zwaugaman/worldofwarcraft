import json
from pathlib import Path
import unittest
import raid_tactics as rt
from test_raid_buff_coverage import fixture

class BuffPlanningMargin(unittest.TestCase):
 def test_currently_sufficient_buff_is_refreshed_if_the_phase_can_cross_its_minimum(self):
  raid,roster=fixture();raid.minimum_long_buff_seconds=1200
  a=next(a for a in roster['Main']['auras']if a['spell']==48162);a['seconds_left']=1210
  evidence={};planned=rt.buff_configs(raid,evidence=evidence)
  row=next(b for b in planned['Priest']['buffs']if b['spell']==48162 and b['target']=='Main')
  self.assertTrue(row['force_refresh']);self.assertEqual(row['minimum_remaining_seconds'],1200)
  self.assertEqual(evidence['planning_lifetime_margin_seconds'],210)
  self.assertEqual(rt._missing_buffs(evidence['desired'],roster),{})
  a['seconds_left']=1190;self.assertIn('Priest',rt._missing_buffs(evidence['desired'],roster))
 def test_full_buffs_remain_idempotent_and_permanent_auras_gain_no_lifetime(self):
  raid,_=fixture();evidence={};self.assertEqual(rt.buff_configs(raid,evidence=evidence),{})
  tree=next(b for b in evidence['desired']['Druid']['buffs']if b['name']=='Tree of Life');self.assertNotIn('minimum_remaining_seconds',tree)
 def test_margin_does_not_modify_the_callers_final_requirements(self):
  raid,roster=fixture();raid.minimum_long_buff_seconds=1200;evidence={};rt.buff_configs(raid,evidence=evidence)
  before=json.dumps(evidence['desired'],sort_keys=True);rt._missing_buffs(evidence['desired'],roster,remaining_margin=210)
  self.assertEqual(json.dumps(evidence['desired'],sort_keys=True),before)
 def test_invalid_margins_are_rejected(self):
  for v in (True,-1,float('nan'),float('inf')):
   with self.assertRaises(ValueError):rt._missing_buffs({}, {},remaining_margin=v)

if __name__=='__main__':unittest.main()

import unittest
from raid_life_state import combat_life
class CombatLife(unittest.TestCase):
 def test_native_spirit_transformation_is_not_ordinary_living(self):
  row={'alive':True,'health':{'current':2,'max':14030},'auras':[{'spell':27827,'seconds_left':11.5}]}
  self.assertEqual(combat_life(row),'spirit_of_redemption');self.assertIs(row['alive'],True)
 def test_zero_remaining_active_spirit_stays_nonparticipating_until_observed_removed(self):
  self.assertEqual(combat_life({'alive':True,'auras':[{'spell':27827,'seconds_left':0}]}),'spirit_of_redemption')
 def test_talent_and_feign_death_are_not_the_spirit_transformation(self):
  for spell in[20711,5384,19752]:self.assertEqual(combat_life({'alive':True,'auras':[{'spell':spell}]}),'ordinary_living')
 def test_native_death_is_preserved(self):self.assertEqual(combat_life({'alive':False,'auras':None}),'dead')
 def test_missing_or_malformed_evidence_is_not_converted_to_living(self):
  for row in[None,{}, {'alive':1,'auras':[]},{'alive':True},{'alive':True,'auras':{}},{'alive':True,'auras':[{}]}]:self.assertEqual(combat_life(row),'unknown')
 def test_explicit_living_empty_aura_state_is_valid(self):self.assertEqual(combat_life({'alive':True,'auras':[]}),'ordinary_living')
if __name__=='__main__':unittest.main()

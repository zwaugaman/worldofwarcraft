import copy,unittest
from raid_targets import hostile_creature
class TargetTests(unittest.TestCase):
 def setUp(self):
  self.u={'guid':'1','kind':'creature','entry':15981,'health':100,'level':81,'unit_flags':0x80000,'position':{'z':259}}
  self.rich={'guid':'1','attackable':True,'reaction':'hostile'}
 def test_native_hostile(self):self.assertTrue(hostile_creature(self.u,self.rich,minimum_z=250))
 def test_friendly_pet_combat_flag_is_insufficient(self):
  self.u['entry']=7432;self.rich.update(attackable=False,reaction='friendly')
  self.assertFalse(hostile_creature(self.u,self.rich))
 def test_missing_or_different_evidence(self):
  for r in (None,{},dict(self.rich,guid='2'),dict(self.rich,attackable=False),dict(self.rich,reaction='neutral')):
   self.assertFalse(hostile_creature(self.u,r))
 def test_protected_boss_and_low_floor(self):
  self.assertFalse(hostile_creature(self.u,self.rich,excluded_entries={15981}))
  self.u['position']['z']=239;self.assertFalse(hostile_creature(self.u,self.rich,minimum_z=250))
 def test_dead_unknown_and_critter(self):
  for update in ({'health':0},{'health':None},{'health':float('nan')},{'level':1},{'level':float('inf')},{'kind':'player'},{'entry':None}):
   self.assertFalse(hostile_creature(dict(self.u,**update),self.rich))
if __name__=='__main__':unittest.main()

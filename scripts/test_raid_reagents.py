import unittest
from types import SimpleNamespace
from raid_supplies import require_spell_reagents,require_level80_rebirth_supplies,require_level80_blessing_supplies
class ReagentTests(unittest.TestCase):
 def raid(self,count=2,known=True):
  calls=[]
  def lua(name,source):calls.append(source);return {'known':known,'counts':{'44614':count}}
  return SimpleNamespace(actors=[{'Char':'Druid','Class':'druid'}],lua=lua),calls
 def test_present_known_spell_and_stack(self):
  r,c=self.raid();v=require_level80_rebirth_supplies(r);self.assertTrue(v['actors']['Druid']['passed']);self.assertEqual(len(c),1);self.assertIn('items.count',c[0]);self.assertNotIn('items.use',c[0])
 def test_zero_native_stack_blocks_before_actions(self):
  r,c=self.raid(0)
  with self.assertRaises(RuntimeError) as caught:require_level80_rebirth_supplies(r)
  self.assertEqual(caught.exception.supply_evidence['actors']['Druid']['reagents']['44614']['count'],0)
 def test_unknown_count_is_not_zero_or_success(self):
  for count in (None,True,'20',-1):
   r,_=self.raid(count)
   with self.assertRaises(RuntimeError):require_level80_rebirth_supplies(r)
 def test_unknown_spell_is_not_a_capability(self):
  r,_=self.raid(20,False)
  with self.assertRaises(RuntimeError):require_level80_rebirth_supplies(r)
 def test_minimum_is_a_count_not_truthiness(self):
  r,_=self.raid(1)
  with self.assertRaises(RuntimeError):require_spell_reagents(r,{'Druid':{'spell':48477,'reagents':{44614:2}}})
 def test_no_druid_does_not_make_a_native_call(self):
  r,c=self.raid();r.actors=[];self.assertEqual(require_level80_rebirth_supplies(r)['actors'],{});self.assertEqual(c,[])
 def test_foreign_actor_is_refused_before_read(self):
  r,c=self.raid()
  with self.assertRaises(ValueError):require_spell_reagents(r,{'Foreign':{'spell':48477,'reagents':{44614:1}}})
  self.assertEqual(c,[])
 def test_invalid_contract_is_refused_before_read(self):
  r,c=self.raid()
  for plan in ({'spell':True,'reagents':{44614:1}},{'spell':48477,'reagents':{44614:True}},{'spell':48477,'reagents':{}}):
   with self.assertRaises(ValueError):require_spell_reagents(r,{'Druid':plan})
  self.assertEqual(c,[])
 def test_blessing_reserve_refuses_short_fresh_class_set(self):
  for count in (0,8,9):
   calls=[]
   def lua(name,source):calls.append((name,source));return {'known':True,'counts':{'21177':count}}
   r=SimpleNamespace(actors=[{'Char':'Paladin','Class':'paladin'},{'Char':'Warrior','Class':'warrior'}],lua=lua)
   with self.subTest(count=count):
    if count<9:
     with self.assertRaises(RuntimeError) as error:require_level80_blessing_supplies(r)
     self.assertEqual(error.exception.supply_evidence['actors']['Paladin']['reagents']['21177']['count'],count)
    else:self.assertTrue(require_level80_blessing_supplies(r)['actors']['Paladin']['passed'])
    self.assertEqual(len(calls),1);self.assertEqual(calls[0][0],'Paladin');self.assertNotIn('spells.cast',calls[0][1])
if __name__=='__main__':unittest.main()

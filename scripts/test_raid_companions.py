import copy,unittest
from unittest.mock import patch
from raid_companions import audit_companion_placement,require_companion_placement,settle_companion_placement

class CompanionPlacementTests(unittest.TestCase):
 def setUp(self):
  self.row={'position':{'x':0,'y':0,'z':294},'pet':{'guid':'pet','health':{'current':100,'max':100}},'unit':{'guid':'pet','position':{'x':3,'y':0,'z':294}}}
 def audit(self):return audit_companion_placement({'hunter':self.row})
 def test_same_floor_and_nearby_passes(self):self.assertTrue(self.audit()['passed'])
 def test_deep_companion_pose_fails_even_with_full_health(self):
  self.row['unit']['position']['z']=142;self.assertFalse(self.audit()['passed'])
 def test_unknown_pose_stays_unknown(self):
  self.row['unit'].pop('position');self.assertEqual(self.audit()['characters']['hunter']['reason'],'companion_pose_unknown')
 def test_wrong_identity_fails(self):
  self.row['unit']['guid']='foreign';self.assertFalse(self.audit()['passed'])
 def test_dead_pet_fails(self):
  self.row['pet']['health']['current']=0;self.assertFalse(self.audit()['passed'])
 def test_far_same_height_fails(self):
  self.row['unit']['position']['x']=40;self.assertFalse(self.audit()['passed'])
 def test_uncertain_nonfinite_coordinates_fail(self):
  for bad in [None,float('nan'),float('inf'),True]:
   with self.subTest(bad=bad):self.row['unit']['position']['x']=bad;self.assertFalse(self.audit()['passed'])
 def test_invalid_policy_rejected(self):
  for bad in [0,-1,True,float('nan')]:
   with self.subTest(bad=bad),self.assertRaises(ValueError):audit_companion_placement({},maximum_distance=bad)
 def test_only_prepared_permanent_companion_classes_are_read(self):
  observed=[];row=self.row
  class Raid:
   actors=[{'Char':n,'Class':c} for n,c in [('h','hunter'),('w','warlock'),('m','mage')]]
   def lua(self,name,code):observed.append(name);return row
  self.assertTrue(require_companion_placement(Raid())['passed']);self.assertEqual(observed,['h','w'])
 def test_present_optional_mage_pet_must_match_owner_floor(self):
  row=copy.deepcopy(self.row);row['pet_guid']='pet';row['unit']['position']['z']=128
  class Raid:
   actors=[{'Char':'mage','Class':'mage'}]
   def lua(self,*args):return row
  with self.assertRaises(RuntimeError):require_companion_placement(Raid(),include_mage_pet=True)
 def test_absent_optional_mage_pet_is_recorded_separately(self):
  class Raid:
   actors=[{'Char':'mage','Class':'mage'}]
   def lua(self,*args):return {'position':{'x':0,'y':0,'z':294}}
  r=require_companion_placement(Raid(),include_mage_pet=True)
  self.assertTrue(r['passed']);self.assertEqual(r['optional_companions']['mage']['status'],'optional_companion_not_observed')
 def test_known_mage_pet_without_usable_observation_is_not_absent(self):
  class Raid:
   actors=[{'Char':'mage','Class':'mage'}]
   def lua(self,*args):return {'pet_guid':'pet','position':{'x':0,'y':0,'z':294}}
  with self.assertRaises(RuntimeError):require_companion_placement(Raid(),include_mage_pet=True)

class NativeFollowingSettling(unittest.TestCase):
 def raid(self,frames):
  class Raid:
   actors=[{'Char':'hunter','Class':'hunter'}];io_deadline=None
   def __init__(self):self.count=0
   def lua(self,*args):
    row=copy.deepcopy(frames[min(self.count,len(frames)-1)]);self.count+=1;return row
  return Raid()
 def frame(self,now,distance,**extra):
  return {'guid':'3','alive':True,'combat':False,'now_ms':now,'speed':1,'claim_owner':'owned','config_owner':'owned','position':{'x':0,'y':0,'z':293},'pet_guid':'pet','pet':{'guid':'pet','command':'follow','health':{'current':100,'max':100}},'unit':{'guid':'pet','position':{'x':distance,'y':0,'z':293}},**extra}
 def test_following_native_pet_may_settle_without_a_new_command(self):
  raid=self.raid([self.frame(10000,84),self.frame(13000,60),self.frame(22000,3)])
  with patch('raid_companions.time.sleep'):r=settle_companion_placement(raid,'owned')
  self.assertTrue(r['passed']);self.assertTrue(r['settled']);self.assertFalse(r['movement_requested']);self.assertEqual(len(r['settling_observations']),3);self.assertIsNone(raid.io_deadline)
 def test_deep_floor_mismatch_is_not_a_pending_follow(self):
  f=self.frame(10000,84);f['unit']['position']['z']=128;raid=self.raid([f])
  with self.assertRaises(RuntimeError):settle_companion_placement(raid,'owned')
  self.assertEqual(raid.count,1)
 def test_stalled_following_does_not_wait_indefinitely(self):
  raid=self.raid([self.frame(10000,84),self.frame(15000,84)])
  with patch('raid_companions.time.sleep'),self.assertRaisesRegex(RuntimeError,'No observed progress'):settle_companion_placement(raid,'owned')
 def test_owner_change_and_combat_interrupt_readiness(self):
  for update in [{'claim_owner':'new'},{'combat':True}]:
   with self.assertRaisesRegex(RuntimeError,'owner/quiet'):settle_companion_placement(self.raid([self.frame(10000,84,**update)]),'owned')
 def test_positive_motion_still_has_a_game_budget(self):
  raid=self.raid([self.frame(10000,84),self.frame(31000,21)])
  with patch('raid_companions.time.sleep'),self.assertRaises(TimeoutError):settle_companion_placement(raid,'owned')
 def test_late_ready_observation_does_not_replace_the_expired_budget(self):
  raid=self.raid([self.frame(10000,84),self.frame(31000,3)])
  with patch('raid_companions.time.sleep'),self.assertRaises(TimeoutError):settle_companion_placement(raid,'owned')

if __name__=='__main__':unittest.main()

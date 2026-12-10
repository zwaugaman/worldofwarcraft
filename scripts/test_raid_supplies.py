from types import SimpleNamespace
import unittest
from raid_supplies import require_ranged_supplies
class RangedSupplyTests(unittest.TestCase):
 def fixture(self,subclass=3,count=1000):
  rows=[{'entry':1,'equipped':True,'bag_slot':17,'class':'weapon','subclass':subclass},
        {'entry':2,'class':'projectile','subclass':3,'usable':True,'count':count}]
  return SimpleNamespace(actors=[{'Char':'Hunter','Spec':'marksmanship'}]),{'Hunter':{'items':rows}}
 def test_full_compatible_stock(self):
  r,s=self.fixture();self.assertEqual(require_ranged_supplies(r,s)['Hunter']['compatible_ammunition_count'],1000)
 def test_empty_and_insufficient_are_refused(self):
  for count in (0,999):
   r,s=self.fixture(count=count)
   with self.assertRaisesRegex(RuntimeError,'below preparation minimum'):require_ranged_supplies(r,s)
 def test_arrows_and_bullets_are_not_interchangeable(self):
  for subclass in (2,18):
   r,s=self.fixture(subclass=subclass)
   with self.assertRaises(RuntimeError):require_ranged_supplies(r,s)
 def test_unusable_or_invalid_count_is_not_stock(self):
  for change in ({'usable':False},{'count':True},{'count':'1000'}):
   r,s=self.fixture();s['Hunter']['items'][1].update(change)
   with self.assertRaises(RuntimeError):require_ranged_supplies(r,s)
 def test_missing_weapon_and_inventory_remain_unknown(self):
  r,s=self.fixture();s['Hunter']['items']=[]
  with self.assertRaisesRegex(RuntimeError,'weapon unknown'):require_ranged_supplies(r,s)
  s['Hunter']['items']=None
  with self.assertRaisesRegex(RuntimeError,'inventory unknown'):require_ranged_supplies(r,s)
 def test_counts_split_stacks_and_does_not_claim_selection(self):
  r,s=self.fixture(count=600);s['Hunter']['items'].append(dict(s['Hunter']['items'][1],count=400))
  report=require_ranged_supplies(r,s)['Hunter'];self.assertEqual(report['compatible_ammunition_count'],1000);self.assertIn('not independently observed',report['equipped_ammunition_selection'])
 def test_no_hunter_does_not_query_native_inventory(self):
  self.assertEqual(require_ranged_supplies(SimpleNamespace(actors=[{'Char':'Mage','Spec':'frost'}])),{})
 def test_cold_metadata_is_reobserved_readonly(self):
  r,s=self.fixture();known=s['Hunter']['items'];cold=[known[0],dict(known[1],name='',**{'class':''})]
  calls=[]
  def read(name,code):calls.append((name,code));return known
  r.lua=read
  report=require_ranged_supplies(r,{'Hunter':{'items':cold}})['Hunter']
  self.assertEqual(len(calls),1);self.assertEqual(report['compatible_ammunition_count'],1000);self.assertTrue(report['metadata_reobservations'])
 def test_unknown_metadata_does_not_become_empty_supply(self):
  r,s=self.fixture();s['Hunter']['items'][1].update(name='',**{'class':''})
  with self.assertRaisesRegex(RuntimeError,'metadata remains unknown'):require_ranged_supplies(r,s)
if __name__=='__main__':unittest.main()

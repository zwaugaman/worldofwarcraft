import unittest
from raid_tactics import broken_equipment
class DurabilityTests(unittest.TestCase):
 def check(self,item):return broken_equipment({'Tank':{'items':[{'name':'Shield','equipped':True,**item}]}})['Tank']
 def test_native_broken_flag_survives_omitted_zero(self):self.assertEqual(self.check({'broken':True,'max_durability':100}),['Shield'])
 def test_explicit_zero_requires_repair(self):self.assertEqual(self.check({'durability':0,'max_durability':100}),['Shield'])
 def test_positive_wear_does_not_disable_stats(self):self.assertEqual(self.check({'durability':1,'max_durability':100}),[])
 def test_unknown_durability_is_not_invented_zero(self):self.assertEqual(self.check({'max_durability':100}),[])
 def test_bag_item_does_not_fail_equipped_check(self):self.assertEqual(self.check({'equipped':False,'broken':True}),[])
if __name__=='__main__':unittest.main()

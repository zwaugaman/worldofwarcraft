import unittest
from types import SimpleNamespace
from raid_supplies import require_level80_preparation_reagents

class PreparationReagentTests(unittest.TestCase):
    def fixture(self,counts=None):
        calls=[]
        def read(name,code):
            calls.append((name,code));return {'known':True,'counts':(counts or {}).get(name,{'44605':2,'44615':6,'17020':2})}
        raid=SimpleNamespace(actors=[{'Char':n,'Class':c} for n,c in [('D','druid'),('P','priest'),('M','mage'),('W','warrior')]],lua=read)
        return raid,calls
    def test_complete_two_group_reserve_is_readonly(self):
        raid,calls=self.fixture();report=require_level80_preparation_reagents(raid)
        self.assertEqual(set(report['actors']),{'D','P','M'})
        self.assertTrue(all(v['passed'] for v in report['actors'].values()))
        self.assertTrue(all('items.count(' in code and 'additem' not in code for _,code in calls))
    def test_missing_gift_reagent_is_refused_before_preparation(self):
        raid,calls=self.fixture({'D':{'44605':0}})
        with self.assertRaises(RuntimeError) as caught:require_level80_preparation_reagents(raid)
        self.assertFalse(caught.exception.supply_evidence['actors']['D']['passed'])
        self.assertEqual(len(calls),1)
    def test_partial_or_unknown_prayer_reserve_fails(self):
        for count in (5,None,True):
            raid,_=self.fixture({'P':{'44615':count}})
            with self.subTest(count),self.assertRaises(RuntimeError):require_level80_preparation_reagents(raid)

if __name__=='__main__':unittest.main()

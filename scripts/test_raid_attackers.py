import unittest
from raid_attackers import native_attackers

class NativeAttackerTests(unittest.TestCase):
    def fixture(self):
        return {'kind':'creature','guid':'1001','entry':29818,'health':100,'position':{'z':241}}, {'kind':'melee','t':1000,'src':{'guid':'1001','entry':29818},'dst':{'guid':'5'}}
    def run_case(self,u=None,e=None,**kw):
        a,b=self.fixture();return native_attackers([a if u is None else u],[b if e is None else e],{'5'},1001,minimum_z=238,maximum_z=248,**kw)
    def test_new_summon_is_discovered_after_native_melee(self):self.assertIn('1001',self.run_case())
    def test_absorbed_or_dodged_melee_still_establishes_an_attack(self):
        _,e=self.fixture();e.update(amount=0,outcome='dodge');self.assertIn('1001',self.run_case(e=e))
    def test_positive_direct_spell_and_dot_are_attack_evidence(self):
        for kind in ('spell','dot'):
            _,e=self.fixture();e.update(kind=kind,spell=55314,amount=900)
            with self.subTest(kind):self.assertIn('1001',self.run_case(e=e))
    def test_target_word_and_combat_flag_alone_are_insufficient(self):
        u,_=self.fixture();u.update(target='5',unit_flags=0x80000);self.assertEqual(self.run_case(u=u,e={}),{})
    def test_heals_and_zero_damage_spells_are_not_attacks(self):
        for kind,amount in [('heal',1000),('hot',1000),('spell',0)]:
            _,e=self.fixture();e.update(kind=kind,spell=123,amount=amount)
            with self.subTest(kind=kind,amount=amount):self.assertEqual(self.run_case(e=e),{})
    def test_other_victim_wrong_entry_and_guid_do_not_bind(self):
        for change in ({'dst':{'guid':'99'}},{'src':{'guid':'1001','entry':16163}},{'src':{'guid':'1002','entry':29818}}):
            _,e=self.fixture();e.update(change)
            with self.subTest(change):self.assertEqual(self.run_case(e=e),{})
    def test_stale_future_and_invalid_times_are_refused(self):
        for stamp in (-6000,1002,True,float('nan')):
            _,e=self.fixture();e['t']=stamp
            with self.subTest(stamp):self.assertEqual(self.run_case(e=e),{})
    def test_declared_allies_and_encounters_are_excluded(self):
        self.assertEqual(self.run_case(excluded_guids={'1001'}),{})
        self.assertEqual(self.run_case(excluded_entries={29818}),{})
    def test_unknown_dead_or_other_floor_units_are_not_adopted(self):
        for change in ({'health':None},{'health':0},{'health':True},{'position':{'z':298}},{'kind':'player'}):
            u,_=self.fixture();u.update(change)
            with self.subTest(change):self.assertEqual(self.run_case(u=u),{})
    def test_invalid_clock_age_or_room_bounds_are_refused(self):
        for now,options in [(-1,{}),(True,{}),(1000,{'max_age_ms':0}),(1000,{'minimum_z':float('nan')}),(1000,{'minimum_z':248,'maximum_z':238})]:
            with self.subTest(now=now,options=options),self.assertRaises(ValueError):native_attackers([],[],{'5'},now,**options)

if __name__=='__main__':unittest.main()

"""Offline ownership and native-observation guards for the one-party rescue."""
import copy
import unittest
from unittest.mock import patch

import manage as m
import stone_rescue as rescue
import travel


class RescueTests(unittest.TestCase):
    def setUp(self):
        self.saved={'owner':'ours','characters':{'Tank':{'guid':'1'},'Healer':{'guid':'2'}}}
        self.actors={name:dict(guid=a['guid'],owner='ours',level=60,alive=True,ghost=False,combat=False)
                     for name,a in self.saved['characters'].items()}
        self.stone=dict(rescue.REFERENCE,entry=42,type=23,min_level=15)

    def test_exact_quiet_owned_party_is_accepted(self):
        rescue.require_party(self.actors,self.saved)

    def test_roster_identity_life_and_combat_changes_are_refused(self):
        for field,value in [('guid','other'),('owner','foreign'),('level',61),('alive',False),('ghost',True),('combat',True)]:
            with self.subTest(field=field):
                actors=copy.deepcopy(self.actors);actors['Healer'][field]=value
                with self.assertRaises(RuntimeError):rescue.require_party(actors,self.saved)
        with self.assertRaises(RuntimeError):rescue.require_party({'Tank':self.actors['Tank']},self.saved)

    def test_only_native_appropriate_nearby_stones_are_chosen(self):
        invalid=[dict(self.stone,type=18),dict(self.stone,map=429),dict(self.stone,min_level=61),
                 dict(self.stone,x=float('nan')),dict(self.stone,x=0)]
        self.assertEqual(rescue.choose_stone(invalid+[self.stone]),self.stone)
        with self.assertRaises(RuntimeError):rescue.choose_stone(invalid)

    def test_ritual_requires_fresh_observed_guid_entry_and_proximity(self):
        old=dict(self.stone,guid='old',entry=100)
        fresh=dict(old,guid='new')
        far=dict(fresh,guid='far',x=0)
        unknown=dict(fresh,guid='unknown',entry=200)
        self.assertEqual(rescue.choose_ritual([old,far,unknown,fresh],{'old'},{100},self.stone),fresh)
        self.assertIsNone(rescue.choose_ritual([old,far,unknown],{'old'},{100},self.stone))

    def test_summon_must_be_fresh_unexpired_and_from_our_participant(self):
        offer={'seq':8,'type':'summon_request','data':{'from':{'guid':'1'},'seconds_left':30}}
        self.assertEqual(rescue.owned_offer([offer],7,{'1'}),offer)
        for event in [dict(offer,seq=7),dict(offer,type='teleport'),
                      dict(offer,data={'from':{'guid':'foreign'},'seconds_left':30}),
                      dict(offer,data={'from':{'guid':'1'},'seconds_left':0})]:
            with self.subTest(event=event):self.assertIsNone(rescue.owned_offer([event],7,{'1'}))

    def test_north_return_uses_its_own_exit_before_west_entrance(self):
        with patch.object(travel,'walk') as walk,patch.object(travel,'cross') as cross,patch.object(travel,'activate') as activate:
            travel.transition(object(),'north','west')
        self.assertEqual([call.args[1] for call in cross.call_args_list],[3193,3186])
        self.assertEqual(walk.call_args_list[0].args[2][-1],(255.249,-16.0561,-2.58737))
        activate.assert_called_once_with(unittest.mock.ANY,'west')


if __name__=='__main__':unittest.main(verbosity=2)

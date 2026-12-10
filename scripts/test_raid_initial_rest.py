import unittest
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch
import raid_tactics as tactics

class InitialRestTests(unittest.TestCase):
 def test_resurrected_hunter_has_mana_for_required_pet_revive(self):
  raid=SimpleNamespace(actors=[{'Char':'Hunter'}]);state={'mana':0,'revive':False}
  def phase(r,configs,directory,label,**kwargs):
   self.assertEqual(configs['Hunter']['phase'],'rest');state['mana']=100
  def pets(r,directory,**kwargs):
   if state['mana']<40:raise RuntimeError('native Revive Pet no_power')
   state['mana']-=40;state['revive']=True
  healthy={'Hunter':{'alive':True,'combat':False,'items':[],'health':{'current':100,'max':100},'power':{'type':'mana','current':100,'max':100}}}
  with TemporaryDirectory() as directory,patch.object(tactics,'prepare_builds'),patch.object(tactics,'prepare_phase',side_effect=phase),patch.object(tactics,'prepare_pets',side_effect=pets),patch.object(tactics,'prepare_buffs'),patch.object(tactics,'build_preflight',return_value=healthy):
   tactics.prepare(raid,Path(directory))
  self.assertTrue(state['revive']);self.assertEqual(state['mana'],100)
 def test_refused_initial_rest_does_not_spend_pet_actions(self):
  raid=SimpleNamespace(actors=[{'Char':'Hunter'}])
  with TemporaryDirectory() as directory,patch.object(tactics,'prepare_builds'),patch.object(tactics,'prepare_phase',side_effect=RuntimeError('required_drink_refused')),patch.object(tactics,'prepare_pets') as pets:
   with self.assertRaisesRegex(RuntimeError,'drink_refused'):tactics.prepare(raid,Path(directory))
   pets.assert_not_called()
if __name__=='__main__':unittest.main()

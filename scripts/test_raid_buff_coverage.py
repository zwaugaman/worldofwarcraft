"""A caster keeping its group buff must not hide an unbuffed resurrected tank."""
import copy,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import raid_tactics as rt

SPELLS={'Inner Fire':48168,'Prayer of Fortitude':48162,'Prayer of Spirit':48074,
 'Gift of the Wild':48470,'Tree of Life':33891,'Ice Armor':43008,'Arcane Brilliance':43002}
GROUP={'Priest':(48162,48074),'Druid':(48470,),'Mage':(43002,)}
def aura(spell,caster):return {'spell':spell,'harmful':False,'caster':{'guid':caster},'duration':3600,'seconds_left':3000}
def fixture():
 actors=[{'Char':n,'Class':c,'Spec':s} for n,c,s in [('Main','warrior','target_only'),('Priest','priest','holy'),('Druid','druid','restodruid'),('Mage','mage','frost')]]
 roster={a['Char']:{'guid':a['Char'],'class':a['Class'],'auras':[],'now_ms':1000,'simulation_speed':1} for a in actors}
 for caster,spells in GROUP.items():
  for state in roster.values():state['auras'] += [aura(s,caster) for s in spells]
 for caster,spell in [('Priest',48168),('Druid',33891),('Mage',43008)]:roster[caster]['auras'].append(aura(spell,caster))
 r=SimpleNamespace(actors=actors,roles={'Main':'Tank','Priest':'Healer','Druid':'Healer','Mage':'DPS'})
 r.lua=lambda n,code:({'guid':n,'spells':SPELLS} if 'spells.find' in code else copy.deepcopy(roster[n]))
 r.each=lambda fn:{a['Char']:fn(a) for a in actors}
 return r,roster
class RaidBuffCoverageTests(unittest.TestCase):
 def test_resurrected_tank_gets_every_missing_group_buff(self):
  r,states=fixture();states['Main']['auras']=[]
  plan=rt.buff_configs(r)
  self.assertEqual(set(plan),set(GROUP))
  for name,spells in GROUP.items():
   self.assertEqual({b['spell'] for b in plan[name]['buffs']},set(spells))
   self.assertEqual({b['target'] for b in plan[name]['buffs']},{'Main'})
   self.assertTrue(all(b.get('force_refresh') for b in plan[name]['buffs']))
 def test_each_group_buff_requires_recipient_proof(self):
  for caster,spells in GROUP.items():
   for spell in spells:
    with self.subTest(spell=spell):
     r,states=fixture();states['Main']['auras']=[a for a in states['Main']['auras'] if a['spell']!=spell]
     self.assertEqual([(b['spell'],b['target']) for b in rt.buff_configs(r).get(caster,{}).get('buffs',[])],[(spell,'Main')])
 def test_wrong_caster_does_not_prove_coverage(self):
  r,states=fixture();states['Main']['auras']=[aura(48162,'other')]
  self.assertIn(48162,{b['spell'] for b in rt.buff_configs(r).get('Priest',{}).get('buffs',[])})
 def test_fully_covered_raid_is_idempotent(self):
  r,_=fixture();self.assertEqual(rt.buff_configs(r),{})
 def test_phase_ack_cannot_replace_missing_tank_aura(self):
  r,states=fixture();states['Main']['auras']=[]
  with tempfile.TemporaryDirectory() as out,patch.object(rt,'prepare_phase') as phase:
   with self.assertRaisesRegex(RuntimeError,'postconditions were not observed'):rt.prepare_buffs(r,Path(out))
   phase.assert_called_once()
if __name__=='__main__':unittest.main()

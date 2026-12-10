import unittest
from types import SimpleNamespace
import raid_tactics as rt
from test_raid_buff_coverage import fixture,GROUP

class BuffLifetimeTests(unittest.TestCase):
 def test_water_shield_survives_the_preparation_phase_without_long_buff_floor(self):
  for remaining in (6.5,30,239,240,599,None):
   with self.subTest(remaining=remaining):
    raid=SimpleNamespace(actors=[{'Char':'Shaman','Spec':'elemental'}],roles={'Shaman':'DPS'},minimum_long_buff_seconds=1200)
    raid.each=lambda fn:{'Shaman':fn(raid.actors[0])}
    aura={'spell':57960,'caster':{'guid':'s'},'harmful':False,'duration':600}
    if remaining is not None:aura['seconds_left']=remaining
    raid.lua=lambda n,code:{'guid':'s','spells':{'Water Shield':57960}}if'spells.find'in code else{'guid':'s','class':'shaman','auras':[aura]}
    plan=rt.buff_configs(raid)
    if remaining is not None and remaining>=240:self.assertEqual(plan,{})
    else:
     buff=plan['Shaman']['buffs'][0];self.assertEqual(buff['minimum_remaining_seconds'],30)
     self.assertEqual(buff.get('force_refresh',False),remaining is not None and remaining>=30)
 def test_paladin_seals_need_the_preparation_lifetime(self):
  for spec,name,spell in [('protpaladin','Seal of Vengeance',31801),('holypaladin','Seal of Wisdom',20166)]:
   for remaining in (5,25,None,1199,1200,1700):
    with self.subTest(spec=spec,remaining=remaining):
     a={'spell':spell,'caster':{'guid':'p'},'harmful':False,'duration':1800}
     if remaining is not None:a['seconds_left']=remaining
     raid=SimpleNamespace(actors=[{'Char':'Paladin','Spec':spec}],roles={'Paladin':'Tank' if spec=='protpaladin' else 'Healer'},minimum_long_buff_seconds=1200)
     raid.each=lambda fn:{'Paladin':fn(raid.actors[0])}
     known={'Righteous Fury':25780,'Devotion Aura':48942,'Blessing of Sanctuary':20911,'Concentration Aura':19746,'Blessing of Kings':20217,name:spell}
     stable=[{'spell':v,'caster':{'guid':'p'},'harmful':False,'duration':3600,'seconds_left':3000} for v in known.values() if v!=spell]
     raid.lua=lambda n,code:{'guid':'p','spells':known} if 'spells.find' in code else {'guid':'p','class':'paladin','auras':[a]+stable}
     plan=rt.buff_configs(raid)
     if remaining is not None and remaining>=1200+rt.BUFF_PLANNING_LIFETIME_MARGIN:self.assertEqual(plan,{})
     else:
      expected={'name':name,'target':'p','minimum_remaining_seconds':1200,'spell':spell,'caster':'p'}
      if remaining is not None and remaining>=1200:expected['force_refresh']=True
      self.assertEqual(plan['Paladin']['buffs'],[expected])
 def test_expiring_recipient_group_buffs_are_refreshed(self):
  for caster,spells in GROUP.items():
   for spell in spells:
    with self.subTest(spell=spell):
     raid,roster=fixture();raid.minimum_long_buff_seconds=1200
     next(a for a in roster['Main']['auras'] if a['spell']==spell)['seconds_left']=25
     rows=rt.buff_configs(raid)[caster]['buffs']
     self.assertEqual(len(rows),1);self.assertEqual(rows[0]['spell'],spell);self.assertEqual(rows[0]['minimum_remaining_seconds'],1200);self.assertTrue(rows[0]['force_refresh'])
 def test_expiring_self_armor_is_refreshed(self):
  raid,roster=fixture();raid.minimum_long_buff_seconds=1200
  next(a for a in roster['Mage']['auras'] if a['spell']==43008)['seconds_left']=25
  rows=rt.buff_configs(raid)['Mage']['buffs'];self.assertEqual(rows[0]['spell'],43008);self.assertEqual(rows[0]['minimum_remaining_seconds'],1200)
 def test_unknown_long_buff_lifetime_is_not_presence_proof(self):
  raid,roster=fixture();raid.minimum_long_buff_seconds=1200
  a=next(a for a in roster['Main']['auras'] if a['spell']==48162);a.pop('seconds_left')
  self.assertIn('Priest',rt.buff_configs(raid))
 def test_permanent_form_needs_no_fabricated_lifetime(self):
  raid,roster=fixture();a=next(a for a in roster['Druid']['auras'] if a['spell']==33891);a.pop('seconds_left');a.pop('duration')
  self.assertEqual(rt.buff_configs(raid),{})
 def test_full_long_buffs_are_idempotent(self):
  raid,_=fixture();raid.minimum_long_buff_seconds=1200;self.assertEqual(rt.buff_configs(raid),{})
 def test_invalid_lifetime_is_rejected_before_observation(self):
  for value in (True,float('nan'),-1,1501):
   with self.subTest(value=value):
    raid,_=fixture();raid.minimum_long_buff_seconds=value;raid.each=lambda fn:self.fail('No native reads for invalid policy')
    with self.assertRaises(ValueError):rt.buff_configs(raid)
 def shadow_fixture(self):
  raid,roster=fixture();raid.include_shadow_protection=True;raid.minimum_long_buff_seconds=1200;original=raid.lua
  def read(name,code):
   result=original(name,code)
   if 'spells.find' in code:result={**result,'spells':{**result['spells'],'Prayer of Shadow Protection':48170}}
   return result
  raid.lua=read;return raid,roster
 def test_optional_shadow_protection_fits_its_twenty_minute_duration(self):
  raid,_=self.shadow_fixture();rows=rt.buff_configs(raid)['Priest']['buffs'];self.assertTrue(rows);self.assertTrue(all(b['spell']==48170 and b['minimum_remaining_seconds']==900 for b in rows))
 def test_observed_shadow_coverage_is_idempotent(self):
  raid,roster=self.shadow_fixture()
  for state in roster.values():state['auras'].append({'spell':48170,'harmful':False,'caster':{'guid':'Priest'},'duration':1200,'seconds_left':1150})
  self.assertEqual(rt.buff_configs(raid),{})
if __name__=='__main__':unittest.main()

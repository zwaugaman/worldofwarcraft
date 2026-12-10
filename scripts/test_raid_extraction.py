import unittest
from unittest.mock import patch
from raid_postkill import settle_extracted_survivors

class FakeRaid:
 def __init__(self):self.clock=0;self.speed=1;self.mutate=lambda rows:None
 def lua(self,name,code):raise AssertionError('No mutation or raw action may be issued')
 def each(self,fn):
  rows={n:{'alive':True,'combat':False,'health':{'current':100,'max':100},'auras':[],'now_ms':int(self.clock*1000*self.speed),'speed':self.speed,'tasks':[{'id':1,'state':'waiting'}],'owned_ids':[1]} for n in ('Tank','Healer')}
  self.mutate(rows);return rows

class ExtractedSurvivorTests(unittest.TestCase):
 def run_guard(self,r,**kw):
  with patch('raid_postkill.time.monotonic',side_effect=lambda:r.clock),patch('raid_postkill.time.sleep',side_effect=lambda v:setattr(r,'clock',r.clock+v)):
   return settle_extracted_survivors(r,['Tank','Healer'],'owner',hazard_spells=(29204,),game_seconds=3,wall_seconds=5,**kw)
 def test_empty_combat_does_not_clear_doom(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Tank'].update(auras=[{'spell':29204}])
  v=self.run_guard(r);self.assertFalse(v['passed']);self.assertIn('game budget',v.get('error','').lower())
 def test_existing_dead_actor_does_not_require_a_fake_resurrection(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Tank'].update(alive=False,health={'current':0,'max':100})
  v=self.run_guard(r);self.assertTrue(v['passed']);self.assertEqual(v['initial_dead'],['Tank'])
 def test_native_fade_and_health_recovery_can_settle(self):
  r=FakeRaid()
  def changes(rows):
   if r.clock<1:rows['Tank'].update(auras=[{'spell':29204}],health={'current':40,'max':100})
  r.mutate=changes;v=self.run_guard(r);self.assertTrue(v['passed']);self.assertGreaterEqual(v['endpoint']['Tank']['now_ms'],2000)
 def test_new_death_stays_failure_while_other_survivor_settles(self):
  r=FakeRaid()
  def changes(rows):
   if r.clock<.5:rows['Tank'].update(auras=[{'spell':29204}])
   else:rows['Tank'].update(alive=False)
  r.mutate=changes;v=self.run_guard(r);self.assertTrue(v['settled']);self.assertFalse(v['passed']);self.assertEqual(v['new_deaths'],['Tank'])
 def test_unknown_aura_does_not_pass(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Tank'].pop('auras');self.assertFalse(self.run_guard(r)['passed'])
 def test_missing_recovery_worker_fails(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Healer']['tasks'].clear();self.assertIn('worker ended',self.run_guard(r)['error'])
 def test_observation_error_does_not_replace_combat_error(self):
  r=FakeRaid();r.each=lambda f:(_ for _ in ()).throw(RuntimeError('owner changed'));self.assertIn('owner changed',self.run_guard(r)['error'])
 def test_all_dead_is_never_safe_survivor_success(self):
  r=FakeRaid();r.mutate=lambda rows:[v.update(alive=False) for v in rows.values()];v=self.run_guard(r);self.assertTrue(v['all_dead']);self.assertFalse(v['passed'])
 def test_slow_game_window_is_not_truncated_at_sixty_wall_seconds(self):
  r=FakeRaid();r.speed=.1
  def changes(rows):
   if r.clock<65:rows['Tank']['auras']=[{'spell':29204}]
  r.mutate=changes
  with patch('raid_postkill.time.monotonic',side_effect=lambda:r.clock),patch('raid_postkill.time.sleep',side_effect=lambda v:setattr(r,'clock',r.clock+v)):
   result=settle_extracted_survivors(r,['Tank','Healer'],'owner',hazard_spells=(29204,),game_seconds=20)
  self.assertTrue(result['passed']);self.assertGreater(r.clock,75)
if __name__=='__main__':unittest.main()

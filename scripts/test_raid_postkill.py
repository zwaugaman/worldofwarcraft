import unittest
from unittest.mock import patch
from raid_postkill import guarded_loot,LOOT_LUA,closing_issues
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime

class FakeRaid:
 def __init__(self):self.actors=[{'Char':n} for n in ('Garwin','Healer')];self.mutate=lambda rows:None
 def lua(self,name,code):return {'id':3}
 def each(self,fn):
  rows={a['Char']:{'alive':True,'combat':False,'now_ms':10000,'loot':{'opened_ms':5000,'loot':{'ok':True},'scanned_ms':9000,'pending':0,'rolls':[]},'tasks':[{'id':i,'state':'running'} for i in (1,2,3)],'owned_ids':[1,2,3],'loot_id':3} for a in self.actors}
  self.mutate(rows);return rows

class PostkillTests(unittest.TestCase):
 def run_guard(self,raid,seconds=8,**kwargs):
  clock=[0.0]
  def sleep(value):clock[0]+=value
  with patch('raid_postkill.time.monotonic',side_effect=lambda:clock[0]),patch('raid_postkill.time.sleep',side_effect=sleep):
   return guarded_loot(raid,['Garwin','Healer'],'owner','boss','7',wall_seconds=seconds,**kwargs)
 def test_guarded_native_loot_requires_settled_rolls(self):
  report=self.run_guard(FakeRaid());self.assertTrue(report['passed']);self.assertEqual(set(report['starts']),{'Garwin','Healer'})
 def test_dead_actor_fails(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Healer'].update(alive=False)
  with self.assertRaisesRegex(RuntimeError,'death'):self.run_guard(r)
 def test_missing_guard_fails(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Healer']['tasks'].pop(0)
  with self.assertRaisesRegex(RuntimeError,'worker ended'):self.run_guard(r)
 def test_ended_defensive_worker_fails(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Garwin']['tasks'][0].update(state='done')
  with self.assertRaisesRegex(RuntimeError,'worker ended'):self.run_guard(r)
 def test_failed_loot_worker_fails(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Garwin']['tasks'][2].update(state='failed')
  with self.assertRaisesRegex(RuntimeError,'worker ended'):self.run_guard(r)
 def test_native_refusal_never_becomes_success(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Garwin']['loot']['loot'].update(ok=False)
  with self.assertRaises(TimeoutError) as caught:self.run_guard(r,1)
  self.assertFalse(caught.exception.loot_evidence['passed']);self.assertFalse(caught.exception.loot_evidence['states']['Garwin']['loot']['loot']['ok'])
 def test_pending_rolls_do_not_pass(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Healer']['loot'].update(pending=1)
  with self.assertRaises(TimeoutError):self.run_guard(r,1)
 def test_failed_roll_remains_failure(self):
  r=FakeRaid();r.mutate=lambda rows:rows['Healer']['loot'].update(rolls=[{'result':{'ok':False}}])
  with self.assertRaises(TimeoutError):self.run_guard(r,1)
 def test_lost_start_reply_retains_exact_remote_id(self):
  vm=LuaRuntime();vm.execute("raid_prepare_claim={owner='owner',task_ids={11,12}};calls=0;task={spawn=function() calls=calls+1;return 17 end}")
  source=LOOT_LUA.replace('OWNER',"'owner'").replace('BOSS',"'boss'").replace('LEADER',"'7'")
  first=vm.execute(source);second=vm.execute(source)
  self.assertEqual(first['id'],17);self.assertTrue(second['reused']);self.assertEqual(vm.eval('calls'),1);self.assertEqual(vm.eval('raid_prepare_claim.task_ids[3]'),17)
 def test_wrong_owner_cannot_add_task(self):
  vm=LuaRuntime();vm.execute("raid_prepare_claim={owner='new',task_ids={11,12}};task={spawn=function() error('must not spawn') end}")
  source=LOOT_LUA.replace('OWNER',"'old'").replace('BOSS',"'boss'").replace('LEADER',"'7'")
  with self.assertRaisesRegex(Exception,'owner mismatch'):vm.execute(source)
  self.assertEqual(vm.eval('#raid_prepare_claim.task_ids'),2)
 def test_visible_dead_boss_and_empty_combat_do_not_clear_player_hazard(self):
  rows={'Priest':{'alive':True,'combat':False,'health':{'current':100,'max':100},'auras':[{'spell':28622}]}}
  self.assertEqual(closing_issues(rows,hazard_spells=(28622,))[0]['reason'],'remaining_encounter_aura')
  rows['Priest']['auras']=[];self.assertEqual(closing_issues(rows,hazard_spells=(28622,),minimum_health_fraction=.95),[])
 def test_unknown_auras_or_health_fail_an_enabled_gate(self):
  rows={'Priest':{'alive':True,'combat':False}}
  self.assertEqual({r['reason'] for r in closing_issues(rows,hazard_spells=(28622,),minimum_health_fraction=.95)},{'auras_unknown','health_not_ready'})
 def test_empty_lua_aura_table_is_known_empty(self):
  self.assertEqual(closing_issues({'Priest':{'alive':True,'combat':False,'auras':{}}},hazard_spells=(28622,)),[])
 def test_unsettled_health_blocks_closing(self):
  for hp in ({'current':94,'max':100},{'current':101,'max':100},{'current':100,'max':0}):
   self.assertTrue(closing_issues({'Tank':{'alive':True,'combat':False,'health':hp}},minimum_health_fraction=.95))
 def test_residual_hazard_blocks_before_any_loot_task(self):
  r=FakeRaid();r.mutate=lambda rows:[v.update(auras=[{'spell':28622}]) for v in rows.values()]
  with self.assertRaisesRegex(RuntimeError,'before loot') as caught:self.run_guard(r,hazard_spells=(28622,))
  self.assertEqual(caught.exception.loot_evidence['starts'],{})
 def test_late_hazard_during_loot_remains_failure(self):
  r=FakeRaid();calls=[0]
  def mutate(rows):
   calls[0]+=1
   for v in rows.values():v['auras']=[] if calls[0]==1 else [{'spell':28622}]
  r.mutate=mutate
  with self.assertRaisesRegex(RuntimeError,'during guarded loot'):self.run_guard(r,hazard_spells=(28622,))
 def test_native_health_and_aura_proof_can_pass(self):
  r=FakeRaid();r.mutate=lambda rows:[v.update(auras=[],health={'current':100,'max':100}) for v in rows.values()]
  self.assertTrue(self.run_guard(r,hazard_spells=(28622,),minimum_health_fraction=.95)['passed'])
if __name__=='__main__':unittest.main()

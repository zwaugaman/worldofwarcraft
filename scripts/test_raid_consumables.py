from pathlib import Path
import sys,unittest
from types import SimpleNamespace
from unittest.mock import patch
import raid_tactics
from raid_consumables import normal_level80_plan,prepare_consumables
import raid_consumables
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime
SOURCE=(Path(__file__).parent/'raid_consumables.lua').read_text()
BASE='''local clock=0;local use_count=0;local count=1;local ready_at=nil;local aura_id=99;local caster="self";local result_ok=true;local error_code="no_item";local existing=false;local combat=false
raid_prepare_config={items={{entry=1,aura_id=99,observe_seconds=20,minimum_seconds=900}}}
function now() return clock end
function wait(seconds) clock=clock+seconds*1000 end
function await() return {ok=result_ok,error=not result_ok and {code=error_code} or nil} end
me={guid=function() return "self" end,alive=function() return true end,in_combat=function() return combat end,auras=function()
 if existing or ready_at and clock>=ready_at then return {{spell=aura_id,harmful=false,seconds_left=3599,caster={guid=caster}}} end;return {} end}
items={list=function() return {{entry=1,count=count}} end,use=function() use_count=use_count+1;ready_at=clock+2000;return {id=31} end}
task={spawn=function(_,fn) fn() end}
'''
class ConsumableTests(unittest.TestCase):
 def case(self,setup,check):LuaRuntime().execute(BASE+setup+'\n'+SOURCE+'\n'+check)
 def test_native_aura_required_after_ack(self):self.case('', 'assert(raid_prepare_state.done and not raid_prepare_state.error and raid_prepare_state.results[1].after.spell==99 and use_count==1)')
 def test_missing_item_is_explicit(self):self.case('count=0','assert(raid_prepare_state.error=="required_raid_consumable_missing" and use_count==0)')
 def test_native_refusal_remains_failure(self):self.case('result_ok=false','assert(raid_prepare_state.error=="raid_consumable_refused" and not raid_prepare_state.results[1].result.ok)')
 def test_timeout_then_fresh_aura_is_not_request_ack(self):self.case('result_ok=false;error_code="timeout"','assert(not raid_prepare_state.error and raid_prepare_state.actions==0 and not raid_prepare_state.results[1].original_request_acknowledged)')
 def test_wrong_aura_is_not_accepted(self):self.case('aura_id=100','assert(raid_prepare_state.error=="raid_consumable_aura_not_observed")')
 def test_foreign_caster_is_not_accepted(self):self.case('caster="other"','assert(raid_prepare_state.error=="raid_consumable_aura_not_observed")')
 def test_existing_matching_aura_skips_consumption(self):self.case('existing=true;count=0','assert(not raid_prepare_state.error and use_count==0 and raid_prepare_state.results[1].skipped_existing_aura)')
 def test_food_waits_for_ten_second_effect(self):self.case('items.use=function() use_count=use_count+1;ready_at=clock+10000;return {id=31} end','assert(not raid_prepare_state.error and clock>=10000 and use_count==1)')
 def test_combat_refuses_before_action(self):self.case('combat=true','assert(raid_prepare_state.error=="consumables_require_idle_actor" and use_count==0)')
 def test_class_role_profiles(self):
  roles={'Tank':'Tank','Healer':'Healer','Rogue':'DPS','Mage':'DPS'}
  raid=SimpleNamespace(actors=[{'Char':n} for n in roles],roles=roles)
  roster={n:{'level':80,'class':c} for n,c in [('Tank','warrior'),('Healer','priest'),('Rogue','rogue'),('Mage','mage')]}
  plan=normal_level80_plan(raid,roster)
  self.assertEqual({n:v['items'][0]['entry'] for n,v in plan.items()},{'Tank':46379,'Healer':46378,'Rogue':46377,'Mage':46376})
  self.assertEqual(plan['Rogue']['items'][1]['entry'],42999);self.assertEqual(plan['Mage']['items'][1]['entry'],34767)
 def test_code_owned_consumable_driver_reaches_source_loader(self):
  with patch.object(raid_tactics,'source_text',side_effect=RuntimeError('source loader reached')) as source:
   with self.assertRaisesRegex(RuntimeError,'source loader reached'):raid_tactics.prepare_phase(object(),{},Path('unused'),'consumables',driver='raid_consumables.lua')
   self.assertEqual(source.call_args.args[1],'raid_consumables.lua')
 def test_wrong_level_profile_refused(self):
  raid=SimpleNamespace(actors=[{'Char':'Low'}],roles={'Low':'DPS'})
  with self.assertRaises(ValueError):normal_level80_plan(raid,{'Low':{'level':20,'class':'mage'}})
 def test_food_changed_pet_health_is_repaired_before_player_mana_rest(self):
  raid=SimpleNamespace(actors=[{'Char':'Hunter'}],roles={'Hunter':'DPS'})
  player={'level':80,'class':'hunter','alive':True,'combat':False,'health':{'current':100,'max':100},'power':{'type':'mana','current':100,'max':100},'items':[]}
  state={'pet':100,'pet_max':100};order=[]
  def phase(_,configs,directory,label,**kw):
   order.append(label)
   if label=='consumable-actions':state['pet_max']=120
   else:
    self.assertEqual(state['pet'],state['pet_max']);player['power']['current']=100
  def pets(*args,**kw):
   self.assertLess(state['pet'],state['pet_max']);state['pet']=state['pet_max'];player['power']['current']=80;order.append(kw['label'])
  with patch.object(raid_consumables,'prepare_phase',side_effect=phase),patch.object(raid_consumables,'prepare_pets',side_effect=pets),patch.object(raid_consumables,'build_preflight',return_value={'Hunter':player}),patch.object(raid_consumables.lab,'write_json'):
   result=prepare_consumables(raid,Path('unused'),{'Hunter':player})
  self.assertEqual(order,['consumable-actions','post-consumable-pet-actions','post-consumable-rest']);self.assertEqual(result['Hunter']['power']['current'],100)
if __name__=='__main__':unittest.main()

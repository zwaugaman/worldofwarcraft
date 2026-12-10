"""Rest must observe settled resources, including late maximum-health updates."""
from pathlib import Path
import sys,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime
SOURCE=(ROOT/'scripts/raid_prepare.lua').read_text()
BASE='''
clock=0;uses=0;stands=0;heal_at=nil;growth_at=500;never_heal=false;unknown=false
raid_prepare_config={phase="rest"};raid_prepare_claim={owner="owned"}
function now()return clock end
function wait(s)clock=clock+s*1000 end
function await(r)return{ok=true,id=r.id}end
local function hp()
 if unknown then return{}end
 local maximum=clock>=growth_at and 120 or 100
 return{current=heal_at and clock>=heal_at and not never_heal and maximum or 100,max=maximum}
end
me={guid=function()return"5"end,alive=function()return true end,in_combat=function()return false end,
 health=hp,power=function()return{type="mana",current=100,max=100}end}
items={use=function(id)assert(id==33454);uses=uses+1;heal_at=clock+1000;return{id=uses}end}
client={send=function()stands=stands+1 end}
task={spawn=function(_,fn)fn()end}
'''
class RestResources(unittest.TestCase):
 def run_phase(self,setup=""):
  vm=LuaRuntime();vm.execute(BASE+setup+SOURCE);return vm,vm.globals().raid_prepare_state
 def test_initially_full_then_late_maximum_growth_triggers_one_normal_food(self):
  vm,s=self.run_phase();self.assertIsNone(s['error']);self.assertTrue(s['rest_readiness']['ready'])
  self.assertEqual(vm.globals().uses,1);self.assertEqual(s['rest_readiness']['health']['max'],120)
  self.assertGreaterEqual(vm.globals().clock,2500)
 def test_already_full_still_requires_one_second_stable_observation(self):
  vm,s=self.run_phase('growth_at=999999;');self.assertEqual(vm.globals().uses,0)
  self.assertGreaterEqual(vm.globals().clock,1000);self.assertTrue(s['rest_readiness']['ready'])
 def test_acknowledged_food_without_full_health_is_explicit_failure(self):
  vm,s=self.run_phase('never_heal=true;');self.assertEqual(s['error'],'rest_readiness_not_observed')
  self.assertEqual(vm.globals().uses,1);self.assertEqual(vm.globals().stands,0)
  self.assertLessEqual(vm.globals().clock,45000)
 def test_unknown_resources_cannot_pass_or_consume(self):
  vm,s=self.run_phase('unknown=true;');self.assertEqual(s['error'],'rest_readiness_not_observed')
  self.assertEqual(vm.globals().uses,0);self.assertEqual(vm.globals().stands,0)
if __name__=='__main__':unittest.main()

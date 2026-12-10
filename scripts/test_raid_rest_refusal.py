"""Rest refusals must remain explicit and must not spend the healthy wait budget."""
from pathlib import Path
import sys,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime
SOURCE=(ROOT/'scripts/raid_prepare.lua').read_text()
def rest_cases():
 base='''raid_prepare_config={phase="rest"};local clock=0;local used={};local waits=0
function now() return clock end
function wait(s) clock=clock+s*1000;waits=waits+1 end
function await(r) return r end
task={spawn=function(_,fn) fn() end}
local health,power=100,100
me={guid=function() return "self" end,alive=function() return true end,health=function() return {current=health,max=100} end,power=function() return {type="mana",current=power,max=100} end,in_combat=function() return false end}
client={send=function() end}
local fail
items={use=function(id) used[#used+1]=id;if id==fail then return {ok=false,error={code="item_not_found"}} end;health,power=100,100;return {ok=true} end}
'''
 cases=[('missing_water','power=40;fail=33445','assert(s.error=="required_drink_refused" and waits==0 and s.results[1].result.error.code=="item_not_found")'),
 ('missing_food','health=40;fail=33454','assert(s.error=="required_food_refused" and waits==0 and #used==1)'),
 ('successful_drink','power=40','assert(not s.error and s.actions==1 and used[1]==33445)'),
 ('already_ready','', 'assert(not s.error and s.actions==0 and #used==0)')]
 return [{'name':name,'source':base+setup+'\n'+SOURCE,'check':'local s=raid_prepare_state;assert(s.done);'+check} for name,setup,check in cases]
class RestRefusalTests(unittest.TestCase):
 def test_rest_contract(self):
  for row in rest_cases():
   with self.subTest(row['name']):LuaRuntime().execute(row['source']+'\n'+row['check'])
if __name__=='__main__':unittest.main()

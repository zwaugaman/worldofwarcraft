"""A native room engagement must terminate ordinary preparation promptly."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime

def idle_cases():
 source=(Path(__file__).parent/'raid_prepare.lua').read_text()
 base='''local clock=0;local alive=true;local combat=false;local calls=0;local uses=0;local combat_at;local die_at;local no_power=false;local power=100
function now() return clock end
function wait(s) clock=clock+s*1000;if combat_at and clock>=combat_at then combat=true end;if die_at and clock>=die_at then alive=false end end
local task={spawn=function(_,fn) fn() end}
local me={alive=function() return alive end,in_combat=function() return combat end,guid=function() return "self" end,auras=function() return {} end,
 health=function() return {current=100,max=100} end,power=function() return {type="mana",current=power,max=100} end}
local units={auras=function() return {} end};local spells={find=function() return {id=123} end};local talents={points=function() return 0 end,learn=function() calls=calls+1;return {ok=true} end}
local client={send=function() end};local items={use=function() uses=uses+1;return {ok=true} end}
function await(r) return r end
local act={cast=function() calls=calls+1;if no_power then return {ok=false,error={code="no_power"}} end;return {ok=true} end}
local raid_prepare_config={phase="buffs",buffs={{name="Buff",target="self"},{name="Other",target="other"}}}
'''
 out=[]
 for name,setup,check in [
  ('already_combat_no_buff','combat=true','assert(calls==0 and raid_prepare_state.error=="preparation_not_quiet_or_unknown")'),
  ('already_dead_no_buff','alive=false','assert(calls==0 and raid_prepare_state.error=="preparation_not_alive")'),
  ('unknown_life_no_buff','alive=nil','assert(calls==0 and raid_prepare_state.error)'),
  ('unknown_combat_no_buff','combat=nil','assert(calls==0 and raid_prepare_state.error)'),
  ('combat_between_distinct_buffs','combat_at=1000','assert(calls==1 and clock==1600 and raid_prepare_state.error=="preparation_not_quiet_or_unknown")'),
  ('death_between_buffs','die_at=1000','assert(calls==1 and raid_prepare_state.error=="preparation_not_alive")'),
  ('combat_during_mana_recovery','combat_at=1000;no_power=true;power=0','assert(calls==1 and uses==1 and clock==1000 and raid_prepare_state.error)'),
  ('rest_refuses_combat','combat=true;power=0;raid_prepare_config.phase="rest"','assert(uses==0 and raid_prepare_state.error)'),
  ('talents_refuse_combat','combat=true;raid_prepare_config={phase="talents",talents={1}}','assert(calls==0 and raid_prepare_state.error)'),
  ('ordinary_quiet_buffing_unchanged','','assert(calls==2 and not raid_prepare_state.error and raid_prepare_state.done)'),
 ]:out.append({'name':name,'source':base+setup+'\n'+source+'\n'+check+';assert(raid_prepare_state.safety and raid_prepare_state.done)'})
 return out

class IdlePreparationTests(unittest.TestCase):
 def test_actual_driver_refuses_lost_idle_state(self):
  for row in idle_cases():
   with self.subTest(row['name']):LuaRuntime().execute(row['source'])
if __name__=='__main__':unittest.main()

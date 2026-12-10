"""Recipient coverage remains required without forced duplicate raid casts."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime
SOURCE=(Path(__file__).parent/'raid_prepare.lua').read_text()
BASE='''local clock=0;local casts=0;local applied={};local spread=true
raid_prepare_config={phase='buffs',buffs={}}
for _,g in ipairs({'self','other','third'}) do table.insert(raid_prepare_config.buffs,
 {name='Gift of the Wild',spell=1,caster='self',target=g,minimum_remaining_seconds=1200,force_refresh=true}) end
function now() return clock end
function wait(s) clock=clock+s*1000 end
local function aura(g) if applied[g] then return {{spell=1,harmful=false,seconds_left=3599,caster={guid='self'}}} end return {} end
me={guid=function() return 'self' end,auras=function() return aura('self') end,alive=function() return true end,in_combat=function() return false end}
units={auras=aura};spells={find=function() return {id=1} end}
act={cast=function(_,g) casts=casts+1;if spread then applied.self=true;applied.other=true;applied.third=true else applied[g]=true end;return {ok=true} end}
task={spawn=function(_,fn) fn() end}
'''
class GroupRefreshTests(unittest.TestCase):
 def case(self,setup,assertions):LuaRuntime().execute(BASE+setup+'\n'+SOURCE+'\n'+assertions)
 def test_one_native_cast_with_observed_group_coverage(self):self.case('',"assert(casts==1 and raid_prepare_state.done and not raid_prepare_state.error)")
 def test_uncovered_recipients_still_receive_casts(self):self.case('spread=false',"assert(casts==3 and not raid_prepare_state.error)")
 def test_initial_cached_presence_cannot_cancel_forced_refresh(self):self.case('applied.self=true;applied.other=true;applied.third=true',"assert(casts==1)")
 def test_non_group_force_restore_is_preserved(self):self.case("for _,b in ipairs(raid_prepare_config.buffs) do b.name='Blessing of Sanctuary' end",'assert(casts==3)')
 def test_shadow_protection_is_one_raid_cast_with_recipient_proof(self):self.case("for _,b in ipairs(raid_prepare_config.buffs) do b.name='Prayer of Shadow Protection' end",'assert(casts==1 and not raid_prepare_state.error)')
if __name__=='__main__':unittest.main()

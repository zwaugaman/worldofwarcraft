"""Current stationary-heal source against native-readiness/floor policy fixtures."""
from pathlib import Path
import json,re,sys,unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime,LuaError

def stationary_heal_cases(drop_no_approach=False):
    source=(ROOT/'scripts/anubrekhan_tactics.lua').read_text()
    body=source.split('-- BEGIN owned healer support',1)[1].split('-- END owned healer support',1)[0]
    outer='local cast_metadata,cast_cooldowns={},{}\nfunction cast('+source.split('    local function cast(',1)[1].split('    local function refresh(',1)[0]
    if drop_no_approach:
        assert 'not no_approach and ' in outer
        outer=outer.replace('not no_approach and ','',1)
    fixture=re.search(r'const healerFixture = `([\s\S]*?)`',(ROOT/'azsdk/script/raid_healer_policy_test.go').read_text()).group(1)
    base=(ROOT/'scripts/raidpolicy/fixtures/post_swarm_cast_base.lua').read_text()
    wrapper='''
local frozen_outer_cast=cast
cast=function(...)
 in_base=true;local value=frozen_outer_cast(...);in_base=false;return value
end
'''
    prelude=fixture+'\n'+base+'\n'+outer+wrapper+'\nfunction healer_tick()\n'+body+'\nend\n'
    return [{**row,'source':prelude+row['fixture']} for row in
        json.loads((ROOT/'scripts/raidpolicy/fixtures/post_swarm_cast.json').read_text())]

class PostSwarmCastTests(unittest.TestCase):
    def test_current_stationary_heal_policy(self):
        for row in stationary_heal_cases():
            with self.subTest(case=row['name']):
                vm=LuaRuntime();vm.execute(row['source']);vm.execute(row['check'])

    def test_readiness_flip_control_requires_the_outer_no_approach_option(self):
        row=next(row for row in stationary_heal_cases(True)
            if row['name']=='ReadinessFlipInsideActualOuterHelperCannotEnableMovement')
        vm=LuaRuntime();vm.execute(row['source'])
        with self.assertRaisesRegex(LuaError,'assertion failed'):
            vm.execute(row['check'])

if __name__=='__main__':unittest.main()

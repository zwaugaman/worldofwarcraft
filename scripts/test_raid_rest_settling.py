"""A terminal item timeout is distinct from later typed rest readiness."""
from pathlib import Path
import sys,unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
try:
    from lupa.lua51 import LuaRuntime
except ImportError:
    LuaRuntime=None
SOURCE=(ROOT/'scripts/raid_prepare.lua').read_text()


@unittest.skipIf(LuaRuntime is None,'optional Lua5.1 test runtime unavailable')
class RestSettling(unittest.TestCase):
    def run_phase(self,*,kind='food',code='timeout',ready_at=6000,owner_change=999999,
                  combat_at=999999,death_at=999999,unknown=False,ack=False,old=False,speed=1):
        vm=LuaRuntime()
        setup='''
clock=0;wall=0;uses=0;stands=0;speed=SPEED
raid_prepare_config={phase="rest"};raid_prepare_claim={owner="owned"}
function now()return clock end
function wait(s)
 clock=clock+s*1000;wall=wall+s/speed
 if clock>=OWNER_CHANGE then raid_prepare_claim.owner="other"end
end
task={spawn=function(name,fn)fn();return 1 end}
me={guid=function()return"5"end,alive=function()return clock<DEATH_AT end,in_combat=function()return clock>=COMBAT_AT end,
 health=function()
  if UNKNOWN and clock>=5000 and KIND=="food"then return{}end
  return{current=KIND~="food"and 100 or clock>=READY_AT and 100 or 50,max=100}
 end,
 power=function()
  if UNKNOWN and clock>=5000 and KIND=="drink"then return{type="unknown"}end
  return{type="mana",current=KIND~="drink"and 100 or clock>=READY_AT and 100 or 20,max=100}
 end}
items={use=function(id)uses=uses+1;assert(id==(KIND=="food"and 33454 or 33445));return{id=uses}end}
function await(r)
 clock=clock+5000;wall=wall+5/speed
 if clock>=OWNER_CHANGE then raid_prepare_claim.owner="other"end
 return{ok=ACK,id=r.id,error=not ACK and{code=CODE}or nil}
end
client={send=function(op,hex)assert(op==0x101 and hex=="00000000");stands=stands+1 end}
'''
        replacements={'SPEED':speed,'OWNER_CHANGE':owner_change,'DEATH_AT':death_at,'COMBAT_AT':combat_at,
                      'READY_AT':ready_at,'UNKNOWN':str(unknown).lower(),'KIND':'"'+kind+'"',
                      'ACK':str(ack).lower(),'CODE':'"'+code+'"'}
        for k,v in replacements.items():setup=setup.replace(k,str(v))
        source=SOURCE
        if old:
            source=source.replace(' and not settle_rest("food",state.results[#state.results])','').replace(' and not settle_rest("drink",state.results[#state.results])','')
        vm.execute(setup+source)
        return vm,vm.globals().raid_prepare_state

    def test_later_full_health_is_readiness_without_acknowledging_failed_food(self):
        vm,s=self.run_phase();self.assertTrue(s['done']);self.assertIsNone(s['error']);self.assertEqual(s['actions'],0)
        self.assertFalse(s['results'][1]['result']['ok']);self.assertTrue(s['results'][1]['independent_readiness']['ready'])
        self.assertEqual(vm.globals().uses,1);self.assertEqual(vm.globals().stands,1)
    def test_later_mana_readiness_preserves_failed_drink(self):
        vm,s=self.run_phase(kind='drink');self.assertIsNone(s['error']);self.assertEqual(s['actions'],0)
        self.assertFalse(s['results'][1]['result']['ok']);self.assertEqual(vm.globals().uses,1)
    def test_immediate_refusal_control_reproduces_the_saved_failure(self):
        _,s=self.run_phase(old=True);self.assertEqual(s['error'],'required_food_refused')
    def test_all_timeout_variants_use_the_same_bounded_observation(self):
        for code in('timeout','wait_timeout','cast_timeout'):
            with self.subTest(code=code):
                vm,s=self.run_phase(code=code);self.assertIsNone(s['error']);self.assertEqual(vm.globals().uses,1)
    def test_non_timeout_errors_keep_failure_behavior(self):
        for code in('not_loaded','not_ready','item_not_found'):
            vm,s=self.run_phase(code=code);self.assertEqual(s['error'],'required_food_refused');self.assertEqual(vm.globals().uses,1)
    def test_unresolved_health_or_mana_never_recasts_or_claims_readiness(self):
        for kind in('food','drink'):
            vm,s=self.run_phase(kind=kind,ready_at=999999);self.assertEqual(s['error'],'required_'+kind+'_refused')
            self.assertEqual(vm.globals().uses,1);self.assertEqual(vm.globals().clock,20000)
    def test_unknown_observation_does_not_become_full_resource(self):
        for kind in('food','drink'):
            vm,s=self.run_phase(kind=kind,unknown=True);self.assertEqual(s['error'],'required_'+kind+'_refused');self.assertEqual(vm.globals().uses,1)
    def test_owner_change_combat_and_death_remain_terminal(self):
        for kw,error in[({'owner_change':5500},'rest_settle_owner_changed'),({'combat_at':5500},'preparation_not_quiet_or_unknown'),({'death_at':5500},'preparation_not_alive')]:
            vm,s=self.run_phase(ready_at=7000,**kw);self.assertEqual(s['error'],error);self.assertEqual(vm.globals().uses,1);self.assertEqual(vm.globals().stands,0)
    def test_game_clock_budget_is_unchanged_at_slow_and_fast_speeds(self):
        for speed in(.1,1,10):
            vm,s=self.run_phase(ready_at=999999,speed=speed);self.assertEqual(vm.globals().clock,20000)
            self.assertAlmostEqual(vm.globals().wall,20/speed);self.assertEqual(s['error'],'required_food_refused')
    def test_acknowledged_item_keeps_existing_action_count(self):
        vm,s=self.run_phase(ack=True);self.assertIsNone(s['error']);self.assertEqual(s['actions'],1);self.assertEqual(vm.globals().uses,1)


if __name__=='__main__':unittest.main()

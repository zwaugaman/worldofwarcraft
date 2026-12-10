"""Pre-pull casts are bounded; only the tank's own aura view releases GO."""
from pathlib import Path
from types import SimpleNamespace
import copy,sys,unittest
from raid_tactics import TacticalRaid,opening_protection_check

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime

DESIRED={'Priest':{'caster':'12','spells':[(48066,1),(48068,1)]},
 'Paladin':{'caster':'9','spells':[(53563,1)]},
 'Druid':{'caster':'8','spells':[(48443,1),(48441,1),(48451,3)]}}

def auras():
    return [{'spell':spell,'caster':{'guid':p['caster']},'stacks':stacks,'seconds_left':8,'harmful':False}
            for p in DESIRED.values() for spell,stacks in p['spells']]


def protection_cases(source_path=None):
    source=Path(source_path or ROOT/'scripts/anubrekhan_tactics.lua').read_text()
    body=source.split('-- BEGIN native pre-pull protection',1)[1].split('-- END native pre-pull protection',1)[0]
    fixture='''
local c={role="Healer",prepull_protection=true,main_guid="7",go=false};local s={};local deadline
clock=0;calls={};reads=0
function now() return clock end
function wait(seconds) clock=clock+(seconds==0 and 200 or seconds*1000) end
spells={find=function(name) return {id=name} end,check=function() reads=reads+1;return {usable=true} end}
function cast(name,target,_,_,no_approach) assert(target=="7" and no_approach==true);calls[#calls+1]=name;clock=clock+1500;return true end
'''
    rows=[]
    for name,kind,count in [('PriestShieldAndRenew','priest',2),('PaladinBeacon','paladin',1),('DruidHoTsAndThreeLifeblooms','druid',5)]:
        rows.append({'name':name,'source':fixture+'local class="'+kind+'"\n'+body+'\nassert(s.prepull_protection.done and not s.prepull_protection.error and #calls=='+str(count)+' and deadline==nil)','check':''})
    for name,overlay,check in [
        ('ShortGlobalCooldownWaitsBeforeSingleSubmission','spells.check=function() reads=reads+1;return {usable=clock>=2000,reason="cooldown"} end', '#calls==1 and reads>1 and not s.prepull_protection.error'),
        ('TimeoutOutcomeIsRetainedWithoutRecast','cast=function(name) calls[#calls+1]=name;return false end','#calls==1 and s.prepull_protection.casts[1].acknowledged==false'),
        ('UnknownSpellStopsWithoutMutation','spells.find=function() return nil end','#calls==0 and s.prepull_protection.error.reason=="prepull_spell_not_ready"'),
        ('UnendingCooldownHasGameDeadline','spells.check=function() return {usable=false,reason="cooldown"} end','#calls==0 and s.prepull_protection.error and clock>=20000 and clock<20500'),
        ('EarlyGoCannotCastProtectiveBuffs','c.go=true','#calls==0 and s.prepull_protection.error')]:
        rows.append({'name':name,'source':fixture+'local class="paladin";'+overlay+'\n'+body+'\nassert('+check+')','check':''})
    return rows


class OpeningProtectionTests(unittest.TestCase):
    def test_exact_caster_stack_and_finite_remaining_time(self):
        self.assertTrue(opening_protection_check(auras(),DESIRED)['passed'])
        for field,value in [('caster',{'guid':'other'}),('stacks',2),('seconds_left',4.9),('seconds_left',float('nan')),('seconds_left',True)]:
            with self.subTest(field=field,value=value):
                rows=auras();rows[-1][field]=value
                self.assertFalse(opening_protection_check(rows,DESIRED)['passed'])
        self.assertFalse(opening_protection_check(None,DESIRED)['passed'])

    def test_actual_lua_opening_driver(self):
        for case in protection_cases():
            with self.subTest(case=case['name']):LuaRuntime().execute(case['source'])

    def fixture(self,missing=False,errors=False):
        actors=[{'Char':'MT','Class':'warrior'}]+[{'Char':n,'Class':cl} for n,cl in [('Priest','priest'),('Paladin','paladin'),('Druid','druid')]]
        raid=SimpleNamespace(actors=actors,roles={'MT':'Tank',**{n:'Healer' for n in DESIRED}},owner='owner',io_deadline=123,speed=1)
        raid.collect=lambda fn,stage:({n:{'done':True,'casts':[{'acknowledged':False}]} for n in DESIRED},['failed read'] if errors else [])
        ticks=iter([1000,27000]);raid.lua=lambda name,code:{'now_ms':next(ticks),'alive':True,'combat':False,'auras':[] if missing else auras()}
        raid.pause=lambda:None
        baseline={'actors':{n:{'guid':p['caster']} for n,p in DESIRED.items()}}
        return raid,baseline

    def test_target_self_postcondition_can_prove_buff_after_false_request(self):
        raid,base=self.fixture();TacticalRaid.wait_opening_protection(raid,base)
        self.assertTrue(raid.opening_protection['passed']);self.assertEqual(raid.io_deadline,123)
        self.assertFalse(raid.opening_protection['states']['Paladin']['casts'][0]['acknowledged'])

    def test_missing_aura_rejects_go_and_keeps_evidence_and_deadline(self):
        raid,base=self.fixture(missing=True)
        with self.assertRaises(TimeoutError):TacticalRaid.wait_opening_protection(raid,base)
        self.assertFalse(raid.opening_protection['check']['passed']);self.assertEqual(raid.io_deadline,123)

    def test_failed_observation_does_not_release_go(self):
        raid,base=self.fixture(errors=True)
        with self.assertRaisesRegex(RuntimeError,'observation'):TacticalRaid.wait_opening_protection(raid,base)
        self.assertEqual(raid.io_deadline,123)


if __name__=='__main__':unittest.main()

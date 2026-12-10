"""Long raid blessings keep class overrides and finite duration explicit."""
from pathlib import Path
from types import SimpleNamespace
import copy,json,sys,unittest
from raid_tactics import buff_configs,_buff_present,_missing_buffs

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime

SPELLS={'Righteous Fury':25780,'Devotion Aura':48942,'Seal of Vengeance':31801,
 'Blessing of Sanctuary':20911,'Greater Blessing of Sanctuary':25899,
 'Greater Blessing of Wisdom':48938,'Greater Blessing of Might':48934,
 'Greater Blessing of Kings':25898,'Concentration Aura':19746,'Seal of Wisdom':20166,
 'Defensive Stance':71}

def aura(spell,caster,left=1800):
    return {'spell':spell,'caster':{'guid':caster},'harmful':False,'seconds_left':left,'duration':1800}

def raid_fixture():
    actors=[{'Char':'Main','Spec':'protwarrior','Class':'warrior'},
      {'Char':'Off','Spec':'protpaladin','Class':'paladin'},
      {'Char':'Holy','Spec':'holypaladin','Class':'paladin'},
      {'Char':'Mage','Spec':'target_only','Class':'mage'}]
    roster={a['Char']:{'guid':a['Char'],'class':a['Class'],'auras':[]} for a in actors}
    raid=SimpleNamespace(actors=actors,roles={'Main':'Tank','Off':'Tank','Holy':'Healer','Mage':'DPS'})
    raid.each=lambda fn:copy.deepcopy(roster)
    raid.lua=lambda name,code:{'guid':name,'spells':SPELLS.copy()}
    return raid,roster

def buff_driver_cases():
    source=(ROOT/'scripts/raid_prepare.lua').read_text()
    fixture='''
clock=0;casts={};self_auras={};other_auras={}
task={spawn=function(_,fn) fn() end};wait=function(t) clock=clock+(t or 0)*1000 end;now=function() return clock end
me={guid=function() return "self" end,auras=function() return self_auras end,alive=function() return true end,
 in_combat=function() return false end,power=function() return {type="mana",current=100,max=100} end}
units={auras=function() return other_auras end}
spells={find=function(name) return {id=name=="Blessing of Sanctuary" and 20911 or 48938} end}
act={cast=function(id,target,options)
 assert(options.approach==false);casts[#casts+1]={spell=id,target=target}
 local a={spell=id,harmful=false,caster={guid="self"},seconds_left=1800,duration=1800}
 if target=="self" then self_auras={a} else other_auras={a} end
 return {ok=true}
end}
raid_prepare_config={phase="buffs",buffs={{name="Greater Blessing of Wisdom",spell=48938,caster="self",target="other",minimum_remaining_seconds=900}}}
'''
    rows=[]
    for name,left,expected in [('RefreshShortRemainingBlessing',600,1),('KeepCoveredBlessing',1000,0)]:
        setup='other_auras={{spell=48938,harmful=false,caster={guid="self"},seconds_left='+str(left)+',duration=1800}}'
        rows.append({'name':name,'source':fixture+setup+'\n'+source,'check':'assert(raid_prepare_state.done and not raid_prepare_state.error and #casts=='+str(expected)+')'})
    rows.append({'name':'UnknownDurationCannotProveCoverage','source':fixture+'''
other_auras={{spell=48938,harmful=false,caster={guid="self"},duration=1800}}
'''+source,'check':'assert(#casts==1)'})
    rows.append({'name':'ClassBlessingForcesFinalSelfRestorationDespiteStaleCache','source':fixture+'''
self_auras={{spell=20911,harmful=false,caster={guid="self"},seconds_left=500,duration=600}}
raid_prepare_config.buffs[2]={name="Blessing of Sanctuary",spell=20911,caster="self",target="self",minimum_remaining_seconds=30,force_refresh=true}
'''+source,'check':'assert(#casts==2 and casts[1].spell==48938 and casts[2].spell==20911 and self_auras[1].spell==20911)'})
    return rows

class LongBlessingTests(unittest.TestCase):
    def test_class_wisdom_is_followed_by_single_self_sanctuary(self):
        raid,_=raid_fixture();e={};buff_configs(raid,evidence=e,long_blessings=True)
        off=e['desired']['Off']['buffs']
        self.assertEqual(off[-1]['name'],'Blessing of Sanctuary')
        self.assertEqual(off[-1]['target'],'Off')
        wisdom=[b for b in off if b['name']=='Greater Blessing of Wisdom']
        self.assertEqual({b['target'] for b in wisdom},{'Holy','Mage'})
        self.assertNotIn('Off',{b['target'] for b in wisdom})
        self.assertTrue(all(b['minimum_remaining_seconds']==900 for b in wisdom))
        kings=e['desired']['Holy']['buffs']
        self.assertEqual({b['target'] for b in kings if b['name']=='Greater Blessing of Kings'},set(a['Char'] for a in raid.actors))

    def test_duration_unknown_short_foreign_and_nonfinite_do_not_prove_coverage(self):
        buff={'spell':25898,'caster':'Holy','target':'Main','minimum_remaining_seconds':900}
        for left,expected in [(600,False),(900,True),(1800,True),(None,False),(float('inf'),False),(float('nan'),False)]:
            with self.subTest(left=left):
                self.assertEqual(_buff_present(buff,{'Main':{'guid':'Main','auras':[aura(25898,'Holy',left)]}}),expected)
        self.assertFalse(_buff_present(buff,{'Main':{'guid':'Main','auras':[aura(25898,'foreign')]}}))

    def test_missing_class_buff_replays_dependent_self_restore_last(self):
        raid,roster=raid_fixture();e={};buff_configs(raid,evidence=e,long_blessings=True)
        for config in e['desired'].values():
            for buff in config['buffs']:roster[buff['target']]['auras'].append(aura(buff['spell'],buff['caster']))
        roster['Holy']['auras']=[a for a in roster['Holy']['auras'] if a['spell']!=48938]
        plan=_missing_buffs(e['desired'],roster)['Off']['buffs']
        self.assertEqual([b['name'] for b in plan],['Greater Blessing of Wisdom','Blessing of Sanctuary'])
        self.assertTrue(plan[-1]['force_refresh'])
        self.assertNotIn('force_refresh',e['desired']['Off']['buffs'][-1])

    def test_actual_preparation_driver_preserves_coverage_and_class_order(self):
        for row in buff_driver_cases():
            with self.subTest(case=row['name']):
                vm=LuaRuntime();vm.execute(row['source']);vm.execute(row['check'])

if __name__=='__main__':unittest.main()

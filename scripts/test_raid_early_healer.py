"""Fresh MT seed evidence may release healers while preserving the full barrier."""
import copy
import json
import os
from pathlib import Path
import re
import sys
import unittest

import raid_tactics

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime


def early_healer_cases():
    path=Path(os.environ.get('LEEROY_EARLY_HEALER_TACTICS',ROOT/'scripts/anubrekhan_tactics.lua'))
    source=path.read_text()
    ready=source.split('    local function tank_seed_ready()',1)[1].split('    local function stationary_pull()',1)[0]
    ready='local function tank_seed_ready()'+ready
    capture=source.split('-- BEGIN owned early healer seed capture',1)[1].split('-- END owned early healer seed capture',1)[0]
    first=source.index('        local wait_until=math.min(deadline,s.started_ms+(c.stationary')
    last=source.index('    while now()<deadline do',first)
    startup=source[first:last].rsplit('\n    end',1)[0]
    base=(ROOT/'scripts/raidpolicy/fixtures/early_healer_base.lua').read_text()
    rows=json.loads((ROOT/'scripts/raidpolicy/fixtures/early_healer_seed.json').read_text())
    cases=[]
    for row in rows:
        body=base+'\n'+ready+'\n'+row['setup']+'\n'
        if row['kind']=='capture':body+=capture+'\n'
        if row['kind']=='startup':body+='local function startup_check()\n'+startup+'\npassed_startup=true\nend\nstartup_check()\n'
        cases.append({**row,'source':body+row['check']})
    return {'ready':ready,'capture':capture,'startup':startup},cases


class FakeRaid:
    def __init__(self):
        self.actors=[{'Char':n} for n in ['MT','OT','H1','H2','H3','DPS']]
        self.roles={'MT':'Tank','OT':'Tank','H1':'Healer','H2':'Healer','H3':'Healer','DPS':'DPS'}
        self.owner='owner';self.name='isolated';self.boss='boss';self.armed=True;self.strategy='stationary';self.start_ms=1000
        self.calls=[];self.fail=None
        control={'t':5800,'boss':'boss','entry':15956,'target':'7','source':'native combat.log melee; game_ms'}
        captured={'owner':'owner','main_guid':'7','boss_guid':'boss','scope':'healer_only_startup',
            'source':'owned_mt_during_seed_melee','clock':'game_ms','started_ms':1000,
            'seed_started_ms':2000,'seed_completed_ms':6000,'captured_ms':6100,'landed':2,'heavy_landed':1,'control':control}
        self.sample={'actors':{'MT':{'guid':'7','alive':True,'probe_owner':'owner','now_ms':6500,
            'health':{'current':90,'max':100},'position':{'x':0,'y':0,'z':0},'in_combat':True,
            'boss':{'guid':'boss','entry':15956},'probe':{'owner':'owner','started_ms':1000,
                'pull_threat':{'started_ms':2000,'ended_ms':6000,'landed':2,'heavy_landed':1},'early_healer_seed':captured}}},'errors':[]}

    def lua(self,name,code):
        self.calls.append((name,code))
        return name!=self.fail

    def collect(self,fn,stage):
        return {a['Char']:fn(a) for a in self.actors},[]


class EarlyHealerProofTests(unittest.TestCase):
    def test_during_seed_melee_proof_does_not_require_centre_or_post_seed_melee(self):
        raid=FakeRaid();fact=raid_tactics.early_healer_seed_proof(raid,raid.sample)
        self.assertEqual((fact['scope'],fact['control']['t'],fact['expires_ms']),('healer_only_startup',5800,8500))
        self.assertIsNone(raid_tactics.tank_engagement_proof(raid,raid.sample))

    def test_full_proof_compatibility_is_preserved(self):
        raid=FakeRaid();p=raid.sample['actors']['MT']['probe']
        p['engagement']={'ready':{'at_ms':6400,'control':{'t':6200,'boss':'boss','target':'7'}}}
        full=raid_tactics.tank_engagement_proof(raid,raid.sample)
        self.assertEqual(full['source'],'owned_mt_seed_and_melee')
        self.assertEqual((full['landed'],full['heavy_landed']),(2,1))

    def test_owner_identity_clock_and_counter_rejections(self):
        for field,value in [('owner','foreign'),('main_guid','8'),('boss_guid','foreign'),
                ('clock','wall_ms'),('scope','all_roles'),('source','peer_target'),
                ('heavy_landed',0),('heavy_landed',True),('landed',1),('started_ms',0),('captured_ms',60000)]:
            with self.subTest(field=field,value=value):
                raid=FakeRaid();raid.sample['actors']['MT']['probe']['early_healer_seed'][field]=value
                self.assertIsNone(raid_tactics.early_healer_seed_proof(raid,raid.sample))

    def test_pre_seed_post_seed_and_old_native_evidence_are_rejected(self):
        for timestamp in [1999,3000,6001,float('nan'),True]:
            with self.subTest(timestamp=timestamp):
                raid=FakeRaid();raid.sample['actors']['MT']['probe']['early_healer_seed']['control']['t']=timestamp
                self.assertIsNone(raid_tactics.early_healer_seed_proof(raid,raid.sample))

    def test_wrong_native_boss_victim_source_and_entry_are_rejected(self):
        for field,value in [('boss','other'),('target','8'),('entry',16573),('source','selected_target')]:
            with self.subTest(field=field):
                raid=FakeRaid();raid.sample['actors']['MT']['probe']['early_healer_seed']['control'][field]=value
                self.assertIsNone(raid_tactics.early_healer_seed_proof(raid,raid.sample))

    def test_missing_heavy_seed_dead_wrong_owner_and_old_run_are_rejected(self):
        changes=[lambda a:a['probe']['pull_threat'].update(heavy_landed=0),
            lambda a:a.update(alive=False),lambda a:a.update(probe_owner='other'),
            lambda a:a['probe'].update(owner='other'),lambda a:a.update(health={'current':0,'max':100}),
            lambda a:a.update(now_ms=8501),lambda a:a['probe'].update(started_ms=0)]
        for change in changes:
            with self.subTest(change=change):
                raid=FakeRaid();change(raid.sample['actors']['MT'])
                self.assertIsNone(raid_tactics.early_healer_seed_proof(raid,raid.sample))
        raid=FakeRaid();raid.start_ms=1500
        self.assertIsNone(raid_tactics.early_healer_seed_proof(raid,raid.sample))

    def test_unknown_nested_shapes_do_not_abort_an_optional_publication(self):
        for field in ['pull_threat','early_healer_seed']:
            raid=FakeRaid();raid.sample['actors']['MT']['probe'][field]=[1]
            self.assertIsNone(raid_tactics.early_healer_seed_proof(raid,raid.sample))
        raid=FakeRaid();raid.sample['actors']['MT']['probe']['early_healer_seed']['control']=True
        self.assertIsNone(raid_tactics.early_healer_seed_proof(raid,raid.sample))

    def test_only_three_owned_healers_receive_the_fact(self):
        raid=FakeRaid();receipt=raid_tactics.publish_early_healer_seed(raid,raid.sample)
        self.assertEqual(receipt['state'],'published')
        self.assertEqual({n for n,_ in raid.calls},{'H1','H2','H3'})
        self.assertTrue(all('c.role~="Healer"' in code and 'c.healer_seed_ready=' in code and 'c.main_ready=' not in code for _,code in raid.calls))
        raid_tactics.publish_early_healer_seed(raid,raid.sample)
        self.assertEqual(len(raid.calls),3)

    def test_partial_publication_retries_only_unacknowledged_healer(self):
        raid=FakeRaid();raid.fail='H2'
        first=raid_tactics.publish_early_healer_seed(raid,raid.sample)
        self.assertEqual(first['refused'],['H2'])
        raid.fail=None;raid.calls.clear()
        second=raid_tactics.publish_early_healer_seed(raid,raid.sample)
        self.assertEqual(second['state'],'published')
        self.assertEqual([n for n,_ in raid.calls],['H2'])

    def test_roster_mismatch_and_invalid_proof_publish_nothing(self):
        raid=FakeRaid();raid.roles['H3']='DPS'
        self.assertEqual(raid_tactics.publish_early_healer_seed(raid,raid.sample)['state'],'healer_roster_unconfirmed')
        self.assertEqual(raid.calls,[])
        raid=FakeRaid();raid.sample['errors']=[{'error':'unknown'}]
        self.assertIsNone(raid_tactics.publish_early_healer_seed(raid,raid.sample));self.assertEqual(raid.calls,[])

    def test_foreign_acknowledgement_cannot_skip_owned_publication(self):
        raid=FakeRaid();proof=raid_tactics.early_healer_seed_proof(raid,raid.sample)
        raid.early_healer_publication={'proof':{**proof,'owner':'foreign'},'acknowledged':['H1','H2','H3']}
        receipt=raid_tactics.publish_early_healer_seed(raid,raid.sample)
        self.assertEqual(receipt['proof']['owner'],'owner');self.assertEqual(len(raid.calls),3)

    def test_receiver_owner_role_and_freshness_fences_execute_in_lua(self):
        raid=FakeRaid();raid_tactics.publish_early_healer_seed(raid,raid.sample);code=raid.calls[0][1]
        for role,owner,clock,expected in [('Healer','owner',6500,True),('DPS','owner',6500,False),
                ('Tank','owner',6500,False),('Healer','other',6500,False),('Healer','owner',8501,False)]:
            with self.subTest(role=role,owner=owner,clock=clock):
                lua=LuaRuntime();lua.execute('concurrency_probe_owner='+raid_tactics.lua_value(owner)+
                    ';concurrency_probe_config='+raid_tactics.lua_value({'owner':'owner','role':role,'main_guid':'7','boss':'boss','require_tank_ready':True,'stationary':True,'main_ready':'untouched'})+
                    ';concurrency_probe_state={owner="owner",started_ms=1000};now=function() return '+str(clock)+' end')
                self.assertIs(lua.execute(code),expected)
                self.assertEqual(lua.eval('concurrency_probe_config.main_ready'),'untouched')

    def test_snapshot_publishes_early_fact_without_waiting_for_full_barrier_and_skips_cleanup(self):
        fixture=FakeRaid();raid=object.__new__(raid_tactics.TacticalRaid);raid.__dict__.update(fixture.__dict__)
        raid.state={};stages=[]
        def collect(fn,stage):
            stages.append(stage)
            if stage=='snapshot':return copy.deepcopy(fixture.sample['actors']),[]
            return {a['Char']:fn(a) for a in raid.actors},[]
        raid.collect=collect;raid.lua=fixture.lua;raid.capture_packets=lambda:stages.append('capture')
        snapshot=raid.snapshot()
        self.assertEqual(stages,['snapshot','early_healer_seed_publication','capture'])
        self.assertEqual(snapshot['early_healer_publication']['state'],'published')
        self.assertNotIn('engagement_publication',snapshot)
        stages.clear();fixture.calls.clear();partial=raid.snapshot(allow_partial=True)
        self.assertEqual(stages,['snapshot','capture']);self.assertEqual(fixture.calls,[])
        self.assertNotIn('early_healer_publication',partial)


class EarlyHealerLuaTests(unittest.TestCase):
    def test_dedicated_policy_cases(self):
        _,cases=early_healer_cases()
        for row in cases:
            with self.subTest(case=row['name']):LuaRuntime().execute(row['source'])

    def test_capture_precedes_centre_move_and_adds_no_wait(self):
        source=(ROOT/'scripts/anubrekhan_tactics.lua').read_text()
        seed=source.index('s.pull_threat.ended_ms=now()')
        capture=source.index('-- BEGIN owned early healer seed capture')
        centre=source.index('local returned=move_to(c.tank_anchor.x,c.tank_anchor.y,c.floor_z)',seed)
        self.assertLess(seed,capture);self.assertLess(capture,centre)
        self.assertNotRegex(source[capture:source.index('-- END owned early healer seed capture')],r'\b(?:wait|await)\(')


if __name__=='__main__':unittest.main()

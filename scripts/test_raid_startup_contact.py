"""Opening healing uses native damage/victim evidence independently of DPS readiness."""
import copy
import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

import raid_tactics
from raid_tactics import lua_value

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime


def opening_contact_cases(source_path=None):
    source=Path(source_path or ROOT/'scripts/anubrekhan_tactics.lua').read_text()
    ready='local function tank_seed_ready()'+source.split('    local function tank_seed_ready()',1)[1].split('    local function stationary_pull()',1)[0]
    base='''
clock=6500;concurrency_probe_owner="owner"
c={owner="owner",role="Healer",require_tank_ready=true,stationary=true,main_guid="7",boss="boss"}
s={owner="owner",started_ms=1000,pull_threat={started_ms=5000,landed=0,heavy_landed=0}}
function now() return clock end
local tank_alive=true
function unit() return {guid="7",alive=tank_alive,health=tank_alive and 40 or 0,max_health=100} end
combat={log=function(since) assert(since==1000);return rows end}
'''
    rows=[{'kind':'spell','spell':57755,'amount':1023,'t':4800,'src':{'guid':'7'},'dst':{'guid':'boss','entry':15956}},
          {'kind':'melee','t':6000,'src':{'guid':'boss','entry':15956},'dst':{'guid':'7'},'amount':7000}]
    cases=[]
    def add(name,changes='',expected=False,events=None):
        check='assert(tank_seed_ready()=='+str(expected).lower()+')'
        if expected:
            check+=';assert(s.opening_healer_release.scope=="healer_only_startup" and s.opening_healer_release.control.dst.guid=="7" and c.main_ready==nil and s.pull_threat.heavy_landed==0)'
        cases.append({'name':name,'source':base+'\nrows='+lua_value(events if events is not None else rows)+'\n'+changes+'\n'+ready+'\n'+check,'check':''})
    add('NativeContactReleasesHealingBeforeAnySeedLands',expected=True)
    dodged=copy.deepcopy(rows);dodged[1]['amount']=0
    add('DodgedBossMeleeStillProvesIntendedVictim',expected=True,events=dodged)
    add('DPSStillRequiresFullThreatAndControlBarrier','c.role="DPS"')
    add('OffTankStillRequiresFullBarrier','c.role="Tank"')
    add('LatestDifferentVictimBlocksOlderTankMelee',events=rows+[{'kind':'melee','t':6200,'src':{'guid':'boss','entry':15956},'dst':{'guid':'healer'}}])
    for name,index,path,value in [
        ('MissedThreatSpellCannotRelease',0,['amount'],0),
        ('OtherPlayersThreatDoesNotRelease',0,['src','guid'],'8'),
        ('OtherCreatureDamageDoesNotRelease',0,['dst','guid'],'other'),
        ('WrongThreatEntryDoesNotRelease',0,['dst','entry'],16573),
        ('UnknownThreatSpellDoesNotRelease',0,['spell'],12345),
        ('FutureHitDoesNotRelease',0,['t'],6600),
        ('PreRunHitDoesNotRelease',0,['t'],999),
        ('StaleBossMeleeDoesNotRelease',1,['t'],3999),
        ('FutureBossMeleeDoesNotRelease',1,['t'],6600),
        ('OtherBossMeleeDoesNotRelease',1,['src','guid'],'other'),
        ('WrongMeleeEntryDoesNotRelease',1,['src','entry'],16573),
        ('BossSpellIsNotMeleeVictimEvidence',1,['spell'],28783)]:
        changed=copy.deepcopy(rows);at=changed[index]
        for field in path[:-1]:at=at[field]
        at[path[-1]]=value
        add(name,events=changed)
    for name,change in [
        ('ForeignControllerCannotRelease','concurrency_probe_owner="other"'),
        ('ForeignTaskCannotRelease','s.owner="other"'),
        ('DeadTankCannotRelease','tank_alive=false'),
        ('AfterStartupCannotRelease','clock=42000'),
        ('UnknownNativeLogCannotRelease','combat.log=function() return nil end'),
        ('NativeReadErrorCannotRelease','combat.log=function() error("observation failed") end'),
        ('MissingMainGUIDCannotRelease','c.main_guid=nil'),
        ('MissingBossGUIDCannotRelease','c.boss=nil')]:
        add(name,change)
    add('StaleThreatHitDoesNotRelease','clock=11000',events=[rows[0],dict(rows[1],t=10800)])
    return cases


class OpeningHealerContactTests(unittest.TestCase):
    def test_native_contact_releases_only_healers_with_exact_fresh_evidence(self):
        for row in opening_contact_cases():
            with self.subTest(case=row['name']):
                vm=LuaRuntime();vm.execute(row['source'])

    def test_full_fifteen_minute_attempt_reaches_normal_runtime_selection(self):
        with mock.patch.object(sys,'argv',['raid_tactics.py','run','--seconds','900']), \
                mock.patch.object(raid_tactics.lab,'select_instance',side_effect=LookupError('selection sentinel')):
            with self.assertRaisesRegex(LookupError,'selection sentinel'):
                raid_tactics.main()

    def test_unbounded_or_too_short_attempt_is_rejected_before_runtime_access(self):
        for seconds in (0,29,901):
            with self.subTest(seconds=seconds), mock.patch.object(sys,'argv',['raid_tactics.py','run','--seconds',str(seconds)]), \
                    mock.patch.object(raid_tactics.lab,'select_instance') as select,contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:raid_tactics.main()
                self.assertEqual(error.exception.code,2)
                select.assert_not_called()


if __name__=='__main__':unittest.main()

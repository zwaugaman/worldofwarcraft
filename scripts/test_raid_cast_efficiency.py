"""Avoid repeated metadata/cooldown work without caching native usability."""
from pathlib import Path
import sys,unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime
from raid_clearance import HELPER as CLEARANCE_HELPER


def efficiency_cases(source_path=None):
    text=Path(source_path or ROOT/'scripts/anubrekhan_tactics.lua').read_text()
    cast='local function cast_boundary('+text.split('    local function cast_boundary(',1)[1].split('    local function refresh(',1)[0]
    base='''
local c={role="DPS",boss="boss"};local s={spellbook={},actions=0,blocked={},failures={},suppressed={}}
local cast_metadata,cast_cooldowns={},{};local successful,refused,server_range={},{},{}
local me_guid,class="self","mage";local deadline=1000000
clock=1000;finds=0;checks=0;submissions=0;waits=0;known=true;usable=true;cooldown_ms=0;records={}
function now() return clock end
function wait(seconds) waits=waits+1;clock=clock+(seconds==0 and 200 or seconds*1000) end
function pack_warning() return false end
function record(row) records[#records+1]=row end
me={position=function() return {x=0,y=0,z=0} end,power=function() return {current=100,max=100} end,
 health=function() return {current=100,max=100} end}
function unit() return {distance=20} end
spells={find=function() finds=finds+1;if known then return {id=1,rank=1,cast_ms=1000} end end,
 check=function() checks=checks+1;return {usable=usable,reason=not usable and "cooldown" or nil,cooldown_ms=cooldown_ms,target_valid=true} end}
act={cast=function(_,_,options) submissions=submissions+1;last_options=options;clock=clock+1000;return native_result or {ok=true} end}
'''
    rows=[]
    def add(name,body):rows.append({'name':name,'source':base+cast+'\n'+body,'check':''})
    add('KnownMetadataIsReusedButEveryCastChecksReadiness',
        'assert(cast("Frostbolt","boss"));assert(cast("Frostbolt","boss"));assert(finds==1 and checks==2 and submissions==2 and waits==5)')
    add('ObservedCooldownSkipsWorkUntilItsGameDeadline',
        'usable=false;cooldown_ms=3000;assert(not cast("Frostbolt","boss"));clock=clock+500;assert(not cast("Frostbolt","boss"));assert(finds==1 and checks==1 and submissions==0);clock=clock+3000;usable=true;assert(cast("Frostbolt","boss") and checks==2)')
    add('LongCooldownMemoIsBoundedToFiveGameSeconds',
        'usable=false;cooldown_ms=60000;assert(not cast("Frostbolt","boss"));clock=clock+5001;usable=true;assert(cast("Frostbolt","boss") and checks==2)')
    add('UnknownMetadataIsNotPermanentlyCached',
        'known=false;assert(not cast("Frostbolt","boss"));known=true;assert(cast("Frostbolt","boss") and finds==2)')
    add('HealersReuseMetadataButKeepFreshReadinessChecks',
        'c.role="Healer";assert(cast("Heal","friend"));assert(cast("Heal","friend") and finds==1 and checks==2)')
    add('TankProcReadinessIsNeverMemoized',
        'c.role="Tank";usable=false;cooldown_ms=3000;assert(not cast("Shield Slam","boss"));usable=true;assert(cast("Shield Slam","boss") and checks==2 and finds==1)')
    add('NativeFailureRemainsFalseAndRetained',
        'native_result={ok=false,error={code="out_of_range"}};assert(not cast("Frostbolt","boss"));assert(s.actions==0 and s.failures.out_of_range==1 and records[1].outcome==native_result);clock=clock+2000;native_result={ok=true};assert(cast("Frostbolt","boss") and last_options.approach==true)')
    add('PowerAndTargetEligibilityAreNeverCached',
        'assert(cast("Frostbolt","boss"));spells.check=function() checks=checks+1;return {usable=false,reason="no_power"} end;assert(not cast("Frostbolt","other") and checks==2 and submissions==1)')
    add('MissingCooldownDurationDoesNotInventAnExpiry',
        'usable=false;cooldown_ms=nil;assert(not cast("Frostbolt","boss"));assert(not cast("Frostbolt","boss") and checks==2)')
    unit='local function unit('+text.split('    local function unit(',1)[1].split('    local function creatures(',1)[0]
    own='''
local me_guid="self";local c={};local s={};local current=20;local maximum=100;local alive=true
me={health=function() return {current=current,max=maximum} end,position=function() return {map=533,x=10,y=20,z=287} end,
 alive=function() return alive end,in_combat=function() return false end}
local observe_fn=function() error("raw self cache must not define the current self pose") end
'''
    for name,change,check in [
        ('SelfUsesCurrentPoseHealthAndZeroDistance','', 'u.health==20 and u.max_health==100 and u.x==10 and u.y==20 and u.distance==0 and u.alive==true and u.in_combat==false'),
        ('SelfCorpseKeepsObservedZeroHealth','current=0;alive=false','u.health==0 and u.alive==false and u.distance==0'),
        ('UnknownSelfHealthCannotFallBackToStaleObject','maximum=0','u==nil')]:
        rows.append({'name':name,'source':own+unit+'\n'+change+'\nlocal u=unit("self");assert('+check+')','check':''})
    closing='''
local c={roster={"self"},targets={},encounter_boss="boss",anchor={x=0,y=0},floor_z=0,role="DPS"}
local s={};local me_guid="self";local clock=0;local deadline=2000
function now() return clock end
function wait(seconds) clock=clock+seconds*1000 end
me={health=function() return {current=100,max=100} end,position=function() return {map=533,x=0,y=0,z=0} end,
 alive=function() return true end,in_combat=function() return false end,moving=function() return false end}
local observe_fn=function() return {alive=true,health=100,max_health=100,in_combat=false} end
function cached_shape(u) return u end
events={seq=function() return 0 end,query=function() return {} end}
function creatures() return {} end
move={to=function() return {id=1} end};function result() return {ok=true} end
function record() end
world={route=function(points) return {ok=true,data={status="verified",completed_legs=1,from=me.position(),waypoints=points}} end}
function await(value) return value end
'''
    rows.append({'name':'ActualClearanceClosingAcceptsCurrentSelfIdleFlag','source':closing+unit+'\n'+CLEARANCE_HELPER+'\nassert(clearance_boss()==nil and s.clearance.complete==true and clock>=1000)','check':''})
    pal=text.split('                        if power.current<power.max*.7 then',1)[1].split('                    elseif class=="druid" then',1)[0]
    pal='if power.current<power.max*.7 then'+pal
    for name,swarm,target,f,expected in [
        ('SwarmTankAtEightyPercentGetsHolyLight',True,'main',.8,'Holy Light'),
        ('NormalEightyPercentPatientKeepsFlashOfLight',False,'main',.8,'Flash of Light'),
        ('SwarmOtherPatientKeepsOrdinarySelection',True,'other',.8,'Flash of Light'),
        ('NearlyFullSwarmTankDoesNotForceOverheal',True,'main',.98,None)]:
        setup='''
local power={current=100,max=100};local tank={};local me_guid="self";local primary="main"
local calls={};function cast(name) calls[#calls+1]=name;return true end
function fraction() return 1 end
function refresh() return false end
'''+f'local swarm={str(swarm).lower()};local target={{guid="{target}"}};local f={f}\n'
        check='assert(calls[#calls]=="'+expected+'")' if expected else 'assert(#calls==0)'
        rows.append({'name':name,'source':setup+pal+'\n'+check,'check':''})
    return rows


class CastEfficiencyTests(unittest.TestCase):
    def test_metadata_cooldown_self_pose_and_swarm_heal_policy(self):
        for case in efficiency_cases():
            with self.subTest(case=case['name']):
                LuaRuntime().execute(case['source'])


if __name__=='__main__':unittest.main()

"""Burst triage, native Guard ownership, executes and revived-tank recovery."""
from pathlib import Path
import sys,unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime


def burst_finish_cases(source_path=None):
    source=Path(source_path or ROOT/'scripts/anubrekhan_tactics.lua').read_text()
    finish=source.split('-- BEGIN verified boss finish policy',1)[1].split('-- END verified boss finish policy',1)[0]
    base='''
local c={stationary=true,role="DPS",main_guid="main",off_guid="off",boss="boss"}
local s={started_ms=1000};local class="warlock"
clock=10000;function now() return clock end
function fraction(u) return u.health/math.max(1,u.max_health) end
local boss={guid="boss",health=25,max_health=100};local guards={{guid="guard"}};local scarabs={}
local friends={main={alive=true},off={alive=true}}
function unit(guid) return friends[guid] end
rows={{kind="melee",t=9800,src={guid="guard",entry=16573},dst={guid="off"},amount=0}}
combat={log=function() return rows end};calls={};cast_allowed=true
function cast(name,target) calls[#calls+1]={name=name,target=target};return cast_allowed end
'''
    cases=[]
    def add(name,setup,check,body=finish,fixture=base):
        cases.append({'name':name,'source':fixture+body+'\n'+setup+'\n'+check,'check':''})
    add('LowBossWithNativeTankHeldGuardCanBeFinished','','assert(finish_boss(boss,guards,scarabs)==true and s.finish_burn.guards.guard.victim=="off")')
    add('NewerNonTankVictimBlocksBurn','rows[2]={kind="melee",t=9900,src={guid="guard",entry=16573},dst={guid="healer"}}','assert(not finish_boss(boss,guards,scarabs))')
    add('UnknownPetVictimCannotReuseOlderTankContact','rows[2]={kind="melee",t=9900,src={guid="guard",entry=16573},dst={guid="pet"}}','assert(not finish_boss(boss,guards,scarabs))')
    add('EveryGuardRequiresIndependentFreshContact','guards[2]={guid="second"}','assert(not finish_boss(boss,guards,scarabs))')
    add('TwoHeldGuardsCanBeBurned','guards[2]={guid="second"};rows[2]={kind="melee",t=9900,src={guid="second",entry=16573},dst={guid="main"}}','assert(finish_boss(boss,guards,scarabs))')
    for name,setup in [
        ('HighBossKeepsAddPriority','boss.health=31'),('DeadTankBlocksBurn','friends.main.alive=false'),
        ('StaleContactBlocksBurn','rows[1].t=5000'),('FutureContactBlocksBurn','rows[1].t=11000'),
        ('SpellFocusDoesNotProveGuardVictim','rows[1].spell=123'),('UnknownLogBlocksBurn','rows=nil'),
        ('ScarabPackKeepsAreaPriority','scarabs={{},{},{}}'),('OtherRoleCannotBurn','c.role="Healer"')]:
        add(name,setup,'assert(not finish_boss(boss,guards,scarabs))')
    for name,setup,expected in [
        ('WarlockUsesKnownExecuteAtQuarterHealth','','Drain Soul'),
        ('HunterUsesKnownExecuteAtTwentyPercent','class="hunter";boss.health=20','Kill Shot')]:
        add(name,setup,'assert(execute_target("boss",boss) and calls[1].name=="'+expected+'")')
    for name,setup in [('HealthyTargetDoesNotExecute','boss.health=26'),('UnknownExecuteFallsBack','cast_allowed=false'),
        ('WrongGUIDCannotExecute','boss.guid="other"'),('DeadTargetCannotExecute','boss.health=0'),
        ('HealerNeverExecutes','c.role="Healer"')]:
        add(name,setup,'assert(not execute_target("boss",boss))')
    recovery='local recovery_hold=false'+source.split('            local recovery_hold=false',1)[1].split('            if not swarm and not kiting then',1)[0]
    recovery='local function recovery_tick()\n'+recovery+'\nreturn recovery_hold\nend\n'
    recover_base='''
local c={main=true,boss="boss"};local s={reengage=true,battle_resurrections=1};local swarm=false
local hp=40;local stops=0;local taunts=0
function now() return 1000 end
me={health=function() return {current=hp,max=100} end}
combat={stop=function() stops=stops+1 end}
function cast(name) assert(name=="Taunt");taunts=taunts+1;return true end
'''
    add('RevivedTankWaitsForHealingWithoutRepeatedStops','', 'assert(recovery_tick() and recovery_tick() and stops==1 and taunts==0)',recovery,recover_base)
    add('RecoveredTankCanResumeOnceAtEightyFivePercent','hp=85','assert(not recovery_tick() and taunts==1 and s.reengage==false)',recovery,recover_base)
    add('RecoveryHoldPreservesSwarmTauntRestriction','swarm=true;hp=100','assert(not recovery_tick() and taunts==0)',recovery,recover_base)
    healer=source.split('-- BEGIN owned healer support',1)[1].split('-- END owned healer support',1)[0]
    healer='local function healer_tick()\n'+healer+'\nend\n'
    healing_base='''
clock=20000;local class="paladin";local me_guid="self"
local c={main_guid="tank",off_guid="off",boss="boss",roster={"self","tank","off"},stationary=true,
 arena_center={x=3273.376709,y=-3475.876709},floor_z=287.1}
local s={started_ms=1000,spellbook={},locust={cycles=1,active=true,complete=false,boss_known=true}}
local swarm=true;local own_hp=1;local power={type="mana",current=100,max=100};local deadline=1000000
local friends={tank={guid="tank",alive=true,health=80,max_health=100,distance=30,x=3273.376709,y=-3475.876709,z=287.1},
 off={guid="off",alive=true,health=90,max_health=100,distance=20,x=3273.376709,y=-3455.876709,z=287.1}}
local boss={guid="boss",alive=true,distance=46,x=3308.376709,y=-3475.876709,z=287.1,target="tank"}
friends.boss=boss
function unit(guid) return friends[guid] end
function boss_observation() return boss end
function lowest_friend() return friends.off end
function fraction(u) return u and u.health/math.max(1,u.max_health) or 1 end
function now() return clock end
function wait(seconds) clock=clock+(seconds or 0)*1000 end
me={position=function() return {map=533,x=3273.376709,y=-3445.876709,z=287.1} end,
 moving=function() return false end,casting=function() return nil end}
exposed=true;hot=true;local deny={};local calls={}
units={has_aura=function(guid,id) return guid=="tank" and id==28786 and exposed end,
 auras=function(guid) return guid=="tank" and exposed and {{spell=28786,stacks=8}} or {} end}
function aura(guid,name) if guid=="tank" and hot and name=="Rejuvenation" then return {name=name} end end
function cast(name,target) calls[#calls+1]={name=name,target=target};return not deny[name] end
function refresh() return false end
function record() end
function cast_boundary() clock=clock+1;return true end
spells={find=function(name) return {id=name,cast_ms=0} end,
 check=function() return {usable=true,target_valid=true,in_sight=true,cooldown_ms=0,range_yards=40,distance_yards=30} end}
world={ground_z=function() return 287.1 end}
group={info=function() return {members={}} end};local refused,server_range={},{}
function has_call(name,target) for _,v in ipairs(calls) do if v.name==name and (not target or target==v.target) then return true end end;return false end
'''
    add('PaladinBurstSkipsMaintenanceAndManaUtility','power.current=40','healer_tick();assert(has_call("Holy Light","tank") and not has_call("Divine Plea") and not has_call("Beacon of Light"))',healer,healing_base)
    add('PriestBurstPrioritizesSpiritAndFastHeal','class="priest";friends.tank.health=40','healer_tick();assert(has_call("Guardian Spirit","tank") and has_call("Flash Heal","tank") and not has_call("Shadowfiend"))',healer,healing_base)
    add('DruidBurstUsesSwiftmendBeforeHotMaintenance','class="druid";friends.tank.health=40','healer_tick();assert(has_call("Swiftmend","tank") and not has_call("Lifebloom"))',healer,healing_base)
    add('DruidUsesNourishWhenSwiftmendIsUnavailable','class="druid";friends.tank.health=40;deny.Swiftmend=true','healer_tick();assert(has_call("Nourish","tank"))',healer,healing_base)
    add('ResidualWindowKeepsTankBurstTreatment','swarm=false;exposed=false;s.locust.active=false;s.locust.complete=true;s.locust.ended_ms=clock-2000','healer_tick();assert(has_call("Holy Light","tank") and s.healer.burst.active)',healer,healing_base)
    add('HighStacksGetPredictiveHealBeforeHealthDrops','friends.tank.health=100','healer_tick();assert(has_call("Holy Light","tank"))',healer,healing_base)
    add('CriticalOtherPatientStillGetsTriage','class="priest";friends.off.health=20','healer_tick();assert(has_call("Power Word: Shield","off"))',healer,healing_base)
    add('PaladinKeepsCriticalOffTankWhileMainIsAboveHalf','friends.off.health=10;friends.tank.health=55','healer_tick();assert(has_call("Holy Shock","off"))',healer,healing_base)
    add('NormalEarlyHealthyWindowCanRestoreMana','swarm=false;exposed=false;s.locust.active=false;s.locust.cycles=0;friends.tank.health=100;power.current=40','healer_tick();assert(has_call("Divine Plea"))',healer,healing_base)
    add('ManaDropsAfterOldPostSwarmWindow','swarm=false;exposed=false;s.locust.active=false;s.locust.complete=true;s.locust.ended_ms=clock-30000;friends.tank.health=100;power.current=40','healer_tick();assert(has_call("Divine Plea"))',healer,healing_base)
    add('LatePhaseStillRefusesNewPlea','swarm=false;exposed=false;s.locust.active=false;s.locust.complete=true;s.locust.ended_ms=clock-46000;friends.tank.health=100;power.current=40','healer_tick();assert(not has_call("Divine Plea"))',healer,healing_base)
    add('DeadMainDoesNotPermitPleaOnHealthyOffTank','swarm=false;exposed=false;s.locust.active=false;s.locust.cycles=0;friends.tank.alive=false;friends.tank.health=0;power.current=40','healer_tick();assert(not has_call("Divine Plea"))',healer,healing_base)
    return cases


class BurstFinishTests(unittest.TestCase):
    def test_live_controller_fragments(self):
        for case in burst_finish_cases():
            with self.subTest(case=case['name']):LuaRuntime().execute(case['source'])


if __name__=='__main__':unittest.main()

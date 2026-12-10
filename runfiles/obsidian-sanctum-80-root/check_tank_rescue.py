"""Run the full raid controller against explicit tank-rescue scenarios.

The default engine is offline Lua 5.1. --native executes sealed fake APIs in
the owned SDK and requires the owner's ordinary native window.
"""
import argparse
import hashlib
import json
from pathlib import Path

from fixture_runtime import seal

parser = argparse.ArgumentParser()
parser.add_argument('--native', action='store_true')
parser.add_argument('--emit-only', action='store_true')
parser.add_argument('--source', type=Path)
parser.add_argument('--case', action='append')
args = parser.parse_args()
here = Path(__file__).resolve().parent
source = (args.source or here / 'party.lua').read_text()
cases = [
    'main_ranged_healer', 'main_ranged_other_tank', 'off_ranged_healer',
    'off_second_healer', 'off_split_pack', 'off_retain_own',
    'off_no_steal_main', 'off_deferred_taunt', 'main_close_other_tank',
    'off_close_main', 'off_rescue_during_boss',
    'main_native_contact', 'off_native_contact', 'main_native_parry',
    'off_spell_hit', 'off_other_victim', 'off_other_guardian',
]
if args.case:
    unknown = set(args.case) - set(cases)
    if unknown:
        parser.error('unknown cases: ' + ', '.join(sorted(unknown)))
    cases = [case for case in cases if case in args.case]
code = 'local source=' + json.dumps(source) + ';local cases=' + '{' + ','.join(json.dumps(c) for c in cases) + '}' + '''
local results={}
for _,case in ipairs(cases) do
 local clock=0;local operations={};local casts={};local approaches={};local position={map=615,x=0,y=0,z=60};local buffs={}
 local is_main=string.sub(case,1,5)=='main_'
 local native_contact=case=='main_native_contact' or case=='off_native_contact' or case=='main_native_parry'
 local contact_control=case=='off_spell_hit' or case=='off_other_victim' or case=='off_other_guardian'
 local close=case=='main_close_other_tank' or case=='off_close_main'
 local victim='healer'
 if case=='main_ranged_other_tank' or case=='off_second_healer' or case=='off_split_pack'
  or case=='off_retain_own' or case=='off_no_steal_main' or close then victim='other_tank' end
 local guardian={guid='guardian',entry=30453,health=1000,max_health=1000,distance=close and 4 or 25,target=victim,position={x=25,y=0,z=60}}
 if native_contact then guardian.target='self' elseif contact_control then guardian.target='other_tank' end
 local second={guid='second',entry=30453,health=1000,max_health=1000,distance=25,target=case=='off_split_pack' and 'other_tank' or case=='off_retain_own' and 'self' or 'healer',position={x=24,y=2,z=60}}
 local boss=case=='off_rescue_during_boss' and {guid='boss',entry=30449,health=10000,max_health=10000,distance=20,target='other_tank',position={x=20,y=0,z=60}} or nil
 local ally={guid='other_tank',health=1000,max_health=1000,distance=0,position={x=0,y=0,z=60}}
 local rows={guardian}
 if case=='off_second_healer' or case=='off_split_pack' or case=='off_retain_own' then rows[2]=second end
 if boss then rows[2]=boss end
 local by_guid={guardian=guardian,second=second,other_tank=ally,boss=boss}
 local e=setmetatable({}, {__index=_G})
 e.now=function() return clock end
 e.wait=function(seconds) clock=clock+seconds*1000;assert(clock<10000,'fixture exceeded game deadline') end
 e.await=function(r) return r end
 e.result=function() return nil end
 e.sanctum_config={owner='rescue_fixture',role='Tank',main=is_main,
  main_guid=is_main and 'self' or 'other_tank',off_guid=is_main and 'other_tank' or 'self',
  roles={self='Tank',other_tank='Tank',healer='Healer'},target='guardian',boss='boss',
  boss_engaged=boss~=nil,end_at_ms=2500}
 e.task={spawn=function(name,fn) if name=='sanctum_driver' then fn() end end}
 e.me={class=function() return is_main and 'warrior' or 'paladin' end,guid=function() return 'self' end,
  alive=function() return true end,in_combat=function() return true end,casting=function() return nil end,
  position=function() return position end,power=function() return {type='mana',current=100,max=100} end}
 local contact_sent=false
 e.events={seq=function() return 0 end,query=function(options)
  if (native_contact or contact_control) and options.types[1]=='damage' and not contact_sent then
   contact_sent=true
   return {{seq=1,data={taken=true,src={guid=case=='off_other_guardian' and 'second' or 'guardian',entry=30453},
    dst={guid=case=='off_other_victim' and 'healer' or 'self'},spell=case=='off_spell_hit' and 57728 or nil,
    amount=case=='main_native_parry' and 0 or 100,outcome=case=='main_native_parry' and 'parry' or 'hit'}}}
  end
  return {}
 end}
 e.client={watch=function() end,packets=function() return {} end}
 e.units={observe=function(id) return by_guid[id] end,scan=function() return rows end,
  has_aura=function() return false end,auras=function(id) return id=='self' and buffs or {} end}
 e.group={info=function() return {members={}} end}
 e.objects={find=function() return nil end}
 e.world={ground_z=function(x,y,z) return z end}
 e.spells={find=function(name) return {id=name,cast_ms=0} end,
  check=function(name)
   if case=='off_deferred_taunt' and name=='Hand of Reckoning' and clock<1000 then return {usable=false,reason='not_ready'} end
   return {usable=true}
  end,stop_auto_repeat=function() return {ok=true} end}
 e.combat={stop=function() end,attack=function(target) operations[#operations+1]={op='attack',target=target,at=clock} end}
 e.move={face=function() end}
 e.pet={info=function() return nil end}
 e.act={hp=function() return 1 end,mana=function() return 1 end,
  cast=function(name,target,options)
   local call={op='cast',name=name,target=target,at=clock,approach=options.approach}
   casts[#casts+1]=call;operations[#operations+1]=call;clock=clock+50
   if name=='Holy Shield' then buffs={{name='Holy Shield',mine=true,seconds_left=10}} end
   if name=='Taunt' or name=='Hand of Reckoning' then by_guid[target].target='self' end
   return {ok=true}
  end,
  approach=function(options)
   local call={op='approach',target=options.unit,at=clock}
   approaches[#approaches+1]=call;operations[#operations+1]=call
   by_guid[options.unit].distance=4;return {ok=true}
  end,
  go_to=function(p)
   assert(boss,'tank formation moved during '..case)
   operations[#operations+1]={op='go_to',at=clock};position={map=615,x=p.x,y=p.y,z=p.z};return {ok=true}
  end}
 local fn,err=loadstring(source);assert(fn,err);setfenv(fn,e);fn()
 local taunts={};for _,call in ipairs(casts) do
  if call.name=='Taunt' or call.name=='Hand of Reckoning' then taunts[#taunts+1]=call end
  assert(call.name~="Avenger's Shield",'ranged rescue used a bouncing attack')
 end
 if native_contact then
  assert(#approaches==0 and #casts>0,'native melee contact did not release attacks or still chased an uncorrelated pose')
  local strike=false;for _,call in ipairs(casts) do if call.target=='guardian' and (call.name=='Shield Slam' or call.name=='Hammer of the Righteous' or call.name=='Shield of Righteousness' or call.name=='Judgement of Light') then strike=true end end
  assert(strike,case..': tank failed to attempt a native threat attack after incoming melee contact')
  assert(#taunts==0 and e.sanctum_state.guardian_contact.event_seq==1,'contact did not preserve native evidence/target ownership')
  assert(e.sanctum_state.guardian_pull_policy=='native_melee_contact_releases_pull_line','native contact did not release the distance gate')
 elseif case=='main_ranged_healer' or case=='off_ranged_healer' or case=='off_second_healer'
  or case=='off_split_pack' or case=='off_deferred_taunt' or case=='off_rescue_during_boss' then
  local expected=(case=='off_second_healer' or case=='off_split_pack') and 'second' or 'guardian'
  assert(#taunts==1 and taunts[1].target==expected,'tank failed to take its assigned active creature')
  assert(operations[1]==taunts[1] and taunts[1].approach==false,'ranged rescue did not precede movement/attacks')
  assert(e.sanctum_state.selected_target and e.sanctum_state.selected_target.guid==expected,'waiting state hid its selected target')
  if case=='off_deferred_taunt' then assert(taunts[1].at>=1000,'local cooldown bypassed readiness') end
 else
  assert(#taunts==0,"tank stole the other tank's single creature")
  if case=='off_retain_own' then assert(e.sanctum_state.selected_target.guid=='second','off tank abandoned its own active add') end
 end
 if not close and not boss and not native_contact then assert(#approaches==0,'tank walked ahead of a ranged guardian pull') end
 results[#results+1]={case=case,passed=true,taunts=taunts,approaches=approaches}
end
return {passed=true,cases=results,scope='full controller, fake actors/actions; native encounter acceptance pending'}
'''
code = seal(code)
payload = {'source_sha256': hashlib.sha256(source.encode()).hexdigest(), 'code': code}
(here / 'tank-rescue-fixture-payload.json').write_text(json.dumps(payload))
if args.emit_only:
    print(json.dumps({'emitted': True, 'cases': len(cases), 'source_sha256': payload['source_sha256']}))
else:
    if args.native:
        import manage
        d = manage.initialize()
        result = d.lua('Ascot', code)
        engine = 'owned native SDK; fake gameplay APIs'
    else:
        from fixture_runtime import execute
        result = execute(code)
        engine = 'offline Lua5.1; native SDK acceptance pending'
    suffix = 'native' if args.native else 'offline'
    (here / ('tank-rescue-fixture-' + suffix + '-result.json')).write_text(json.dumps({
        'source_sha256': payload['source_sha256'], 'engine': engine, **result,
    }, indent=2))
    print(json.dumps({'passed': result.get('passed'), 'cases': len(result.get('cases', [])),
                      'source_sha256': payload['source_sha256'], 'engine': engine}))

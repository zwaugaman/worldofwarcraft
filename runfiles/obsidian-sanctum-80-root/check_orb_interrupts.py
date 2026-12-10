"""Exercise hazard warnings while a fake heal or ordinary movement is pending."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
from fixture_runtime import execute, seal

parser = argparse.ArgumentParser()
parser.add_argument('--native', action='store_true')
parser.add_argument('--source', type=Path)
parser.add_argument('--case')
args = parser.parse_args()
here = Path(__file__).resolve().parent
source = (args.source or here / 'party.lua').read_text()
guid = (0xF130 << 48) | (30681 << 24) | 17
raw = guid.to_bytes(8, 'little')
packed = bytes([sum(1 << i for i, v in enumerate(raw) if v)]) + bytes(v for v in raw if v)
packet = (packed * 2 + bytes([1]) + struct.pack('<III', 57752, 0, 0)
          + bytes([0, 0]) + struct.pack('<I', 0)).hex()
cases = [
    {'name': 'cast_warning_heal', 'warning': True, 'summon': True, 'walking': False},
    {'name': 'completed_only_heal', 'warning': False, 'summon': True, 'walking': False},
    {'name': 'warning_without_summon', 'warning': True, 'summon': False, 'walking': False},
    {'name': 'warning_during_ordinary_move', 'warning': True, 'summon': True, 'walking': True},
    {'name': 'warning_before_walk_enters_area', 'warning': True, 'summon': True, 'walking': True, 'outside': True},
    {'name': 'cast_warning_near_caster', 'warning': True, 'summon': True, 'walking': False, 'near': True},
]
if args.case:
    cases = [c for c in cases if c['name'] == args.case]
    if not cases:
        parser.error('unknown case')

import manage
code = ('local source=' + json.dumps(source) + ';local caster=' + json.dumps(str(guid))
        + ';local packet=' + json.dumps(packet) + ';local cases=' + manage.prep.lua_value(cases)
        + ''';local results={}
for _,test in ipairs(cases) do
 local clock,tasks,walks,stops=0,{},{},{}
 local pos={map=615,x=3246,y=test.outside and 535 or test.near and 502 or test.walking and 510 or 512,z=58.6}
 local casting,moving,cast_cancel,move_cancel=false,false,false,false
 local summon_sent=false;local confirmed_before_completion=false
 local e=setmetatable({}, {__index=_G})
 e.now=function() return clock end;e.wait=function(s) coroutine.yield(s*1000) end;e.await=function(r) return r end
 e.task={spawn=function(name,fn) tasks[#tasks+1]={name=name,co=coroutine.create(fn),wake=clock} end}
 e.sanctum_config={owner='fixture',role='Healer',main=false,main_guid='tank',off_guid='off',roles={tank='Tank',self='Healer'},boss=test.walking and 'boss' or nil,boss_entry=30452,target=caster,end_at_ms=7500}
 e.me={guid=function() return 'self' end,class=function() return 'paladin' end,alive=function() return true end,in_combat=function() return true end,position=function() return pos end,moving=function() return moving end,casting=function() return casting and {spell='Holy Light'} or nil end,power=function() return {type='mana',current=100,max=100} end}
 e.units={observe=function(id)
  if id==caster then return {guid=caster,entry=30681,health=100000,max_health=100000,distance=12,target='tank',target_observed=true,position={x=3246,y=500,z=58.6}} end
  if id=='boss' then return {guid='boss',entry=30449,health=1000000,max_health=1000000,distance=10,target='tank',position={x=3246,y=500,z=58.6}} end
  if id=='tank' then return {guid='tank',health=700,max_health=1000,distance=18,position={x=3256,y=500,z=58.6}} end
 end,has_aura=function() return false end,scan=function() return {} end,auras=function(id) return id=='tank' and {{name='Beacon of Light',mine=true}} or {} end}
 e.group={info=function() return {members={{guid='tank',alive=true,in_range=true,health={current=test.walking and 950 or 700,max=1000}}}} end}
 e.objects={find=function() return nil end}
 e.events={seq=function() return 0 end,query=function(q)
  if test.warning and clock>=500 and (q.since or 0)<1 then return {{seq=1,data={spell=57753,cast_ms=3000,unit={guid=caster,entry=30681}}}} end
  return {}
 end}
 e.client={watch=function() end,packets=function()
  if test.summon and not summon_sent and clock>=3500 then summon_sent=true;return {{opcode=306,hex=packet,time_ms=1000}} end
  return {}
 end}
 e.world={ground_z=function(x,y,z) return z end}
 e.combat={stop=function() end}
 e.move={stop=function() move_cancel=true;stops[#stops+1]={kind='move',at=clock};return {ok=true} end}
 e.spells={find=function(name) return name=='Holy Light' and {id=name,cast_ms=2500} or nil end,check=function() return {usable=true} end,stop_auto_repeat=function() end,stop_casting=function() cast_cancel=true;casting=false;stops[#stops+1]={kind='cast',at=clock};return {ok=true} end}
 e.act={hp=function() return 1 end,mana=function() return 1 end,
 cast=function()
  casting=true;cast_cancel=false;local limit=clock+2500
  while clock<limit and not cast_cancel do e.wait(.05) end
  casting=false;return cast_cancel and {ok=false,error={code='cancelled'}} or {ok=true}
 end,
 go_to=function(p)
  local row={op=e.sanctum_state.phase,started_ms=clock,destination=p};walks[#walks+1]=row
  moving=true;move_cancel=false
  while true do
   local dx,dy,dz=p.x-pos.x,p.y-pos.y,p.z-pos.z;local distance=math.sqrt(dx*dx+dy*dy+dz*dz)
   if distance<.001 then break end
   e.wait(.05)
   if move_cancel then moving=false;row.cancelled_ms=clock;return {ok=false,error={code='cancelled'}} end
   local step=math.min(distance,.35);pos={map=615,x=pos.x+dx/distance*step,y=pos.y+dy/distance*step,z=pos.z+dz/distance*step}
  end
  moving=false;row.arrived_ms=clock;return {ok=true}
 end}
 local fn,err=loadstring(source);assert(fn,err);setfenv(fn,e);fn()
 local iterations=0
 while #tasks>0 do
  table.sort(tasks,function(a,b) return a.wake<b.wake end)
  local t=table.remove(tasks,1);clock=t.wake;iterations=iterations+1
  assert(iterations<10000 and clock<12000,'orb fixture exceeded its bounds')
  local ok,delay=coroutine.resume(t.co);assert(ok,delay)
  if clock<3500 and e.sanctum_state.flame_warnings then confirmed_before_completion=true end
  if coroutine.status(t.co)~='dead' then t.wake=clock+(delay or 0);tasks[#tasks+1]=t end
 end
 local escape
 for _,w in ipairs(walks) do if w.op=='conjure_area_escape' and w.arrived_ms then escape=w;break end end
 if test.outside then assert(not escape and math.sqrt((pos.x-3246)^2+(pos.y-500)^2)>=25,'ordinary walk entered the known area')
 else assert(escape,'warning did not complete an escape') end
 assert(not confirmed_before_completion,'cast warning was mislabeled as a confirmed orb')
 if test.warning then
  assert(stops[1] and stops[1].at<1000,'warning waited for the ordinary operation to finish')
  if not test.outside then
   assert(escape.arrived_ms<(test.near and 5500 or 3500),'precaution did not meet the bounded fake escape deadline')
   assert(not escape.cancelled_ms,'a completed packet cancelled an already safe escape')
  end
  assert(e.sanctum_state.flame_cast_warnings==1,'cast warning was lost or repeated')
 else assert(stops[1] and stops[1].at>=3500 and stops[1].at<=4000,'completed-only warning did not preempt promptly') end
 if test.walking then assert(stops[1].kind=='move','ordinary movement was not preempted') end
 if test.summon then assert(e.sanctum_state.flame_warnings==1,'confirmed area evidence was lost')
 else assert(not e.sanctum_state.flame_warnings,'missing summon invented a confirmed area') end
 results[#results+1]={case=test.name,passed=true,escape=escape,stops=stops,preemptions=e.sanctum_state.flame_preemptions}
end
return {passed=true,cases=results,scope='cooperative fake cast/movement at7yd/s; separate precaution and confirmed evidence; no native map, CC, interrupt or raid-clear claim'}
''')
code = seal(code)
payload = {'source_sha256': hashlib.sha256(source.encode()).hexdigest(), 'code': code}
(here / 'orb-preempt-fixture-payload.json').write_text(json.dumps(payload))
result = manage.initialize().lua('Ascot', code) if args.native else execute(code)
result.update(source_sha256=payload['source_sha256'], engine='native SDK Lua with fake actors' if args.native else 'offline Lua5.1')
(here / ('orb-preempt-native-result.json' if args.native else 'orb-preempt-offline-result.json')).write_text(json.dumps(result, indent=2))
print(json.dumps({'passed': result['passed'], 'cases': result['cases'], 'engine': result['engine']}))

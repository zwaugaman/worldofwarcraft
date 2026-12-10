import argparse,hashlib,json,struct
import manage
from fixture_runtime import execute,seal
p=argparse.ArgumentParser();p.add_argument('--offline',action='store_true');args=p.parse_args()
d=None if args.offline else manage.initialize();src=(manage.HERE/"party.lua").read_text()
fixtures=[]
for spell in (57752,57753):
 b=bytes([1,13,1,13,1])+struct.pack("<III",spell,0,0)+bytes([0,0])+struct.pack("<I",0)
 fixtures.append({"spell":spell,"hex":b.hex()})
fixtures.append({"spell":0,"hex":""})
for mode in ('radial_missing','radial_step','all_missing','overlap','same_caster_two_areas','duplicate','arrival_tolerance'):
 b=bytes([1,13,1,13,1])+struct.pack('<III',57752,0,0)+bytes([0,0])+struct.pack('<I',0)
 second=bytes([1,16,1,16,1])+struct.pack('<III',57752,0,0)+bytes([0,0])+struct.pack('<I',0)
 fixtures.append({'spell':57752,'hex':b.hex(),'second':second.hex(),'mode':mode})
code="local source="+json.dumps(src)+";local fixtures="+manage.prep.lua_value(fixtures)+''' ;local results={}
for _,test in ipairs(fixtures) do
 local clock=0;local pos={map=615,x=3246,y=500,z=58.6};local requested
 local e=setmetatable({}, {__index=_G})
 e.now=function() return clock end;e.wait=function(s) clock=clock+s*1000;assert(clock<10000,"unbounded fixture") end;e.await=function(r) return r end
 e.sanctum_config={owner="fixture",main=true,main_guid="13",role="Tank",roles={["13"]="Tank"},end_at_ms=1000}
 e.task={spawn=function(_,fn) fn() end}
 e.me={class=function() return "paladin" end,guid=function() return "13" end,alive=function() return true end,in_combat=function() return true end,casting=function() return nil end,position=function() return pos end,power=function() return {type="mana",current=1,max=1} end}
 e.events={seq=function() return 0 end,query=function() return {{seq=1,data={spell=57753,unit={guid="13",entry=30681},cast_ms=3000}}} end}
 local packets=test.spell==0 and {} or {{opcode=306,hex=test.hex,time_ms=1000}}
 if test.mode=='overlap' then packets[#packets+1]={opcode=306,hex=test.second,time_ms=1001}
 elseif test.mode=='same_caster_two_areas' or test.mode=='duplicate' then packets[#packets+1]={opcode=306,hex=test.hex,time_ms=1001} end
 e.client={watch=function() end,packets=function() local p=packets;packets={};return p end}
 local reads=0
 e.units={observe=function(id) if id=="13" or id=="16" then
  reads=reads+1;local second=id=='16' or (test.mode=='same_caster_two_areas' and reads>=2)
  return {guid=id,entry=30681,health=100,max_health=100,distance=0,position={x=second and 3273 or 3246,y=500,z=58.6}}
 end end,scan=function() return {} end,has_aura=function() return false end}
 e.world={ground_z=function(x,y,z)
  if test.mode=='all_missing' then return nil end
  if x>3272 and math.abs(y-500)<1 then
   if test.mode=='radial_missing' then return nil end
   if test.mode=='radial_step' then return z+10 end
  end
  return z
 end}
 e.act={hp=function() return 1 end,mana=function() return 1 end,go_to=function(p) requested=p;pos={map=615,x=p.x-(test.mode=='arrival_tolerance' and 2.4 or 0),y=p.y,z=p.z-(test.mode=='arrival_tolerance' and 2.9 or 0)};clock=2000;return {ok=true} end}
 e.spells={find=function() return nil end,stop_auto_repeat=function() end};e.combat={stop=function() end}
 local fn,err=loadstring(source);assert(fn,err);setfenv(fn,e);fn()
 if test.spell==0 then assert(not requested and not e.sanctum_state.flame_warnings,"unconsumed cast-start-only control invented a completed summon")
 elseif test.mode=='all_missing' then assert(not requested and e.sanctum_state.flame_escape and e.sanctum_state.flame_escape.reason=='no_verified_escape_point','missing floors did not retain an explicit bounded failure')
 else assert(requested and math.sqrt((requested.x-3246)^2+(requested.y-500)^2)>=25,"summon did not trigger an escape beyond20yd with margin") end
 if test.mode=='radial_missing' or test.mode=='radial_step' then assert(math.abs(requested.y-500)>1,'invalid radial floor did not select another direction') end
 if test.mode=='overlap' or test.mode=='same_caster_two_areas' then
  assert(math.sqrt((requested.x-3273)^2+(requested.y-500)^2)>=25,'escape entered another live area')
  assert(e.sanctum_state.flame_warnings==2,'distinct live areas were lost')
 end
 if test.mode=='duplicate' then assert(e.sanctum_state.flame_warnings==1,'duplicate completed packet invented another area') end
 if test.mode=='arrival_tolerance' then
  assert(math.sqrt((pos.x-3246)^2+(pos.y-500)^2+(pos.z-58.6)^2)>=25,'accepted arrival tolerance consumed the safety margin')
  assert(e.sanctum_state.flame_arrivals==1,'safe observed arrival was not distinguished from a move attempt')
 end
 results[#results+1]={spell=test.spell,mode=test.mode,destination=requested,passed=true}
end
return {passed=true,cases=results,scope="full controller with native-format summon/conjure SpellGo and cast-start-only control; no native actions"}
'''
code=seal(code)
manage.lab.write_json(manage.HERE/"orb-fixture-payload.json",{"code":code})
r=execute(code) if args.offline else d.lua("Ascot",code)
manage.lab.write_json(manage.HERE/("orb-fixture-offline-result.json" if args.offline else "orb-fixture-result.json"),{"source_sha256":hashlib.sha256(src.encode()).hexdigest(),"engine":"offline Lua5.1" if args.offline else "native SDK Lua with fake actors",**r});print(json.dumps(r))

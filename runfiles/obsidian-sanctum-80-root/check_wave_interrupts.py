"""Cooperative fake actors test warning/cast/movement races without a game."""
import argparse,hashlib,json,struct
from pathlib import Path
from fixture_runtime import execute,seal

p=argparse.ArgumentParser();p.add_argument('--native',action='store_true');args=p.parse_args()
here=Path(__file__).resolve().parent;source=(here/'party.lua').read_text()

def packed(guid):
    b=guid.to_bytes(8,'little');return bytes([sum(1<<i for i,v in enumerate(b) if v)])+bytes(v for v in b if v)

guid=(0xF130<<48)|(30616<<24)|17
visual=(packed(guid)*2+bytes([1])+struct.pack('<III',57494,0,0)+bytes([0,0])+struct.pack('<I',2)+packed(guid)).hex()
cases=[]
for name,side,main,early in [('ranged_left_visual','left',False,True),('ranged_right_visual','right',False,True),('ranged_right_move_only','right',False,False),('main_left_visual','left',True,True),('main_right_visual','right',True,True)]:
    move=(packed(guid)+bytes([0])+struct.pack('<fff',3211 if side=='left' else 3286,484 if side=='left' else 508,57.083332)).hex()
    cases.append({'name':name,'side':side,'main':main,'early':early,'visual':visual,'move':move})
# JSON objects are not Lua tables. Build only the small fixture data here.
def lit(v):
    if isinstance(v,str):return json.dumps(v)
    if isinstance(v,bool):return 'true' if v else 'false'
    if isinstance(v,list):return '{'+','.join(lit(x) for x in v)+'}'
    if isinstance(v,dict):return '{'+','.join('['+lit(k)+']='+lit(x) for k,x in v.items())+'}'
    return str(v)
code='local source='+json.dumps(source)+';local cases='+lit(cases)+''';local results={}
for _,test in ipairs(cases) do
 local clock=0;local tasks={};local walks={};local stops={};local casting=false;local cast_cancel=false;local moving=false;local move_cancel=false
 local pos={map=615,x=test.main and 3246 or 3274,y=test.main and 550 or 556,z=58.6}
 local visual_sent,move_sent=false,false
 local e=setmetatable({}, {__index=_G})
 e.now=function() return clock end
 e.wait=function(s) coroutine.yield(s*1000) end
 e.await=function(r) return r end
 e.task={spawn=function(name,fn) tasks[#tasks+1]={name=name,co=coroutine.create(fn),wake=clock} end}
 e.sanctum_config={owner='fixture',role=test.main and 'Tank' or 'Healer',main=test.main,main_guid='tank',off_guid='off',roles={tank='Tank',self=test.main and 'Tank' or 'Healer'},boss='boss',boss_entry=28860,target='boss',end_at_ms=11000}
 e.me={guid=function() return 'self' end,class=function() return test.main and 'warrior' or 'paladin' end,alive=function() return true end,in_combat=function() return true end,position=function() return pos end,moving=function() return moving end,casting=function() return casting and {spell='Holy Light'} or nil end,power=function() return {type='mana',current=100,max=100} end}
 e.units={observe=function(id)
  if id=='boss' then return {guid='boss',entry=28860,health=1000000,max_health=1000000,distance=test.main and 4 or 25,target='tank',position={x=3246,y=551,z=58.6}} end
  if id=='tank' then return {guid='tank',health=700,max_health=1000,distance=20,position={x=3246,y=545,z=58.6}} end
 end,has_aura=function() return false end,scan=function() return {} end,auras=function(id) return id=='tank' and {{name='Beacon of Light',mine=true}} or {} end}
 e.group={info=function() return {members={{guid='tank',alive=true,in_range=true,health={current=700,max=1000}}}} end}
 e.objects={find=function() return nil end}
 e.events={seq=function() return 0 end,query=function() return {} end}
 e.client={watch=function() end,packets=function()
  local out={}
  if test.early and not visual_sent and clock>=500 then visual_sent=true;out[#out+1]={opcode=306,hex=test.visual,time_ms=1000} end
  if not move_sent and clock>=4100 then move_sent=true;out[#out+1]={opcode=221,hex=test.move,time_ms=1450} end
  return out
 end}
 e.world={ground_z=function(x,y,z) return z end}
 e.combat={stop=function() end,attack=function() end}
 e.move={face=function() end,stop=function() move_cancel=true;stops[#stops+1]={kind='move',at=clock};return {ok=true} end}
 e.spells={find=function(name) return name=='Holy Light' and {id=name,cast_ms=2500} or nil end,check=function() return {usable=true} end,stop_auto_repeat=function() return {ok=true} end,stop_casting=function() cast_cancel=true;casting=false;stops[#stops+1]={kind='cast',at=clock};return {ok=true} end}
 e.act={hp=function() return 1 end,mana=function() return 1 end,
 cast=function()
  casting=true;cast_cancel=false;local limit=clock+2500
  while clock<limit and not cast_cancel do e.wait(.05) end
  casting=false
  return cast_cancel and {ok=false,error={code='cancelled'}} or {ok=true}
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
  assert(iterations<10000 and clock<15000,'cooperative fixture exceeded its bounds')
  local ok,delay=coroutine.resume(t.co);assert(ok,delay)
  if coroutine.status(t.co)~='dead' then t.wake=clock+(delay or 0);tasks[#tasks+1]=t end
 end
 assert(e.sanctum_state.packet_wave_side==test.side,'movement packet chose the wrong gap')
 local stage,dodge
 for _,walk in ipairs(walks) do
  if walk.op=='lava_wave_stage' then stage=walk end
  if walk.op=='lava_wave_dodge' then dodge=walk end
 end
 assert(dodge and dodge.arrived_ms,'movement warning did not reach its requested fake gap')
 assert(dodge.destination.x==(test.main and 3246 or 3255),'wave destination retained the exposed right-spawn position')
 assert(dodge.destination.y==(test.side=='left' and (test.main and 550 or 556) or (test.main and 526 or 532)),'wrong safe gap')
 if test.early then
  assert(stage and stage.started_ms<4100,'visual did not stage before native movement dispatch')
  assert(e.sanctum_state.visual_wave_warnings==1,'visual warning was lost or duplicated')
  if not test.main then assert(stops[1] and stops[1].kind=='cast' and stops[1].at<1000,'long healing cast was not promptly interrupted by the early warning') end
 else
  assert(not stage and not e.sanctum_state.visual_wave_warnings,'missing visual was invented')
  assert(stops[1] and stops[1].at>=4100,'movement-only control invented an earlier warning')
 end
 results[#results+1]={case=test.name,passed=true,walks=walks,preemptions=e.sanctum_state.wave_preemptions,stops=stops}
end
return {passed=true,cases=results,scope='full controller with cooperative fake casts,7yd/s straight movement and native-format visual/movement headers; no map routing, server timing or raid-clear claim'}
'''
code=seal(code)
payload={'source_sha256':hashlib.sha256(source.encode()).hexdigest(),'code':code};(here/'wave-interrupt-fixture-payload.json').write_text(json.dumps(payload))
if args.native:
    import manage
    result=manage.initialize().lua('Ascot',code)
else:result=execute(code)
result.update(source_sha256=payload['source_sha256'],engine='native SDK Lua with fake actors' if args.native else 'offline Lua5.1')
(here/('wave-interrupt-native-result.json' if args.native else 'wave-interrupt-offline-result.json')).write_text(json.dumps(result,indent=2))
print(json.dumps({'passed':result['passed'],'cases':[{'name':r['case'],'passed':r['passed'],'stops':r['stops'],'arrivals':[{'op':w['op'],'at':w.get('arrived_ms')} for w in r['walks']]} for r in result['cases']],'engine':result['engine'],'scope':result['scope']}))

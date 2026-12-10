"""Prepare a mocked Lua gate; execute only in this run's quiet pinned client."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import sys
import manage as m


CASE_COUNT=14


def gate_source(party_source=None):
    source=json.dumps(party_source if party_source is not None else (m.HERE/'party.lua').read_text(encoding='utf-8'),ensure_ascii=False)
    return 'local source='+source+'\n'+r'''
local reports={}
local function find(a,name,target)
 for i,v in ipairs(a) do if v.name==name and (not target or v.target==target) then return i end end
end
local function run(spec)
 local clock,actions=0,{}
 local function note(name,target) actions[#actions+1]={name=name,target=target};return {ok=true} end
 local function unit(g,x,hp,target)
  return {guid=g,x=x,y=0,z=0,health=hp or 100,max_health=100,alive=true,attackable=true,
   distance=math.abs(x),in_sight=true,reachable=true,reaction="hostile",target=target,in_combat=true}
 end
 local near=unit("near",spec.blocked and 8 or 2,100,"tank")
 local far=unit("far",25,100,"healer");far.casting={name="Arcane Bolt"}
 local extra=unit("extra",3,100,"tank");local fourth=unit("fourth",4,100,"tank")
 local tank=unit("tank",0,spec.tank_critical and 10 or 100);tank.reaction="friendly"
 local healer=unit("healer",10,spec.critical and 10 or 100);healer.reaction="friendly"
 local own=unit(spec.class,0,100);own.reaction="friendly"
 if spec.class=="warrior" then own=tank elseif spec.class=="priest" then own=healer end
 local units_by={near=near,far=far,extra=extra,fourth=fourth,tank=tank,healer=healer,[spec.class]=own}
 local env={}
 setmetatable(env,{__index=_G})
 env.now=function() return clock end
 env.wait=function(s) clock=clock+s*1000;assert(clock<2000,"unbounded mocked loop") end
 env.await=function(r) return r end
 env.diremaul_config={owner="mock",leader="tank",healer="healer",tank_guids={"tank"},role=spec.class=="warrior" and "tank" or "dps",
  target=spec.far_focus and "far" or "near",conservative_pull=spec.conservative~=false,combat_anchor={x=0,y=0,z=0},melee_leash=15,
  melee_focus=spec.hold and nil or (spec.stale and "far" or "near"),melee_hold=spec.hold or false,
  resume=true,end_at_ms=300,closing_seconds=0}
 -- Lua's and/or idiom cannot represent a deliberate nil middle operand.
 if spec.hold then env.diremaul_config.melee_focus=nil end
 env.me={class=function() return spec.class end,guid=function() return own.guid end,level=function() return 60 end,
  alive=function() return true end,in_combat=function() return true end,moving=function() return false end,
  casting=function() return false end,position=function() return {x=0,y=0,z=0,map=429} end,
  health=function() return {current=own.health,max=100} end,power=function() return {type="mana",current=100,max=100} end}
 env.task={spawn=function(_,fn) fn() end}
 env.talents={points=function() return 0 end}
 env.units={get=function(g) assert(g~=nil,"native unit lookup rejects a missing guid");return units_by[g] end,nearby=function() return {near,far,extra,fourth} end,
  threats=function() return {near,far,extra,fourth} end,has_aura=function() return false end}
 env.group={info=function() return {members={{guid="tank",alive=true,in_range=true,distance=0,health={current=tank.health,max=100}},
  {guid="healer",alive=true,in_range=true,distance=10,health={current=healer.health,max=100}}}} end
 }
 env.items={count=function() return 0 end,cooldown=function() return 0 end}
 env.spells={find=function(n) return {id=n} end,check=function(id,g)
  local u=units_by[g]
  if id=="Crusader Strike" then return {usable=false,reason="cooldown"} end
  if id=="Judgement of Light" and u and u.distance>10 then
   if spec.nominal_only then return {usable=true,nominal_range_exceeded=true,range_yards=10,distance_yards=u.distance} end
   return {usable=false,reason="out_of_range"}
  end
  if u and u.distance>5 and (id=="Shield Slam" or id=="Revenge" or id=="Devastate" or id=="Heroic Strike" or id=="Sinister Strike") then return {usable=false,reason="out_of_range"} end
  return {usable=true}
 end,cast=function(id,g) return note("cast:"..id,g) end,cast_at=function(id) return note("area:"..id) end,
 stop_casting=function() end,stop_auto_repeat=function() end,cooldown=function() return 0 end}
 env.act={hp=function() return own.health/100 end,mana=function() return 1 end,
  cast=function(id,g,options)
   note("cast:"..id,g)
   if id==spec.native_refusal then
    if spec.clear_target then env.diremaul_config.target=nil end
    note("native_refusal:"..(spec.refusal_code or "out_of_range"),g)
    -- The real SDK lets a usable spell reach the server before correcting a
    -- nominal-range or LOS refusal. Its approach option then permits movement.
    if options and options.approach then note("implicit_cast_approach",g) end
    return {ok=false,error={code=spec.refusal_code or "out_of_range"}}
   end
   return {ok=true}
  end,buff=function(id,g) return note("buff:"..id,g) end,
  approach=function(o) note("approach",o.unit);return spec.blocked and {ok=false,error={code="unreachable"}} or {ok=true} end}
 env.move={face=function() return {ok=true} end,stop=function() return {ok=true} end}
 env.combat={stop=function() return note("stop") end,attack=function(g) return note("attack",g) end}
 env.pet={info=function() return nil end,react=function() end,attack=function() end}
 local fn,err=loadstring(source);assert(fn,err);setfenv(fn,env);fn()
 if spec.class=="warrior" then
  assert(find(actions,"cast:Taunt","far"),"ranged rescue was blocked by melee readiness")
  if spec.blocked then assert(find(actions,"cast:Taunt","far")<find(actions,"approach"),"taunt happened after blocked approach") end
  if spec.stale or spec.hold then assert(not find(actions,"approach"),"melee left the pull area") end
 elseif spec.class=="mage" then
  assert(find(actions,"cast:Frostbolt"),"mage stopped single-target damage")
  assert(not find(actions,"area:Blizzard"),"prison Blizzard pulled adjacent packs")
 elseif spec.class=="rogue" then
  assert(find(actions,"cast:Eviscerate"),"rogue stopped focused damage")
  assert(not find(actions,"cast:Killing Spree") and not find(actions,"cast:Blade Flurry"),"prison rogue used spreading attacks")
 elseif spec.class=="paladin" then
  assert(find(actions,"buff:Seal of Righteousness"),"prison seal still cleaves")
  assert(not find(actions,"cast:Consecration") and not find(actions,"cast:Divine Storm"),"prison paladin used spreading attacks")
  if spec.critical then assert(find(actions,"cast:Holy Light","healer"),"critical healer support waited for melee")
  elseif spec.clear_target then assert(find(actions,"cast:Judgement of Light","far") and not find(actions,"cast:Exorcism"),"cleared target was cast on again")
  elseif spec.hold then assert(find(actions,"cast:Exorcism","far") and not find(actions,"approach"),"paladin chased a ranged target")
  else assert(find(actions,"cast:Judgement of Light"),"paladin stopped focused damage") end
 elseif spec.class=="priest" then
  if spec.tank_critical then assert(find(actions,"cast:Flash Heal","tank"),"critical tank healing was skipped")
  else assert(find(actions,"cast:Smite","far") and not find(actions,"approach"),"healthy ranged support stalled or chased") end
 end
 if spec.conservative==false then
  assert(find(actions,"implicit_cast_approach"),"ordinary cast correction positive control was not exercised")
 else
  assert(not find(actions,"implicit_cast_approach"),"prison spell helper moved after a native refusal")
 end
 return #actions
end
local cases={
 {name="taunt before blocked approach",class="warrior",blocked=true},
 {name="taunt while holding ranged focus",class="warrior",hold=true,far_focus=true},
 {name="fresh actor leash rejects stale distant melee target",class="warrior",stale=true,far_focus=true},
 {name="single-target frost damage",class="mage"},
 {name="rogue avoids spreading attacks",class="rogue"},
 {name="paladin single-target seal and attacks",class="paladin"},
 {name="paladin heals critical healer while melee is held",class="paladin",hold=true,far_focus=true,critical=true},
 {name="paladin uses a ranged attack without chasing",class="paladin",hold=true,far_focus=true},
 {name="healthy priest assists remaining distant caster",class="priest",hold=true,far_focus=true},
 {name="native nominal-range refusal cannot move paladin",class="paladin",hold=true,far_focus=true,nominal_only=true,native_refusal="Judgement of Light"},
 {name="native line-of-sight refusal cannot move mage",class="mage",native_refusal="Frostbolt",refusal_code="line_of_sight"},
 {name="native healing refusal cannot move priest",class="priest",tank_critical=true,native_refusal="Flash Heal",refusal_code="line_of_sight"},
 {name="ordinary cast corrections remain available outside prison",class="warrior",conservative=false,native_refusal="Shield Slam"},
 {name="target cleared between paladin casts cannot reach unit lookup",class="paladin",hold=true,far_focus=true,nominal_only=true,native_refusal="Judgement of Light",clear_target=true}
}
local passed=0
for _,spec in ipairs(cases) do
 local ok,result=pcall(run,spec)
 reports[#reports+1]={name=spec.name,passed=ok,result=result}
 if ok then passed=passed+1 end
end
return {passed=passed,total=#cases,cases=reports,all_passed=passed==#cases}
'''


if __name__=='__main__':
    parser=argparse.ArgumentParser();mode=parser.add_mutually_exclusive_group();mode.add_argument('--live',action='store_true');mode.add_argument('--offline',action='store_true');args=parser.parse_args()
    source=gate_source();path=m.HERE/'prison-live-gate.lua';path.write_text(source,encoding='utf-8')
    if args.offline:
        sys.path.insert(0,str(m.HERE/'.test-deps'))
        from lupa.lua51 import LuaRuntime
        def convert(value):
            if hasattr(value,'items'):
                values=dict(value.items())
                if values and all(isinstance(k,int) for k in values) and set(values)==set(range(1,len(values)+1)):
                    return [convert(values[i]) for i in range(1,len(values)+1)]
                return {k:convert(v) for k,v in values.items()}
            return value
        result=convert(LuaRuntime(unpack_returned_tuples=True).execute(source))
        report={'at':datetime.now(timezone.utc).isoformat(),'environment':'Private Lupa Lua5.1; mocked APIs only; no game client or native actor execution','party_source_sha256':hashlib.sha256((m.HERE/'party.lua').read_bytes()).hexdigest(),'result':result}
        m.lab.write_json(m.HERE/'prison-offline-lua-report.json',report);print(json.dumps(result,indent=2))
        assert result['all_passed'] and result['passed']==CASE_COUNT
    elif not args.live:
        print('Prepared'+str(CASE_COUNT)+'mocked controller cases; native pinned-engine execution remains pending')
    else:
        m.lab.select_instance(m.INSTANCE);d=m.Dungeon();record=m.owner_state(d)
        assert not record['supervisor_active']
        before=d.each(lambda n:d.lua(n,'return {owner=diremaul_owner,alive=me.alive(),combat=me.in_combat()}'))
        assert all(a['owner']==record['owner'] and a['alive'] and not a['combat'] for a in before.values())
        result=d.lua(d.names[0],source)
        report={'at':datetime.now(timezone.utc).isoformat(),'party_source_sha256':hashlib.sha256((m.HERE/'party.lua').read_bytes()).hexdigest(),'gate_source_sha256':hashlib.sha256(source.encode()).hexdigest(),'private_sdk':m.lab.read_json(m.HERE/'private-client.json'),'result':result,'isolated_mock_environment':True}
        m.lab.write_json(m.HERE/'prison-live-gate-report.json',report)
        print(json.dumps(result,indent=2))
        assert result['all_passed'] and result['passed']==CASE_COUNT

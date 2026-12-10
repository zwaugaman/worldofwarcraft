-- Appended to the existing healer fixture; no native APIs or runtime sessions.
class="druid";me_guid="druid";clock=0;deadline=600000
c.stationary=true;c.role="Healer";c.arena_center={x=3273.376709,y=-3475.876709}
phase_cycle=3;swarm=false;s.locust={cycles=3,complete=true,active=false,boss_known=true}
s.spellbook={};s.failures={};s.blocked={};s.boss_missing=false;s.cast_step={}
refused={};successful={};server_range={};post_calls={};native_heals={};floor_calls=0
simulated_walks=0;check_calls=0;boundary_calls=0;boundary_step=0
position={map=533,x=3272.5,y=-3442.7,z=287.1}
friends.tank={guid="tank",alive=true,health=50,max_health=100,x=3273.376709,y=-3475.876709,z=287.1}
boss={guid="boss",alive=true,target="tank",x=3279.8,y=-3475.9,z=287.1}
spell_ids.Rejuvenation=48441;spell_ids.Regrowth=48443;spell_ids.Lifebloom=48451
spell_ids.Renew=48068;spell_ids["Holy Shock"]=48825
function lowest_friend() return friends.tank end
function pack_warning() return false end
function await() error("unexpected raw request await in stationary heal test") end
local original_unit=unit
function unit(guid)
 if guid==c.boss then
  if missing_boss then return nil end
  if boss then boss.distance=math.sqrt((boss.x-position.x)^2+(boss.y-position.y)^2+(boss.z-position.z)^2) end
  return boss
 end
 return original_unit(guid)
end
me.position=function() return position end
me.moving=function() return moving end
moving=false
world.ground_z=function(x,y,z)
 floor_calls=floor_calls+1
 if floor_hook then floor_hook(floor_calls) end
 if bad_floor then return nil end
 return floor_value or c.floor_z
end
spells.find=function(name)
 if not missing[name] and spell_ids[name] then return {id=spell_ids[name],cast_ms=0,rank="native-fixture"} end
end
spells.check=function(id,guid)
 check_calls=check_calls+1
 if check_hook then check_hook(check_calls,id,guid) end
 local target=guid=="tank" and friends.tank or friends[guid]
 local d=target and math.sqrt((target.x-position.x)^2+(target.y-position.y)^2+(target.z-position.z)^2) or 0
 if in_base and flip_in_base then readiness_reason="out_of_range" end
 local value={usable=not readiness_reason,target_valid=not invalid_target,in_sight=not unknown_sight,
  cooldown_ms=reported_cooldown or 0,range_yards=range_value or 40,
  distance_yards=distance_value or d,reason=readiness_reason,nominal_range_exceeded=nominal_exceeded}
 if unknown_range then value.range_yards=nil end
 if unknown_distance then value.distance_yards=nil end
 if unknown_cooldown then value.cooldown_ms=nil end
 if unknown_usable then value.usable=nil end
 if unknown_target then value.target_valid=nil end
 if unknown_los then value.in_sight=nil end
 return value
end
units.has_aura=function(guid,id)
 if aura_unknown then return nil end
 return (guid==c.boss and id==28785 and boss_locust) or (guid==me_guid and id==28786 and own_locust) or false
end
function cast_boundary(stage,name,guid)
 boundary_calls=boundary_calls+1;clock=clock+boundary_step
 if boundary_hook then boundary_hook(stage,name,guid,boundary_calls,in_base) end
 if clock>=deadline then return false end
 s.cast_step={stage=stage,name=name,target=guid,started_ms=clock}
 return true
end
act.cast=function(id,guid,options)
 local q={spell=id,target=guid,approach=options.approach,max_time_s=options.max_time_s,at_ms=clock}
 post_calls[#post_calls+1]=q
 local check=spells.check(id,guid)
 local code=readiness_reason or native_error
 if code then
  if options.approach==true and (code=="out_of_range" or code=="line_of_sight") then simulated_walks=simulated_walks+1 end
  return {ok=false,op="act.cast",error={code=code,message="synthetic native refusal"},data={attempts=1,check=check}}
 end
 if native_pending then return {pending=true,op="act.cast",data={attempts=1,check=check}} end
 heals=heals+1;native_heals[#native_heals+1]=q
 return {ok=true,op="act.cast",data={attempts=1,check=check,action={spell=id}}}
end
act.approach=function() error("no direct movement is authorized by stationary cast eligibility") end

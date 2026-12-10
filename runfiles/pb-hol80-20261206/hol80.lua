local c=hol80_config
hol80_state={phase="starting",errors={},actions=0}
local s=hol80_state
local moving,key,last_food,last_shout=nil,nil,0,0
local function note(op,r)
 s.last={op=op,result=r,at=now()}
 if r and r.ok then s.actions=s.actions+1 elseif #s.errors<100 then s.errors[#s.errors+1]=s.last end
 return r and r.ok
end
local function req(op,r,t) return note(op,await(r,t or 3)) end
local function cast(name,guid)
 local p=spells.find(name)
 if p and spells.check(p.id,guid).usable then return req(name,spells.cast(p.id,guid),3) end
 return false
end
local function halt()
 if moving then req("stop_movement",move.stop(),2);moving=nil;key=nil end
end
local function walk(p)
 local pos=me.position()
 local d=math.sqrt((p.x-pos.x)^2+(p.y-pos.y)^2+(p.z-pos.z)^2)
 if d<3 then halt();s.arrived=true;return end
 s.arrived=false
 local k=string.format("%.2f/%.2f/%.2f",p.x,p.y,p.z)
 if key~=k then halt();moving=move.to(p.x,p.y,p.z);key=k;s.move=moving end
 if moving then
  local r=result(moving.id)
  if r and not r.pending then
   if not r.ok then s.movement_error=r;s.phase="movement_refused" end
   moving=nil;key=nil
  end
 end
end
task.spawn("hol80_tank",function()
 while now()<c.deadline_ms do
  if not me.alive() then
   s.phase="awaiting_resurrection";req("accept_res",death.accept_res(),2);wait(1)
  else
   local hp=me.health();local frac=hp.current/math.max(1,hp.max)
   if me.in_combat() then
    if frac<.45 then cast("Last Stand",me.guid()) end
    if frac<.3 then cast("Shield Wall",me.guid());cast("Enraged Regeneration",me.guid()) end
    if frac<.45 and items.count(33447)>0 and items.cooldown(33447)==0 then req("runic_healing",items.use(33447),3) end
    cast("Shield Block",me.guid())
   end
   local threats=units.threats()
   if c.march and c.point then
    s.phase="marching"
    if not s.march_defense then cast("Shield Wall",me.guid());s.march_defense=true end
    if #threats>0 then cast("Thunder Clap",me.guid());cast("Demoralizing Shout",me.guid()) end
    walk(c.point)
   else
    s.march_defense=nil
    local u=c.target and units.get(c.target) or nil
    if not u or not u.alive then u=threats[1] end
    if u and u.alive and (me.in_combat() or not c.hold) then
     s.phase="combat";s.target=u.guid
     for _,a in ipairs(threats) do if a.target and a.target~=me.guid() then cast("Taunt",a.guid);cast("Heroic Throw",a.guid);break end end
     req("attack",combat.attack(u.guid),2)
     if u.distance>4.7 then
      walk(u)
      cast("Heroic Throw",u.guid)
     else
      halt();local pos=me.position();req("face",move.turn(math.atan2(u.y-pos.y,u.x-pos.x)),2)
      if u.casting then cast("Shield Bash",u.guid) end
      if #threats>1 then cast("Thunder Clap",me.guid());cast("Shockwave",me.guid());cast("Demoralizing Shout",me.guid()) end
      if not cast("Revenge",u.guid) and not cast("Shield Slam",u.guid) then cast("Devastate",u.guid) end
      cast("Heroic Strike",u.guid)
     end
    elseif me.in_combat() then s.phase="defending";halt()
    elseif c.ending then break
    elseif c.point and c.ready and not c.hold then s.phase="walking";walk(c.point)
    else
     s.phase="holding";halt();req("stop_attack",combat.stop(),2)
     if hp.current<hp.max*.85 and now()-last_food>22000 and items.count(33454)>0 then req("food",items.use(33454),3);last_food=now() end
     if now()-last_shout>90000 and cast("Commanding Shout",me.guid()) then last_shout=now() end
    end
   end
  end
  wait(.15)
 end
 halt();req("final_attack_stop",combat.stop(),2);s.phase="done";s.done=true
end)
return true

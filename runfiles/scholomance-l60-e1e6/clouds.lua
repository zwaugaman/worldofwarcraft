-- React to native ghoul deaths and actual Cloud of Disease damage.
scholomance_cloud_state=scholomance_cloud_state or {moves=0}
scholomance_avoiding_cloud=false
if not scholomance_cloud_hook then
 scholomance_cloud_hook=true
 local function mark(guid)
  local u=guid and units.get(guid)
  if u then scholomance_cloud_state.center={x=u.x,y=u.y,z=u.z};scholomance_cloud_state.until_ms=now()+45000 end
 end
 events.on("party_kill",function(e) if e.data.victim and e.data.victim.entry==10495 then mark(e.data.victim.guid) end end)
 events.on("kill",function(e) if e.data.victim and e.data.victim.entry==10495 then mark(e.data.victim.guid) end end)
 events.on("damage",function(e) if e.data.spell==17742 and e.data.taken then mark(e.data.src and e.data.src.guid) end end)
end
function scholomance_cloud_safe(x,y,z)
 local s=scholomance_cloud_state
 if not s.center or now()>(s.until_ms or 0) then return true end
 return math.abs(z-s.center.z)>4 or (x-s.center.x)^2+(y-s.center.y)^2>=121
end
task.spawn("chat_cloud_avoidance",function()
 local owner=scholomance_owner
 while scholomance_owner==owner and now()<scholomance_config.end_at_ms do
  local p=me.position()
  if me.alive() and not scholomance_cloud_safe(p.x,p.y,p.z) then
   local c=scholomance_cloud_state.center
   local nearby=units.nearby(60)
   local moved=false
   for i=0,7 do
    local a=i*math.pi/4
    local x,y=c.x+14*math.cos(a),c.y+14*math.sin(a)
    local z=world.ground_z(x,y,p.z)
    local safe=z and math.abs(z-p.z)<3
    if safe then for _,u in ipairs(nearby) do
     if u.alive and u.attackable and u.reaction=="hostile" and not u.in_combat and math.abs(u.z-z)<4 and (u.x-x)^2+(u.y-y)^2<(u.aggro_radius or 18)^2 then safe=false;break end
    end end
    if safe then
     scholomance_avoiding_cloud=true
     local r=move.with_control{priority="urgent",max_s=8,fn=function()
      return act.go_to{x=x,y=y,z=z,map=p.map,tries=1,tolerance=2,vertical_tolerance=2}
     end}
     scholomance_avoiding_cloud=false
     scholomance_cloud_state.last={point={x=x,y=y,z=z},result=r,at_ms=now()}
     if r.ok then scholomance_cloud_state.moves=scholomance_cloud_state.moves+1;moved=true;break end
    end
   end
   if not moved then wait(.3) end
  end
  wait(.15)
 end
end)

-- Chat-owned Obsidian Sanctum policy. Every effect is a native SDK action.
sanctum_owner=sanctum_config.owner
sanctum_interrupting=false
sanctum_poll_hazards=nil
sanctum_warn_flame=nil
sanctum_flame_preempt=nil
sanctum_state={phase="ready",actions=0,failures={},attempts={},portals={},waves=0}
task.spawn("sanctum_driver",function()
 local c,s=sanctum_config,sanctum_state
 local class,guid=me.class(),me.guid()
 local failed,last,res_sent={}, {}, {}
 local auto_target,auto_request,pet_target,wave_y
 local res_cursor=events.seq()
 local contact_cursor=res_cursor
 local guardian_contacts={}
 local hazard_cursor=res_cursor
 local flame_hazards={}
 local fissure_hazards={}
 client.watch(0x0DD,false)
 client.watch(0x132,false)
 local watching_spells,watching_waves=false,false
 local packet_wave_until=0
 local function flame_warning(id,q,kind,expires)
  -- Keep completed areas fixed at their observed pose. A later cast from the
  -- same moving caster must not erase an older orb's still-live area.
  if kind=="confirmed" then
   for key,h in pairs(flame_hazards) do
    if h.caster==id and h.kind=="cast_warning" then flame_hazards[key]=nil
    elseif h.caster==id and h.kind==kind and now()-h.started_ms<2500
     and math.sqrt((h.x-q.x)^2+(h.y-q.y)^2+(h.z-q.z)^2)<3 then
     h.expires=math.max(h.expires,expires);return
    end
   end
  end
  local key=id..":"..kind..":"..tostring((s.flame_signal_revision or 0)+1)
  flame_hazards[key]={x=q.x,y=q.y,z=q.z,caster=id,kind=kind,started_ms=now(),expires=expires}
  s.flame_signal_revision=(s.flame_signal_revision or 0)+1
  if kind=="confirmed" then s.flame_warnings=(s.flame_warnings or 0)+1
  else s.flame_cast_warnings=(s.flame_cast_warnings or 0)+1 end
 end
 local function flame_unsafe(p,radius)
  if not p then return false end
  for _,h in pairs(flame_hazards) do
   if now()<=h.expires and math.sqrt((p.x-h.x)^2+(p.y-h.y)^2+(p.z-h.z)^2)<radius then return true end
  end
  return false
 end
 local function packet_waves()
  local function byte(hex,n) return tonumber(string.sub(hex,n*2-1,n*2),16) end
  local function u32(hex,n)
   local a,b,c,d=byte(hex,n),byte(hex,n+1),byte(hex,n+2),byte(hex,n+3)
   if d then return a+b*256+c*65536+d*16777216 end
  end
  local function packed(hex,n)
   local mask=byte(hex,n);if not mask then return nil end
   local bytes={0,0,0,0,0,0,0,0};n=n+1
   for i=0,7 do if math.floor(mask/2^i)%2==1 then
    local b=byte(hex,n);if not b then return nil end;bytes[i+1]=b;n=n+1
   end end
   return n,bytes
  end
  local function decimal(bytes)
   local digits={0}
   for i=8,1,-1 do
    local carry=bytes[i]
    for j=1,#digits do local v=digits[j]*256+carry;digits[j]=v%10;carry=math.floor(v/10) end
    while carry>0 do digits[#digits+1]=carry%10;carry=math.floor(carry/10) end
   end
   local result="";for i=#digits,1,-1 do result=result..digits[i] end;return result
  end
  local function float(hex,n)
   local a,b,d,e=byte(hex,n),byte(hex,n+1),byte(hex,n+2),byte(hex,n+3)
   if not e then return nil end
   local sign=e>=128 and -1 or 1;local exponent=(e%128)*2+math.floor(d/128)
   local mantissa=(d%128)*65536+b*256+a
   if exponent==0 then return sign*mantissa*2^-149 end
   if exponent==255 then return nil end
   return sign*(1+mantissa/8388608)*2^(exponent-127)
  end
  for _,p in ipairs(client.packets() or {}) do if p.opcode==0x132 and p.hex then
   local offset=packed(p.hex,1);local caster;if offset then offset,caster=packed(p.hex,offset) end
   local spell=offset and u32(p.hex,offset+1)
   local caster_entry=caster and (caster[4]+caster[5]*256+caster[6]*65536)
   if spell==57494 and caster_entry==30616 then
    -- Native SummonLavaWaves emits this visual before starting movement3.6s
    -- later. It establishes a staging warning, never the unknown wave side.
    if not s.wave_ready_ms or now()-s.wave_ready_ms>12000 then
     s.wave_ready_ms=now();s.wave_ready_until=now()+6000
     s.visual_wave_warnings=(s.visual_wave_warnings or 0)+1
     s.wave_signal_revision=(s.wave_signal_revision or 0)+1;s.wave_signal_mode="visual"
     s.last_wave_visual={hex=p.hex,caster=decimal(caster),at_ms=now(),packet_wall_ms=p.time_ms}
    end
   end
   if (spell==57752 or spell==57753) and caster then
    local id=decimal(caster);local u=units.observe(id)
    if u and u.position then
     local q=u.position;flame_warning(id,q,"confirmed",now()+26000)
     s.last_orb_packet={spell=spell,hex=p.hex,position=q,at_ms=now()}
    end
   end
   if spell==57579 or spell==59127 then
    local n=byte(p.hex,offset+13);local cursor=offset+14;local hit
    if n and n<50 then
     for i=1,n do local bytes={};for j=1,8 do bytes[j]=byte(p.hex,cursor+j-1) end
      if bytes[8] then local id=decimal(bytes);local u=units.observe(id);if u and u.position then hit=u.position end end
      cursor=cursor+8
     end
     local misses=byte(p.hex,cursor);cursor=cursor+1
     if misses and misses<50 then
      for i=1,misses do local reason=byte(p.hex,cursor+8);cursor=cursor+9+(reason==11 and 1 or 0) end
      local mask=u32(p.hex,cursor);cursor=cursor+4
      if mask then
       if math.floor(mask/2)%2==1 then
        local next,bytes=packed(p.hex,cursor)
        if next then local u=units.observe(decimal(bytes));if u and u.position then hit=u.position end;cursor=next else mask=nil end
       end
       if mask and math.floor(mask/16)%2==1 then cursor=packed(p.hex,cursor) or cursor end
       if mask and math.floor(mask/32)%2==1 then local next=packed(p.hex,cursor);if next then cursor=next+12 else mask=nil end end
       if mask and math.floor(mask/64)%2==1 then
        local next=packed(p.hex,cursor)
        if next then local x,y,z=float(p.hex,next),float(p.hex,next+4),float(p.hex,next+8);if x and y and z then hit={x=x,y=y,z=z} end end
       end
      end
     end
     if hit then
      fissure_hazards[#fissure_hazards+1]={x=hit.x,y=hit.y,z=hit.z,expires=now()+6500}
      s.fissure_warnings=(s.fissure_warnings or 0)+1;s.last_fissure_packet={hex=p.hex,wall_ms=p.time_ms,position=hit}
     end
    end
   end
  elseif p.opcode==0x0DD and p.hex then
   local mask=byte(p.hex,1);local offset=2;local bytes={0,0,0,0,0,0,0,0}
   if mask then
    for i=0,7 do if math.floor(mask/2^i)%2==1 then bytes[i+1]=byte(p.hex,offset) or 0;offset=offset+1 end end
    local entry=bytes[4]+bytes[5]*256+bytes[6]*65536
    if entry==30616 then
     local x,y,z=float(p.hex,offset+1),float(p.hex,offset+5),float(p.hex,offset+9)
     if x and y and z and (math.abs(x-3211)<3 or math.abs(x-3286)<3) and y>470 and y<595 then
      local side=x<3250 and "left" or "right"
      if now()>=packet_wave_until or s.packet_wave_side~=side then
       s.wave_signal_revision=(s.wave_signal_revision or 0)+1;s.wave_signal_mode="movement"
      end
      if now()-(s.packet_wave_ms or 0)>1000 or s.packet_wave_side~=side then s.waves=s.waves+1 end
      s.packet_wave_ms=now();s.packet_wave_side=side;s.packet_wave={x=x,y=y,z=z,packet_wall_ms=p.time_ms,entry=entry}
      packet_wave_until=now()+10500;wave_y=side=="left" and 556 or 532
     end
    end
   end
  end end
 end
 sanctum_poll_hazards=packet_waves
 sanctum_warn_flame=function(d)
  -- A cast warning justifies precautionary movement, without claiming that an
  -- orb exists or that an accepted interrupt actually prevented the summon.
  local id=d and d.unit and d.unit.guid
  local u=id and units.observe(id)
  if d and d.spell==57753 and u and u.entry==30681 and u.position then
   flame_warning(id,u.position,"cast_warning",now()+(d.cast_ms or 3000)+1000)
   s.last_flame_cast_warning={caster=id,position=u.position,at_ms=now(),cast_ms=d.cast_ms}
  end
 end
 sanctum_flame_preempt=function()
  local moving_to=s.phase=="conjure_area_escape" and s.flame_escape and s.flame_escape.destination
  local at=me.position()
  return flame_unsafe(at,25),moving_to and flame_unsafe(moving_to,25) or false,
   me.moving() and s.phase~="conjure_area_escape" and flame_unsafe(at,50)
 end
 local function record(op,r)
  s.last_operation=op;s.last_result=r;s.last_action_ms=now()
  s.attempts[#s.attempts+1]={at_ms=now(),op=op,result=r}
  if #s.attempts>80 then table.remove(s.attempts,1) end
  if r.ok then s.actions=s.actions+1 else local k=op..":"..((r.error or {}).code or "unknown");s.failures[k]=(s.failures[k] or 0)+1 end
  return r.ok
 end
 local function observed(id)
  local u=id and units.observe(id)
  if not u or not u.position or not u.health or not u.max_health or not u.distance then return nil end
  u.x,u.y,u.z=u.position.x,u.position.y,u.position.z;u.alive=u.health>0
  return u
 end
 local function guardian_has_contact(target)
  for _,e in ipairs(events.query{since=contact_cursor,types={"damage"},last=80}) do
   contact_cursor=math.max(contact_cursor,e.seq)
   local d=e.data
   if d and d.taken and d.src and d.src.entry==30453 and d.dst and d.dst.guid==guid and (not d.spell or d.spell==0) then
    -- A server melee swing, including a parry/miss, establishes native reach.
    -- Center-distance thresholds can otherwise keep a large creature's tank
    -- waiting while that creature is already attacking it.
    guardian_contacts[d.src.guid]={guid=d.src.guid,event_seq=e.seq,observed_ms=now(),outcome=d.outcome,amount=d.amount}
   end
  end
  local contact=guardian_contacts[target.guid]
  if contact and now()-contact.observed_ms<=10000 then s.guardian_contact=contact;return true end
  return false
 end
 local function aura(id,name,mine)
  for _,a in ipairs(units.auras(id) or {}) do if a.name==name and (not mine or a.mine) then return a end end
 end
 local function cast(name,target,approach)
  if failed[name] and now()-failed[name]<1000 then return false,false end
  wait(.03)
  local sp=spells.find(name);if not sp then return false,false end
  local check=spells.check(sp.id,target)
  if not check.usable and check.reason~="unit_not_infront" and check.reason~="out_of_range" and check.reason~="line_of_sight" then return false,false end
  local budget=math.min(60,math.max(7,(sp.cast_ms or 0)/1000+5))
  local enemy=target and units.observe(target)
  local r=act.cast(sp.id,target,{approach=approach~=false and not s.spirit_of_redemption and not s.fissure_active and not s.flame_active and not (enemy and enemy.entry==30681),max_move_yards=15,max_time_s=budget})
  local ok=record(name,r)
  if ok then last[name]=now() else failed[name]=now() end
  return ok,true
 end
 local function refresh(name,target,seconds)
  local a=aura(target,name,true)
  if not a or (a.seconds_left and a.seconds_left<seconds) then return cast(name,target) end
  return false
 end
 local function go(p,op)
  if not p then return false end
  local at=me.position();if math.sqrt((at.x-p.x)^2+(at.y-p.y)^2)<2.5 and math.abs(at.z-p.z)<3 then return true end
  s.phase=op or "moving"
  local r=act.go_to{x=p.x,y=p.y,z=p.z,map=615,tries=1,tolerance=2.5,vertical_tolerance=3}
  local current=me.position()
  s.arrival={requested=p,actual=current,horizontal=math.sqrt((current.x-p.x)^2+(current.y-p.y)^2),vertical=math.abs(current.z-p.z)}
  if r.ok and (s.arrival.horizontal>2.5 or s.arrival.vertical>3) then
   r=act.fail("arrival","position_unconfirmed","movement acknowledgement did not establish arrival")
  end
  return record(op or "move",r)
 end
 local function pet_attack(target)
  local p=pet.info();if not p then return end
  if pet_target~=target then
   if p.react~="passive" then record("pet_passive",await(pet.react("passive"),2)) end
   for _,sp in ipairs(p.spells or {}) do
    if sp.name=="Growl" then pet.autocast(sp.id,false)
    elseif sp.name=="Bite" or sp.name=="Claw" or sp.name=="Shadow Bite" or sp.name=="Waterbolt" or sp.name=="Spell Lock" then pet.autocast(sp.id,true) end
   end
   combat.pet_attack(target);pet_target=target
  end
 end
 local function entrance_unstick()
  local p=me.position()
  if s.entrance_jump or me.in_combat() or p.map~=615 or math.abs(p.x-3228.59)>2.5 or p.y<384 or p.y>388 or p.z<61.5 or p.z>64 then return false end
  -- A verified short disconnected edge under the entrance platform. One
  -- ordinary forward jump reaches the supported ramp; do not retry blindly.
  local e={before=p,started_ms=now()};s.entrance_jump=e
  local request=move.to(3228.59,387.1,62.8);e.request_id=request.id
  local deadline=now()+2000
  while not me.moving() and now()<deadline do wait(.01) end
  e.was_moving=me.moving()
  if e.was_moving then e.jump=await(move.jump(),8);wait(2) end
  e.walk_outcome=result(request.id);e.landed=me.position()
  e.left_edge=e.landed.map==615 and e.landed.y>390 and math.abs(e.landed.z-62.3)<3
  s.phase="entrance_jump_settled"
  return true
 end
 local function flame_orb_escape()
  -- Cast warnings and confirmed areas have separate lifetimes and evidence.
  local at=me.position()
  s.flame_active=false
  for id,h in pairs(flame_hazards) do
   if now()>h.expires then flame_hazards[id]=nil
   elseif math.sqrt((at.x-h.x)^2+(at.y-h.y)^2+(at.z-h.z)^2)<25 then
    s.flame_active=true
    local dx,dy=at.x-h.x,at.y-h.y
    local length=math.sqrt(dx*dx+dy*dy)
    if length<1 then local a=c.retreat_point or at;dx,dy=a.x-h.x,a.y-h.y;length=math.sqrt(dx*dx+dy*dy) end
    if length<1 then dx,dy,length=1,0,1 end
    local audit={hazard=h,at_ms=now(),origin=at,candidates={}}
    local ux,uy=dx/length,dy/length
    for _,angle in ipairs({0,math.pi/6,-math.pi/6,math.pi/3,-math.pi/3,math.pi/2,-math.pi/2,math.pi}) do
     -- The accepted arrival may differ by2.5yd horizontally and3vertically.
     -- A29yd clearance at the requested point retains25yd after that error.
     local x=h.x+(ux*math.cos(angle)-uy*math.sin(angle))*30
     local y=h.y+(ux*math.sin(angle)+uy*math.cos(angle))*30
     local z=world.ground_z(x,y,at.z)
     local p=z and {x=x,y=y,z=z} or nil
     local reason=not z and "unknown_floor" or math.abs(z-at.z)>=5 and "different_floor" or y<394 and "entrance_edge" or flame_unsafe(p,29) and "overlapping_area" or nil
     audit.candidates[#audit.candidates+1]={x=x,y=y,z=z,reason=reason}
     if not reason then
      audit.destination=p;s.flame_escape=audit;s.last_flame_hazard=h
      if me.casting() then await(spells.stop_casting(),2) end
      s.flame_escapes=(s.flame_escapes or 0)+1
      local ok=go(p,"conjure_area_escape")
      audit.arrival=s.arrival;audit.result=s.last_result
      audit.safe_arrival=ok and not flame_unsafe(me.position(),25)
      if audit.safe_arrival then s.flame_arrivals=(s.flame_arrivals or 0)+1 end
      return ok
     end
    end
    audit.reason="no_verified_escape_point";s.flame_escape=audit
   elseif math.sqrt((at.x-h.x)^2+(at.y-h.y)^2+(at.z-h.z)^2)<50 then s.flame_active=true
   end
  end
  return false
 end
 local function lowest()
  local selected=guid;if s.spirit_of_redemption then selected=nil end
  local fraction,priority=s.spirit_of_redemption and 1 or act.hp(),s.spirit_of_redemption and 1 or act.hp()
  for _,m in ipairs((group.info() or {}).members or {}) do
   local u=observed(m.guid)
   if m.alive and m.in_range and u and u.alive and u.distance<42 and m.health.max>0 and not units.has_aura(m.guid,27827) and units.has_aura(m.guid,57620)==(s.shifted or false) then
    local f=m.health.current/m.health.max
    local score=f-(m.guid==c.main_guid and .08 or 0)
    if score<priority then selected,fraction,priority=m.guid,f,score end
   end
  end
  return selected,fraction
 end
 local curse_attempted={}
 local function remove_guardian_curse()
  if (class~="mage" and class~="druid") or s.shifted or now()-(s.curse_check_ms or -1000)<1000 then return false end
  s.curse_check_ms=now()
  if class=="druid" then
   local primary=observed(c.curse_primary_guid)
   if primary and primary.alive and primary.distance<35 and not units.has_aura(primary.guid,57620) and not units.has_aura(primary.guid,57728) then return false end
   local _,fraction=lowest();if fraction<.45 then return false end
  end
  local candidates,seen={{guid=guid,distance=0,alive=true,in_range=true}},{[guid]=true}
  for _,m in ipairs((group.info() or {}).members or {}) do
   if not seen[m.guid] then candidates[#candidates+1]=m;seen[m.guid]=true end
  end
  for _,m in ipairs(candidates) do
   local u=m.guid==guid and m or observed(m.guid)
   if m.alive and m.in_range and u and u.alive and u.distance<35 and not units.has_aura(m.guid,57620) then
    for _,a in ipairs(units.auras(m.guid) or {}) do
     -- This exact native curse can heal an enemy on attacks. Do not treat
     -- unrelated encounter auras as safely removable merely by their name.
     if a.spell==58948 and a.harmful and a.dispel=="curse" and now()-(curse_attempted[m.guid] or -3000)>=3000 then
      local ok,attempted=cast("Remove Curse",m.guid,false)
      if attempted then
       curse_attempted[m.guid]=now();s.phase="removing_guardian_curse"
       s.curse_requests=s.curse_requests or {};s.curse_requests[#s.curse_requests+1]={target=m.guid,observed_aura=a,at_ms=now(),result=s.last_result}
       if #s.curse_requests>30 then table.remove(s.curse_requests,1) end
       return true
      end
     end
    end
   end
  end
  return false
 end
 local function maintain_buffs()
  if me.in_combat() or act.mana()<.65 or now()-(s.last_buff_check or 0)<8000 then return false end
  s.last_buff_check=now();s.phase="buffing"
  if class=="warrior" then return refresh("Defensive Stance",guid,10)
  elseif class=="priest" then
   if not aura(guid,"Inner Fire") then return cast("Inner Fire",guid) end
   if not aura(guid,"Prayer of Shadow Protection") and not aura(guid,"Shadow Protection") then return cast("Prayer of Shadow Protection",guid) end
   for _,m in ipairs((group.info() or {}).members or {}) do
    if m.alive and m.in_range and not aura(m.guid,"Prayer of Fortitude") and not aura(m.guid,"Power Word: Fortitude") then return cast("Prayer of Fortitude",m.guid) end
   end
  elseif class=="mage" then
   if not aura(guid,"Ice Armor") then return cast("Ice Armor",guid) end
   for _,m in ipairs((group.info() or {}).members or {}) do
    if m.alive and m.in_range and not aura(m.guid,"Arcane Brilliance") and not aura(m.guid,"Arcane Intellect") then return cast("Arcane Brilliance",m.guid) end
   end
  elseif class=="druid" then
   if not aura(guid,"Tree of Life") then return cast("Tree of Life",guid) end
   for _,m in ipairs((group.info() or {}).members or {}) do
    if m.alive and m.in_range and not aura(m.guid,"Gift of the Wild") and not aura(m.guid,"Mark of the Wild") then return cast("Gift of the Wild",m.guid) end
   end
  elseif class=="paladin" then
   local own=c.role=="Tank" and {"Righteous Fury","Devotion Aura","Seal of Vengeance"} or {"Fire Resistance Aura","Seal of Wisdom"}
   for _,name in ipairs(own) do if not aura(guid,name) then return cast(name,guid) end end
   for _,m in ipairs((group.info() or {}).members or {}) do if m.alive and m.in_range then
    local name=c.role=="Healer" and "Blessing of Kings" or c.roles[m.guid]=="Tank" and "Blessing of Sanctuary" or (m.class=="rogue" or m.class=="hunter" or m.class=="warrior") and "Blessing of Might" or "Blessing of Wisdom"
    local a=aura(m.guid,name,true);if not a or (a.seconds_left or 999)<30 then return cast(name,m.guid) end
   end end
  end
  return false
 end
 local function formation(boss)
  if not boss or not boss.alive or not c.roles[boss.target] or s.shifted or s.portal_waiting or s.wave_active or s.fissure_active or s.flame_active then return false end
  if c.role=="Healer" then local _,fraction=lowest();if fraction<.90 then return false end end
  if now()-(s.formation_check_ms or -8000)<8000 then return false end
  s.formation_check_ms=now()
  local p
  if c.main then
   if boss.entry==28860 then p={x=3246,y=(wave_y or 556)-6,z=58.6}
   else
    if s.anchor_boss~=boss.guid then s.anchor_boss=boss.guid;s.tank_anchor={x=boss.x-10,y=boss.y,z=boss.z} end
    p=s.tank_anchor
   end
  else
   local main=observed(c.main_guid)
   if not main then return false end
   local dx,dy=main.x-boss.x,main.y-boss.y;local length=math.sqrt(dx*dx+dy*dy)
   if length<1 then dx,dy,length=-1,0,1 end
   local melee=c.role=="Tank" or class=="rogue"
   local radius=melee and 4 or 18
   p={x=boss.x-dy/length*radius,y=boss.y+dx/length*radius,z=boss.z}
  end
  local floor=world.ground_z(p.x,p.y,p.z)
  if not floor or math.abs(floor-boss.z)>6 then return false end
  p.z=floor
  for _,u in ipairs(units.scan(45) or {}) do
   if u.entry==30641 and u.position and math.sqrt((u.position.x-p.x)^2+(u.position.y-p.y)^2)<11 then return false end
  end
  local at=me.position();local gap=math.sqrt((at.x-p.x)^2+(at.y-p.y)^2)
  if gap>(c.main and 3 or 6) or math.abs(at.z-p.z)>3 then return go(p,c.main and "tank_position" or "dragon_flank") end
  return false
 end
 local function fissure()
  local at=me.position()
  s.fissure_active=false
  for i=#fissure_hazards,1,-1 do
   local h=fissure_hazards[i]
   if now()>h.expires then table.remove(fissure_hazards,i)
   elseif math.sqrt((at.x-h.x)^2+(at.y-h.y)^2+(at.z-h.z)^2)<30 then
    s.fissure_active=true
    local dx,dy=at.x-h.x,at.y-h.y;local length=math.sqrt(dx*dx+dy*dy)
    if length<6 then
     if length<1 then local b=c.boss and units.observe(c.boss);local q=b and b.position
      dx,dy=q and at.x-q.x or 1,q and at.y-q.y or 0;length=math.sqrt(dx*dx+dy*dy)
     end
     if length<1 then dx,dy,length=1,0,1 end
     local x,y=h.x+dx/length*8,h.y+dy/length*8
     local z=world.ground_z(x,y,at.z)
     if z and math.abs(z-at.z)<5 then
      if me.casting() then await(spells.stop_casting(),2) end
      s.fissure_avoids=(s.fissure_avoids or 0)+1
      return go({x=x,y=y,z=z},"fissure_packet_escape")
     end
    end
   end
  end
  for _,u in ipairs(units.scan(25) or {}) do if (u.entry==30641 or u.entry==30702) and u.position and u.distance and u.distance<(u.entry==30702 and 18 or 10) then
   local dx,dy=at.x-u.position.x,at.y-u.position.y;local length=math.sqrt(dx*dx+dy*dy)
   if length<1 then dx,dy,length=1,0,1 end
   for _,turn in ipairs({0,.7,-.7,1.5,-1.5}) do
    local walk=u.entry==30702 and 22 or 12
    local x=at.x+(dx*math.cos(turn)-dy*math.sin(turn))/length*walk
    local y=at.y+(dx*math.sin(turn)+dy*math.cos(turn))/length*walk
    local z=world.ground_z(x,y,at.z)
    if z and math.abs(z-at.z)<3 and y>=400 then
     if me.casting() then await(spells.stop_casting(),2) end
     s.fissure_avoids=(s.fissure_avoids or 0)+1
     s.last_hazard={entry=u.entry,guid=u.guid,at_ms=now()}
     return go({x=x,y=y,z=z},u.entry==30702 and "flame_orb_escape" or "fissure_escape")
    end
   end
  end end
  return false
 end
 local function spread(target)
  if not target or target.entry~=30453 or not target.alive or not c.roles[target.target] or target.distance>=20
   or c.role=="Tank" or class=="warrior" or class=="rogue" or s.shifted or s.portal_waiting or s.wave_active or s.fissure_active or s.flame_active then return false end
  if c.role=="Healer" then local _,fraction=lowest();if fraction<.60 then return false end end
  local at=me.position();local dx,dy=at.x-target.x,at.y-target.y;local length=math.sqrt(dx*dx+dy*dy)
  if length<1 then local safe=c.retreat_point or at;dx,dy=safe.x-target.x,safe.y-target.y;length=math.sqrt(dx*dx+dy*dy) end
  if length<1 then dx,dy,length=0,-1,1 end
  local p={x=target.x+dx/length*22,y=target.y+dy/length*22}
  p.z=world.ground_z(p.x,p.y,at.z)
  if not p.z or math.abs(p.z-at.z)>5 or p.y<394 then return false end
  s.guardian_spacing={target=target.guid,observed_distance=target.distance,destination=p,at_ms=now(),source_radius=15}
  return go(p,"guardian_ranged_spacing")
 end
 local function portal(boss)
  for _,entry in ipairs(s.portals) do
   if entry.request_id and not entry.result then local terminal=result(entry.request_id)
    if terminal and terminal.ok~=nil then entry.result=terminal;entry.terminal_observed_ms=now();record("portal_use_terminal",terminal) end
   end
  end
  local was_shifted=s.shifted
  local shifted=units.has_aura(guid,57620)
  s.shifted=shifted
  if was_shifted and not shifted then s.portal_completed_guid=s.portal_entering_guid end
  if shifted then
   s.portal_ready=nil;s.portal_waiting=false
   s.phase="twilight_combat"
   local helper
   for _,raw in ipairs(units.scan(65) or {}) do
    if (raw.entry==30688 or raw.entry==30858) and raw.health and raw.health>0 then helper=observed(raw.guid);break end
   end
   if helper then s.portal_target=helper.guid;return helper end
   s.portal_target=nil
   if now()-(s.portal_entered_ms or now())>20000 then
    local exit=objects.find(193989,70)
    if exit and now()-(s.exit_attempt or 0)>15000 then
     s.exit_attempt=now();go({x=exit.x,y=exit.y,z=exit.z},"portal_exit_approach");record("portal_exit",await(objects.use(exit.guid),10))
    end
   end
   return false
  end
  s.portal_target=nil
  if not c.portal_team or not boss or not boss.alive or (boss.entry~=30449 and boss.entry~=30451) then s.portal_ready=nil;s.portal_waiting=false;return nil end
  local o=objects.find(193988,75)
  if not o then s.portal_ready=nil;s.portal_waiting=false;return nil end
  if s.portal_used_guid==o.guid and s.portal_completed_guid==o.guid then
   -- A completed trip does not reserve the actor while the old object remains
   -- visible. Resume boss duties; only a distinct portal starts a new trip.
   s.portal_ready=nil;s.portal_waiting=false;s.portal_return_policy="resume_boss_after_observed_phase_exit"
   return nil
  end
  s.portal_waiting=true
  if not go({x=o.x,y=o.y,z=o.z},"portal_approach") then s.portal_ready=nil;return false end
  s.portal_ready={guid=o.guid,position={x=o.x,y=o.y,z=o.z},at_ms=now()};s.phase="portal_ready_wait"
  combat.stop()
  if pet_target then record("portal_pet_follow",await(pet.follow(),2));pet_target=nil end
  if c.portal_release_guid~=o.guid or (not c.portal_lead and c.portal_support_release_guid~=o.guid) then return false end
  if s.portal_used_guid==o.guid then return false end
  s.portal_used_guid=o.guid;s.portal_entering_guid=o.guid;s.phase="entering_twilight"
  local request=objects.use(o.guid)
  local entry={object_guid=o.guid,request_id=request.id,at_ms=now(),initial_request=request,shift_observed=false};s.portals[#s.portals+1]=entry
  local deadline=now()+10000
  repeat
   entry.shift_observed=units.has_aura(guid,57620)
   entry.result=request.ok~=nil and request or result(request.id)
   if entry.shift_observed or not me.alive() then break end
   wait(.05)
  until now()>=deadline
  entry.effect_observed_ms=now();s.shifted=entry.shift_observed
  if entry.result then record("portal_use_terminal",entry.result) end
  if entry.shift_observed then s.portal_entered_ms=now() end
  return false
 end
 local function wave(boss)
  packet_waves()
  if not boss or boss.entry~=28860 or not me.in_combat() then return false end
  if now()>=packet_wave_until and now()<(s.wave_ready_until or 0) then
   -- Stage between the two gaps, away from the right-hand spawn. The later
   -- movement packet still chooses the actual side; no packet-count guess.
   s.wave_active=true;s.phase="preparing_lava_wave"
   local p={x=c.main and 3246 or 3255,y=c.main and 538 or 544,z=58.6}
   if math.abs(me.position().y-p.y)>2.5 or math.abs(me.position().x-p.x)>3 then
    if me.casting() then await(spells.stop_casting(),2) end
    combat.stop();go(p,"lava_wave_stage");return true
   end
   return false
  end
  local side,first
  for _,u in ipairs(units.scan(100) or {}) do if u.entry==30616 and u.position then
   -- Source-backed groups contain y=476 on the left, y=500 on the right.
   if u.position.y<490 then side="left";first=u.guid;break end
   if math.abs(u.position.y-500)<2 or math.abs(u.position.y-508)<2 then side="right";first=u.guid end
  end end
  if side or now()<packet_wave_until then
   side=side or s.packet_wave_side
   local safe=side=="left" and 556 or 532
   if first and s.wave_guid~=first then s.waves=s.waves+1;s.wave_guid=first;s.wave_side=side;s.wave_at_ms=now() end
   wave_y=safe;s.wave_active=true;s.phase="avoiding_lava_wave"
   local p={x=c.main and 3246 or 3255,y=c.main and safe-6 or safe,z=58.6}
   s.wave_destination={side=side,point=p}
   if math.abs(me.position().y-p.y)>2.5 or math.abs(me.position().x-p.x)>3 then
    if me.casting() then await(spells.stop_casting(),2) end
    combat.stop();go(p,"lava_wave_dodge");return true
   end
  else s.wave_active=false end
  return false
 end
 local function heal()
  local target,f=lowest();s.heal_target=target;s.phase="healing"
  if not target then return end
  local hurt=0
  for _,m in ipairs((group.info() or {}).members or {}) do if m.alive and m.in_range and m.health.max>0 and m.health.current/m.health.max<.80 and not units.has_aura(m.guid,27827) and units.has_aura(m.guid,57620)==(s.shifted or false) then hurt=hurt+1 end end
  if class=="priest" then
   if not s.spirit_of_redemption and act.mana()<.35 and (s.portal_target or c.boss) and cast("Shadowfiend",s.portal_target or c.boss,false) then return end
   if hurt>=3 and cast("Circle of Healing",target) then return end
   if f<.33 and cast("Guardian Spirit",target) then return end
   if f<.45 then if cast("Power Word: Shield",target) then return end;cast("Flash Heal",target)
   elseif f<.80 then if not cast("Prayer of Mending",s.shifted and c.off_guid or c.main_guid) then cast("Greater Heal",target) end
   elseif f<.94 then refresh("Renew",target,2) end
  elseif class=="paladin" then
   if not s.shifted and not aura(c.main_guid,"Beacon of Light",true) and cast("Beacon of Light",c.main_guid,false) then return end
   local mana=act.mana()
   if mana<.35 and (f>=.65 or mana<.12) and not aura(guid,"Divine Plea") and now()>=(s.plea_next_attempt_ms or 0) then
    local ok,attempted=cast("Divine Plea",guid,false)
    if attempted then s.plea_next_attempt_ms=now()+60000 end
    if ok then return end
   end
   if act.mana()<.55 and cast("Divine Illumination",guid,false) then return end
   if f<.25 and cast("Lay on Hands",target,false) then return end
   if f<.40 and cast("Holy Shock",target) then return end
   if f<.82 then
    if mana<.20 or (mana<.45 and f>.55) then cast("Flash of Light",target) else cast("Holy Light",target) end
   elseif f<.96 then cast("Flash of Light",target) end
  elseif class=="druid" then
   if act.mana()<.3 and cast("Innervate",guid,false) then return end
   if hurt>=3 and cast("Wild Growth",target) then return end
   if f<.45 and cast("Swiftmend",target) then return end
   if f<.90 then
    if not refresh("Rejuvenation",target,2) and not refresh("Regrowth",target,2) then cast("Nourish",target) end
   elseif f<.98 then cast("Wild Growth",target) end
  elseif class=="shaman" then
   if not aura(guid,"Water Shield") and now()-(s.water_shield_attempt or -30000)>30000 then
    local ok,attempted=cast("Water Shield",guid,false)
    if attempted then s.water_shield_attempt=now() end
    if ok then return end
   end
   if c.boss and me.in_combat() and s.heroism_boss~=c.boss and not aura(guid,"Exhaustion") then
    local ok,attempted=cast("Heroism",guid,false)
    if attempted then s.heroism_boss=c.boss end
    if ok then return end
   end
   if me.in_combat() and f>.75 and now()>=(s.mana_spring_next_attempt_ms or 0) then
    local ok,attempted=cast("Mana Spring Totem",guid,false)
    if attempted then s.mana_spring_next_attempt_ms=now()+120000 end
    if ok then return end
   end
   if act.mana()<.4 and cast("Mana Tide Totem",guid,false) then return end
   if f<.40 then
    if not cast("Riptide",target) then cast("Lesser Healing Wave",target) end
   elseif hurt>=2 then cast("Chain Heal",target)
   elseif f<.92 then
    if not refresh("Riptide",target,2) then cast("Healing Wave",target) end
   end
  end
 end
 while sanctum_owner==c.owner and now()<c.end_at_ms do
  wait(.15)
  if not me.alive() then
   s.spirit_of_redemption=false
   if watching_spells then client.watch(0x132,false);watching_spells=false end
   if watching_waves then client.watch(0x0DD,false);watching_waves=false end
   s.phase="dead"
   for _,e in ipairs(events.query{since=res_cursor,types={"resurrect_offered"},last=1}) do
    res_cursor=e.seq;if e.data and e.data.from and c.roles[e.data.from.guid] then record("accept_resurrection",await(death.accept_res(),5)) end
   end
  elseif class=="priest" and units.has_aura(guid,27827) then
   s.spirit_of_redemption=true;heal();s.phase="spirit_of_redemption"
  else
   s.spirit_of_redemption=false
   local boss=observed(c.boss)
   local need_spells=c.target~=nil or me.in_combat()
   local need_waves=need_spells and boss and boss.entry==28860 or false
   if need_spells~=watching_spells then client.watch(0x132,need_spells);watching_spells=need_spells end
   if need_waves~=watching_waves then client.watch(0x0DD,need_waves);watching_waves=need_waves end
   local moving_for_wave=entrance_unstick() or wave(boss) or flame_orb_escape() or fissure()
   if sanctum_interrupting then wait(.1)
   elseif moving_for_wave then
   elseif me.casting() then s.phase="settling_cast"
   else
    if me.in_combat() and now()-(s.last_potion_ms or -120000)>120000 then
     local item=act.hp()<.32 and 33447 or (me.power().type=="mana" and act.mana()<.20 and 33448 or nil)
     if item then s.last_potion_ms=now();record("emergency_potion",await(items.use(item),5)) end
    end
    local handled=false
    if not me.in_combat() and not s.shifted and (class=="priest" or class=="paladin" or class=="druid") then
     for _,m in ipairs((group.info() or {}).members or {}) do
      if not m.alive and m.in_range and now()-(res_sent[m.guid] or -30000)>30000 then
       res_sent[m.guid]=now();s.phase="resurrecting"
       -- The cast helper's movement allowance is not a corpse-run policy.
       -- Deliberately close the gap, then cast inside the native range.
       if m.distance and m.distance>27 then record("rescue_approach",act.approach{unit=m.guid,range=26,timeout=30}) end
       cast(class=="priest" and "Resurrection" or class=="paladin" and "Redemption" or "Revive",m.guid);handled=true;break
      end
     end
    end
    local target=not handled and observed(c.target) or nil
    if not handled and (not target or not target.alive) and me.in_combat() then
     for _,u in ipairs(units.scan(45) or {}) do
      if u.entry and u.entry>0 and u.entry~=30616 and u.entry~=30648 and u.entry~=30641 and u.health and u.health>0 and c.roles[u.target] then
       target=observed(u.guid);if target then break end
      end
     end
    end
    local portal_target
    if not handled then portal_target=portal(boss) end
    if portal_target~=nil then target=portal_target or nil;handled=not target and c.role~="Healer" end
    if c.main and boss and boss.alive and (c.boss_engaged or c.roles[boss.target]) then
     target=boss;s.assignment="hold_dragon_while_party_clears_adds"
    end
    local threats,off_takeover={},false
    if not handled and c.role=="Tank" and not s.shifted then
     for _,u in ipairs(units.scan(45) or {}) do
      if u.health and u.health>0 and c.roles[u.target] and u.entry and u.entry>0 then threats[#threats+1]=u end
     end
     if not c.main then
      local rescue,own,extra
      for _,u in ipairs(threats) do if u.guid~=c.boss then
       -- A pull-line wait must never hide a creature attacking the healers.
       -- Prefer a second add over the party focus so the tanks split the pack.
       if c.roles[u.target]~="Tank" then
        if not rescue or (rescue.guid==c.target and u.guid~=c.target) then rescue=u end
       elseif u.target==guid then own=own or u
       elseif u.target==c.main_guid and (#threats>1 or c.boss_engaged) and u.guid~=c.target then extra=extra or u end
      end end
      local chosen=rescue or own or extra
      if chosen then
       target=observed(chosen.guid) or target;off_takeover=chosen==extra
       s.defensive_target_reason=rescue and "party_member_under_attack" or own and "retain_own_add" or "split_main_tank_adds"
      else s.defensive_target_reason=nil end
     end
    end
    s.target=target and target.guid or nil
    s.selected_target=target and {guid=target.guid,entry=target.entry,victim=target.target,target_observed=target.target_observed,distance=target.distance,at_ms=now()} or nil
    if c.main and boss and boss.target and boss.target~=guid and c.roles[boss.target] then cast("Taunt",boss.guid,false) end
    local portal_add=s.shifted and target and (target.entry==30858 or target.entry==30688)
    if portal_add then s.threat_policy="burn_portal_add_to_end_twilight_damage" end
    if portal_add and c.role=="Tank" and target.target~=guid then cast("Hand of Reckoning",target.guid,false) end
    if not handled and remove_guardian_curse() then handled=true end
    s.torment_hold=not s.shifted and (units.has_aura(guid,57935) or units.has_aura(guid,58835)) or false
    if s.torment_hold and c.role~="Healer" then
     -- Both the local DBC and native57988 hits establish attack-triggered
     -- self damage. Let the portal team remove its source before resuming.
     combat.stop()
     if auto_target then record("torment_stop_repeat",await(spells.stop_auto_repeat(),2));auto_target,auto_request=nil,nil end
     if pet_target then record("torment_pet_follow",await(pet.follow(),2));pet_target=nil end
     if not s.torment_started_ms then s.torment_started_ms=now();s.torment_pauses=(s.torment_pauses or 0)+1 end
     s.torment_policy="pause_outside_attacks_while_portal_team_removes_torment"
     if c.main and class=="warrior" then
      if act.hp()<.50 then if not cast("Shield Wall",guid,false) then cast("Last Stand",guid,false) end end
      cast("Shield Block",guid,false)
     end
     s.phase="holding_attacks_for_twilight_torment";handled=true
    elseif not s.torment_hold then s.torment_started_ms=nil end
    local off_peel_attempted=false
    if not handled and not c.main and c.role=="Tank" and not s.shifted and target and target.guid~=c.boss and target.target~=guid
     and (off_takeover or (c.roles[target.target] and c.roles[target.target]~="Tank")) then
     -- Single-target rescue precedes both waiting and movement. Shield bounce
     -- can touch a neighbouring dragon, so it is not a ranged-pull substitute.
     local ok;ok,off_peel_attempted=cast("Hand of Reckoning",target.guid,false)
    end
    if not handled and spread(target) then handled=true end
    if not handled and target and c.role=="DPS" and not portal_add then
     if s.threat_target~=target.guid then s.threat_target=target.guid;s.tank_established_ms=nil end
     local victim=target.target;s.threat_observation="local_target"
     if not victim and not target.target_observed then
      victim=(c.observed_tank_targets or {})[target.guid]
      if victim then s.threat_observation="living_tank_observer" end
     end
     s.threat_victim=victim
     if victim==c.main_guid or victim==c.off_guid then s.tank_established_ms=s.tank_established_ms or now()
     else s.tank_established_ms=nil end
     if not s.tank_established_ms or now()-s.tank_established_ms<3000 then combat.stop();s.phase="waiting_for_tank";handled=true end
    end
    local lead=observed(c.main_guid)
    local guardian_contact=not handled and c.role=="Tank" and target and target.entry==30453 and guardian_has_contact(target)
    if guardian_contact then s.guardian_pull_policy="native_melee_contact_releases_pull_line" end
    if not handled and c.main and target and target.entry==30453 and target.distance>8 and not guardian_contact then
     -- Pull the melee guardian to the party instead of walking into its
     -- adjacent dragon. Native evidence showed both hitting the tank together.
     if target.target~=guid and target.target~=c.off_guid then
      if c.roles[target.target] then cast("Taunt",target.guid,false)
      elseif not cast("Heroic Throw",target.guid,false) then cast("Taunt",target.guid,false) end
     end
     s.phase="waiting_for_incoming_guardian";handled=true
    end
    if not handled and not c.main and c.role=="Tank" and not s.shifted and target and target.entry==30453 and target.distance>10 and not guardian_contact and not c.boss_engaged and not (boss and c.roles[boss.target]) then
     -- Do not undo the main tank's ranged pull by running up to the guardian
     -- and body-pulling its adjacent dragon before the guardian comes down.
     combat.stop()
     s.guardian_pull_policy="hold_line_until_guardian_arrives";s.phase="holding_guardian_pull_line";handled=true
    end
    if not handled and not c.main and c.role=="Tank" and not s.shifted and not s.flame_active and lead and lead.distance>28 then
     record("tank_regroup",act.approach{unit=c.main_guid,range=12,timeout=15})
    elseif not handled and formation(boss) then
    elseif not handled and c.role=="Healer" then
     heal()
     if not me.in_combat() and not s.shifted and not target and not s.portal_waiting then
      if maintain_buffs() then
      elseif act.hp()<.98 or act.mana()<.95 then s.phase="resting";record("rest",act.rest{hp=.98,mana=.98,max_s=20})
      else local lead=observed(c.main_guid);if lead and (lead.distance>12 or math.abs(lead.z-me.position().z)>3) and not s.shifted then go({x=lead.x,y=lead.y,z=lead.z},"follow") end end
     end
    elseif not handled and target and target.alive then
     s.phase="combat";s.target=target.guid
     if target.entry==30681 then
      local stunned=aura(target.guid,"Hammer of Justice") or aura(target.guid,"Concussion Blow") or aura(target.guid,"Shockwave")
      if class=="paladin" and c.role=="Tank" then
       if target.distance<10 and not stunned then cast("Hammer of Justice",target.guid,false) end
       cast("Avenger's Shield",target.guid,false)
      elseif class=="warrior" then
       cast("Heroic Throw",target.guid,false)
       if target.distance<5 and not stunned then if not cast("Concussion Blow",target.guid,false) then cast("Shockwave",target.guid,false) end end
      elseif class=="mage" and now()-(s.interrupt_probe or 0)>1000 then
       s.interrupt_probe=now();local rich=units.get(target.guid)
       if rich and rich.casting then cast("Counterspell",target.guid,false) end
      elseif class=="rogue" and target.distance<5 then cast("Kick",target.guid,false) end
     end
     local melee=class=="warrior" or class=="rogue" or (class=="paladin" and c.role=="Tank")
     if target.entry==30681 and not melee and not s.flame_active and target.distance<24 then
      local at=me.position();local dx,dy=at.x-target.x,at.y-target.y;local length=math.sqrt(dx*dx+dy*dy)
      if length<1 then dx,dy,length=1,0,1 end
      local x,y=target.x+dx/length*27,target.y+dy/length*27;local z=world.ground_z(x,y,at.z)
      if z and math.abs(z-at.z)<5 then go({x=x,y=y,z=z},"caster_standoff") end
     end
     if melee and not guardian_contact and not s.wave_active and not s.fissure_active and not s.flame_active and target.distance>5 then record("approach",act.approach{unit=target.guid,range=4,timeout=6}) end
     if not melee and target.distance>30 and not s.wave_active and not s.flame_active then record("ranged_approach",act.approach{unit=target.guid,range=26,timeout=5}) end
     if melee then move.face(target.guid);combat.attack(target.guid) end
     if class=="warrior" then
      if act.hp()<.40 then if not cast("Shield Wall",guid,false) then cast("Last Stand",guid,false) end end
      if c.main and target.target and target.target~=guid and target.target~=c.off_guid then cast("Taunt",target.guid,false) end
      cast("Shield Block",guid,false)
      if #threats>=2 then cast("Thunder Clap",guid,false) end
      if not cast("Shield Slam",target.guid,not s.wave_active) and not cast("Revenge",target.guid,not s.wave_active) then cast("Devastate",target.guid,not s.wave_active) end
     elseif class=="paladin" then
      local main=observed(c.main_guid)
      if not off_peel_attempted and (target.guid~=c.boss or (main and not main.alive)) and target.target~=guid and (target.target~=c.main_guid or off_takeover) then
       if spells.find("Hand of Reckoning") then cast("Hand of Reckoning",target.guid,false)
       else local ally=target.target and c.roles[target.target] and target.target or lowest()
        if ally~=guid then cast("Righteous Defense",ally,false) end
       end
      end
      if act.hp()<.45 then cast("Divine Protection",guid,false) end
      if act.mana()<.7 then refresh("Divine Plea",guid,1) end
      if #threats>=2 then cast("Consecration",guid,false) end
      if not refresh("Holy Shield",guid,2) and not cast("Hammer of the Righteous",target.guid,not s.wave_active) and not cast("Shield of Righteousness",target.guid,not s.wave_active) then cast("Judgement of Light",target.guid,not s.wave_active) end
     elseif class=="rogue" then
      local cp=me.combo_points();cast("Blade Flurry",guid,false)
      if cp and cp.target==target.guid and cp.points>=4 then if not refresh("Slice and Dice",guid,5) then cast("Eviscerate",target.guid,not s.wave_active) end
      else cast("Sinister Strike",target.guid,not s.wave_active) end
     elseif class=="mage" then
      if act.mana()<.20 then cast("Evocation",guid,false)
      else cast("Icy Veins",guid,false);cast("Frostbolt",target.guid,not s.wave_active) end
     elseif class=="warlock" then
      pet_attack(target.guid)
      if act.mana()<.25 and act.hp()>.65 then cast("Life Tap",guid,false)
      elseif not refresh("Corruption",target.guid,2) and not refresh("Unstable Affliction",target.guid,2) and not refresh("Curse of Agony",target.guid,2) and not cast("Haunt",target.guid,not s.wave_active) then cast("Shadow Bolt",target.guid,not s.wave_active) end
     elseif class=="hunter" then
      pet_attack(target.guid)
      if auto_target~=target.guid then
       if auto_target then await(spells.stop_auto_repeat(),2) end
       move.face(target.guid);local request=spells.cast(75,target.guid);auto_target,auto_request=target.guid,request.id
       s.auto_request={target=auto_target,id=auto_request,at_ms=now()}
      end
      if auto_request then local r=result(auto_request);if r and r.ok~=nil then s.auto_request.result=r;auto_request=nil end end
      if act.mana()<.2 then cast("Aspect of the Viper",guid,false)
      elseif act.mana()>.65 and aura(guid,"Aspect of the Viper") then cast("Aspect of the Dragonhawk",guid,false) end
      if not refresh("Serpent Sting",target.guid,2) and not cast("Chimera Shot",target.guid,not s.wave_active) and not cast("Aimed Shot",target.guid,not s.wave_active) and not cast("Arcane Shot",target.guid,not s.wave_active) then cast("Steady Shot",target.guid,not s.wave_active) end
     elseif class=="shaman" then
      if (target.entry==30449 or target.entry==30452 or target.entry==30451 or target.entry==28860) and not aura(guid,"Exhaustion") then cast("Heroism",guid,false) end
      if now()-(last["Totem of Wrath"] or 0)>120000 then cast("Totem of Wrath",guid,false) end
      if now()-(last["Mana Spring Totem"] or 0)>120000 then cast("Mana Spring Totem",guid,false) end
      if not refresh("Flame Shock",target.guid,2) and not cast("Lava Burst",target.guid,not s.wave_active) then cast("Lightning Bolt",target.guid,not s.wave_active) end
     end
    elseif not handled and not me.in_combat() then
     combat.stop();auto_target=nil
     if maintain_buffs() then
     elseif act.hp()<.98 or (me.power().type=="mana" and act.mana()<.95) then s.phase="resting";record("rest",act.rest{hp=.98,mana=.98,max_s=20})
     elseif not c.main then
      s.phase="ready";local lead=observed(c.main_guid)
      if lead and math.abs(lead.z-me.position().z)>3 then go({x=lead.x,y=lead.y,z=lead.z},"follow_floor")
      elseif lead and lead.distance>9 then record("follow",act.approach{unit=c.main_guid,range=6,timeout=8}) end
     elseif c.advance and c.point then
      c.advance=false;s.phase="planning_route"
      local path=await(world.path(c.point.x,c.point.y,c.point.z),30*simulation_speed())
      local together=true
      for _,m in ipairs((group.info() or {}).members or {}) do
       if not m.alive or not m.in_range or not m.health or m.health.max<=0 or m.health.current/m.health.max<.95 or not m.position or math.abs(m.position.z-me.position().z)>4 then together=false end
      end
      if path.ok and c.owner==sanctum_owner and c.advance_ready and together and not c.target and not c.hold and not me.in_combat() then
       local previous,left,dest=me.position(),12,nil
       for _,p in ipairs(path.data.waypoints or {}) do
        local gap=math.sqrt((p.x-previous.x)^2+(p.y-previous.y)^2+(p.z-previous.z)^2)
        if gap>left then local f=left/gap;dest={x=previous.x+(p.x-previous.x)*f,y=previous.y+(p.y-previous.y)*f,z=previous.z+(p.z-previous.z)*f};break end
        dest=p;left=left-gap;previous=p
       end
       if dest then go(dest,"advancing") end
      else record("path",path) end
     else s.phase="ready" end
    end
   end
  end
  wait(.2)
 end
 s.phase="ended";s.done=true;combat.stop();spells.stop_auto_repeat()
 sanctum_poll_hazards=nil
 sanctum_warn_flame=nil
 sanctum_flame_preempt=nil
 client.watch(0x132,false);client.watch(0x0DD,false)
end)
-- A separate bounded task can stop an ordinary damage cast in time to interrupt
-- the dangerous trash caster. It never moves or changes the selected target.
task.spawn("sanctum_interrupts",function()
 local c=sanctum_config;local class=me.class()
 local name=class=="shaman" and "Wind Shear" or class=="mage" and "Counterspell" or class=="warrior" and "Shield Bash" or class=="rogue" and "Kick"
 local sp=name and spells.find(name)
 local cursor=events.seq()
 local wave_revision,flame_revision=0,0
 while sanctum_owner==c.owner and now()<c.end_at_ms do
  if me.alive() and me.in_combat() and sanctum_poll_hazards then sanctum_poll_hazards() end
  if me.alive() and c.boss_entry==28860 and me.in_combat() and sanctum_poll_hazards then
   local s=sanctum_state;local revision=s.wave_signal_revision or 0
   if revision~=wave_revision then
    wave_revision=revision;sanctum_interrupting=true
    local row={revision=revision,mode=s.wave_signal_mode,at_ms=now()}
    if me.casting() then row.stop_cast=await(spells.stop_casting(),2) end
    if me.moving() and (s.phase~="lava_wave_dodge" or not s.wave_destination or s.wave_destination.side~=s.packet_wave_side) then row.stop_move=await(move.stop(),2) end
    s.wave_preemptions=s.wave_preemptions or {};s.wave_preemptions[#s.wave_preemptions+1]=row
    if #s.wave_preemptions>80 then table.remove(s.wave_preemptions,1) end
    sanctum_interrupting=false
   end
  end
  if me.alive() then for _,e in ipairs(events.query{since=cursor,types={"unit_cast_start"},last=30}) do
   cursor=math.max(cursor,e.seq)
   local d=e.data;local id=d and d.unit and d.unit.guid
   local u=id and units.observe(id)
   if sanctum_warn_flame then sanctum_warn_flame(d) end
   if sp and d and d.spell==57753 and u and u.entry==30681 and spells.cooldown(sp.id)==0 then
    sanctum_interrupting=true
    if me.casting() then await(spells.stop_casting(),2) end
    local r=await(spells.cast(sp.id,id),4)
    sanctum_state.interrupts=sanctum_state.interrupts or {};table.insert(sanctum_state.interrupts,{at_ms=now(),spell=sp.id,target=id,result=r,observed_cast=d,event_seq=e.seq})
    sanctum_interrupting=false
   end
  end end
  local state=sanctum_state;local revision=state.flame_signal_revision or 0
  if me.alive() and revision~=flame_revision and sanctum_flame_preempt then
   flame_revision=revision
   local inside,unsafe_destination,ordinary_near_area=sanctum_flame_preempt()
   if inside or unsafe_destination or ordinary_near_area then
    sanctum_interrupting=true
    local row={revision=revision,at_ms=now()}
    if me.casting() then row.stop_cast=await(spells.stop_casting(),2) end
    if me.moving() and (state.phase~="conjure_area_escape" or unsafe_destination) then row.stop_move=await(move.stop(),2) end
    state.flame_preemptions=state.flame_preemptions or {};state.flame_preemptions[#state.flame_preemptions+1]=row
    if #state.flame_preemptions>40 then table.remove(state.flame_preemptions,1) end
    sanctum_interrupting=false
   end
  end
  if not me.alive() then cursor=events.seq() end
  wait((sp or c.boss_entry==28860) and .1 or .5)
 end
 sanctum_interrupting=false
end)

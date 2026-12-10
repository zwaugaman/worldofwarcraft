chat_defensive_state={casts=0}
task.spawn("chat_defensives",function()
 local owner=upperblackrock_owner
 local class=me.class()
 while upperblackrock_owner==owner and now()<upperblackrock_config.end_at_ms do
  if me.alive() and me.in_combat() and not me.casting() then
   local hp=act.hp()
   local names={}
   if class=="warrior" then
    local c=upperblackrock_config
    if c.role=="offtank" and c.held_boss and units.has_aura(c.leader,16805) then
     local boss=units.get(c.held_boss);local taunt=spells.find("Taunt")
     if boss and boss.alive and boss.distance<28 and boss.target~=me.guid() and taunt and spells.check(taunt.id,boss.guid).usable then
      local r=await(spells.cast(taunt.id,boss.guid),3)
      chat_defensive_state.tank_swap={at_ms=now(),result=r,boss=boss.guid}
     end
    end
    if hp<.6 then names[#names+1]="Shield Wall" end
    if hp<.4 then names[#names+1]="Last Stand" end
    names[#names+1]="Shield Block"
   elseif class=="paladin" then
    if hp<.5 then names[#names+1]="Divine Protection" end
    if hp<.2 then names[#names+1]="Lay on Hands" end
   elseif class=="mage" and hp<.8 then names[#names+1]="Ice Barrier"
   elseif class=="priest" then
    for _,u in ipairs(units.threats()) do if u.target==me.guid() then names[#names+1]="Fade";break end end
    if hp<.4 then names[#names+1]="Desperate Prayer" end
   elseif class=="rogue" and hp<.7 then names[#names+1]="Evasion";names[#names+1]="Cloak of Shadows" end
   for _,name in ipairs(names) do
    local sp=spells.find(name)
    if sp and spells.check(sp.id,me.guid()).usable then
     local r=await(spells.cast(sp.id,me.guid()),4)
     chat_defensive_state.last={spell=name,result=r,at_ms=now()}
     if r.ok then chat_defensive_state.casts=chat_defensive_state.casts+1 end
     break
    end
   end
   if class=="paladin" and hp>.65 then
    local healer=units.get(upperblackrock_config.healer)
    if healer and healer.alive and healer.health/healer.max_health<.75 and healer.distance<30 then
     local sp=spells.find("Righteous Defense")
     if sp and spells.check(sp.id,healer.guid).usable then
      local r=await(spells.cast(sp.id,healer.guid),4)
      chat_defensive_state.last={spell="Righteous Defense",target=healer.guid,result=r,at_ms=now()}
      if r.ok then chat_defensive_state.casts=chat_defensive_state.casts+1 end
     end
    end
   end
  end
  wait(.4)
 end
end)

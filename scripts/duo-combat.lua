-- One bounded engagement. The driver supplies duo_target and duo_mage.
local target = duo_target
local started = now()
local finish = started + 60000
local failures, casts = {}, 0
local potions, next_potion_check = {}, 0
local controls={}
local unavailable={}
local opener_attempted=false
local kill_observed_at
local function confirmed_kill()
    if kill_observed_at then return true end
    -- The combat kill packet can precede the unit's cached death flags.
    -- Include the previous two seconds so an immediately repeated defensive
    -- observation cannot mistake the same corpse for a new attacker.
    if combat.log then
        local since=math.max(0,started-2000)
        for _,event in ipairs(combat.log(since) or {}) do
            if event.kind=="kill" and event.dst and event.dst.guid==target
                and type(event.t)=="number" and event.t>=since then
                kill_observed_at=event.t
                return true
            end
        end
    end
    return false
end
-- Spell definitions are stable until training/level changes. Avoid rebuilding
-- every rank's metadata on every combat-loop pass.
duo_cached_spells=duo_cached_spells or {}
local function find(name)
    local key=name
    local cached=duo_cached_spells[key]
    if cached==nil then
        cached=duo_cached_spells[tostring(me.level())..":"..name]
        duo_cached_spells[key]=cached
    end
    if cached~=nil then return cached or nil end
    local spell=spells.find(name)
    duo_cached_spells[key]=spell or false
    wait(.01)
    return spell
end
local function failed(r)
    if r and not r.ok then
        local error={}
        for key,value in pairs(r.error or {}) do error[key]=value end
        error.op,error.request_id,error.at_ms,error.args=r.op,r.id,now(),r.args
        failures[#failures + 1] = error
        if error.code=="only_shapeshift" and r.op=="spells.cast" and r.args and r.args.spell then
            unavailable[r.args.spell]=true
        end
    end
end
local function turn()
    local enemy, position = units.get(target), me.position()
    if not enemy then return {ok=false,error={code="unit_gone"}} end
    -- The older face-by-unit helper skips small turns which its stricter result
    -- check then refuses. An explicit angle avoids that tolerance mismatch.
    return await(move.turn(math.atan2(enemy.y-position.y, enemy.x-position.x)), 2)
end
local function reach(range)
    local deadline = math.min(finish, now() + 12000)
    local request, destination
    while now() < deadline do
        local enemy = units.get(target)
        if not enemy or not enemy.alive then return {ok=false,error={code="dead_target"}} end
        if enemy.distance <= range then
            local stopped = await(move.stop(), 2)
            if not stopped.ok then return stopped end
            wait(0.15) -- Let the old route's final update drain before turning.
            return turn()
        end
        if not request or (enemy.x-destination.x)^2 + (enemy.y-destination.y)^2 > 4 then
            request, destination = move.to(enemy.x, enemy.y, enemy.z), enemy
        end
        local result = await(request, 0.3)
        if not result.ok and result.error.code ~= "wait_timeout" then return result end
        if result.ok then request=nil end
        wait(0.1)
    end
    await(move.stop(), 2)
    return {ok=false,error={code="approach_timeout"}}
end
local pull_enemy=not duo_mage and units.get(target)
if not duo_mage and not me.in_combat() and #units.engaged()==0
    and pull_enemy and pull_enemy.reaction~="neutral" then
    local approach_by=math.min(finish,now()+10000)
    while now()<approach_by do
        local enemy=units.get(target)
        if not enemy or not enemy.alive or enemy.distance<=14 then break end
        if enemy.casting and (enemy.in_combat or enemy.target) then break end
        wait(.2)
    end
end
if duo_mage then
    wait(0.6) -- Pull from range while the warrior waits outside social aggro.
elseif spells.known(100) and not me.in_combat() and me.stance()=='battle_stance' then
    local enemy=units.get(target)
    if enemy and enemy.distance>=8 and enemy.distance<=25 then
        local faced=turn()
        -- A pulled patrol keeps moving while the turn is acknowledged. Leave
        -- room above Charge's minimum range and re-observe before the cast.
        enemy=units.get(target)
        if faced.ok and enemy and enemy.alive and enemy.distance>=12 and enemy.distance<=25
            and spells.check(100,target).usable then
            local charged=await(spells.cast(100,target),5)
            failed(charged)
            if charged.ok then wait(0.3) end
        end
    end
end
for _,name in ipairs(duo_mage and {"Frost Armor","Arcane Intellect"} or {"Battle Shout"}) do
    local known=find(name)
    local spell=known and known.id
    local active=false
    for _,aura in ipairs(me.auras()) do
        if aura.spell==spell then active=true end
    end
    if spell and not active and spells.known(spell) and spells.check(spell,me.guid()).usable
        and (duo_mage or #units.engaged()<=1) then
        local buff=await(spells.cast(spell,me.guid()),5)
        failed(buff)
        if buff.ok then wait(1.6) end
    end
end
if not duo_mage and spells.known(71) and me.stance()~='defensive_stance'
    and spells.check(71,me.guid()).usable then
    local result=await(spells.cast(71,me.guid()),5)
    failed(result)
    controls[#controls+1]={spell=71,result=result}
    if result.ok then wait(.2) end
end
while now() < finish and me.alive() do
    if confirmed_kill() then break end
    local enemy = units.get(target)
    if not enemy or not enemy.alive then break end
    if not duo_mage and enemy.target and enemy.target~=me.guid() and enemy.distance<=30
        and spells.known(355) and spells.check(355,target).usable then
        local result=await(spells.cast(355,target),5)
        failed(result)
        controls[#controls+1]={spell=355,previous_target=enemy.target,result=result}
        enemy=units.get(target)
        if not enemy or not enemy.alive then break end
    end
    local health=me.health()
    if not duo_mage and health.current>=health.max*.8 and me.power().current<200
        and (enemy.target and enemy.target~=me.guid() or #units.engaged()>1)
        and spells.known(2687) and spells.check(2687,me.guid()).usable then
        local result=await(spells.cast(2687,me.guid()),5)
        failed(result)
        controls[#controls+1]={spell=2687,before=health,result=result}
    end
    if health.current<health.max*.6 and now()>=next_potion_check then
        next_potion_check=now()+2000
        local healing={}
        local tiers={[118]={level=1,rank=1},[858]={level=3,rank=2},[929]={level=12,rank=3}}
        for _,item in ipairs(items.list()) do
            local tier=tiers[item.entry]
            if tier and me.level()>=tier.level then healing[#healing+1]=item end
        end
        table.sort(healing,function(a,b)return tiers[a.entry].rank>tiers[b.entry].rank end)
        for _,item in ipairs(healing) do
            if items.cooldown(item.guid)==0 then
                local result=await(items.use(item.guid,me.guid()),5)
                failed(result)
                if result.ok then wait(.15) end
                potions[#potions+1]={item=item.entry,before=health,after=me.health(),result=result}
                break
            end
        end
    end
    local fire = duo_mage and find("Fireball")
    local frost = duo_mage and find("Frostbolt")
    if fire and frost and frost.level>fire.level then fire=frost end
    if fire and me.power().current >= fire.cost then
        if enemy.distance > math.min(fire.range - 2, 28) then
            local moved = reach(math.min(fire.range - 2, 28))
            if not moved.ok then failed(moved); break end
        end
        local stopped = await(move.stop(), 2)
        if not stopped.ok then failed(stopped); break end
        wait(0.15)
        local selected=fire
        if not opener_attempted and frost and spells.check(frost.id,target).usable then
            selected=frost
        end
        local blast=find("Fire Blast")
        if blast and enemy.health<=30 and enemy.distance<=blast.range and spells.check(blast.id,target).usable then
            selected=blast
        end
        opener_attempted=true
        local faced = turn()
        if confirmed_kill() then break end
        local cast = faced.ok and await(spells.cast(selected.id, target), 6) or faced
        if cast.ok then casts = casts + 1 else
            failed(cast)
            if cast.error and (cast.error.code == "unit_gone" or cast.error.code == "dead_target") then break end
            if cast.error and cast.error.code == "line_of_sight" then
                local closer = reach(8)
                if not closer.ok then failed(closer); break end
            end
        end
    else
        if enemy.distance > 4 then
            local moved = reach(3)
            if not moved.ok then failed(moved); break end
        end
        local stopped = await(move.stop(), 2)
        if not stopped.ok then failed(stopped); break end
        wait(0.15)
        local faced = turn()
        if confirmed_kill() then break end
        local controlled=false
        if faced.ok and not duo_mage then
            local current=units.get(target)
            if current and current.alive and current.casting and current.distance<=5
                and spells.known(72) and spells.check(72,target).usable then
                local result=await(spells.cast(72,target),5)
                failed(result)
                controls[#controls+1]={spell=72,observed_cast=current.casting,result=result}
                controlled=result.ok
                if controlled then wait(1.5) end
            end
        end
        if faced.ok then failed(await(combat.attack(target), 3)) else failed(faced) end
        enemy=units.get(target)
        if not enemy or not enemy.alive then break end
        if not duo_mage and not controlled then
            local used=false
            local engaged,known={},{}
            for _,unit in ipairs(units.engaged()) do engaged[#engaged+1]=unit;known[unit.guid]=true end
            local clap=find("Thunder Clap")
            local pressure=clap and (#engaged>1 or (enemy.target and enemy.target~=me.guid()))
            local safe=true
            for _,unit in ipairs(units.nearby(8)) do
                if unit.alive and unit.attackable and not known[unit.guid] and unit.type~="critter" then safe=false end
            end
            if pressure and safe and enemy.distance<=7 and spells.check(clap.id,me.guid()).usable then
                local result=await(spells.cast(clap.id,me.guid()),5)
                failed(result);used=result.ok
            end
            local revenge=find("Revenge")
            if not used and revenge and enemy.distance<=5 and spells.check(revenge.id,target).usable then
                local result=await(spells.cast(revenge.id,target),5)
                failed(result);used=result.ok
                controls[#controls+1]={spell=revenge.id,result=result}
            end
            if not used and enemy.health>enemy.max_health*.3 and spells.known(7386)
                and not units.has_aura(target,7386) and spells.check(7386,target).usable then
                local result=await(spells.cast(7386,target),5)
                failed(result);used=result.ok
                controls[#controls+1]={spell=7386,result=result}
            end
            for _,name in ipairs({"Victory Rush","Rend","Heroic Strike"}) do
                if used then break end
                local spell=find(name)
                local worthwhile=name~="Rend" or (spell and not units.has_aura(target,spell.id)
                    and enemy.health>enemy.max_health*.5)
                if pressure and safe and name~="Victory Rush" and me.power().current<clap.cost then worthwhile=false end
                if spell and worthwhile and not unavailable[spell.id] and spells.check(spell.id,target).usable then
                    local result=await(spells.cast(spell.id,target),5)
                    failed(result)
                    if result.ok then used=true;break end
                end
            end
            if used then wait(1.5) end
        end
        wait(0.3)
    end
    wait(0.15)
end
await(combat.stop(), 2)
local enemy = units.get(target)
local loot
if enemy and not enemy.alive and me.alive() and not me.in_combat() and #units.engaged()==0 then
    wait(0.3) -- Loot rights can arrive just after the death update.
    enemy = units.get(target) or enemy
    if enemy.lootable then
        if enemy.distance > 4 then
            local walked = await(move.to(enemy.x,enemy.y,enemy.z),12)
            if not walked.ok then failed(walked) end
        end
        local corpse=units.get(target)
        if corpse and corpse.distance <= 5 then
            loot=await(items.loot(target),8)
            failed(loot)
        end
    end
end
return {target=target, target_visible=units.get(target) ~= nil, target_dead=(enemy and not enemy.alive) or kill_observed_at~=nil,
        target_dead_source=kill_observed_at and "combat_kill_event" or (enemy and not enemy.alive and "unit_state" or nil),
        target_kill_observed_at=kill_observed_at, target_alive_in_cache=enemy and enemy.alive,
        alive=me.alive(), casts=casts, failures=failures, loot=loot, potions=potions,
        controls=controls,timed_out=now() >= finish}

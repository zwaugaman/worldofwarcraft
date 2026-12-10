-- One SDK warrior. The four companions run native Playerbots class AI.
local c=pb_zf_config
pb_zf_state={kind="sdk_lua",autonomous=true,phase="holding",actions=0,errors={},interactions={}}
local s=pb_zf_state
local function note(op,r)
    s.last={op=op,result=r,at=now()}
    if r and r.ok then s.actions=s.actions+1
    elseif #s.errors<100 then s.errors[#s.errors+1]={op=op,result=r,at=now()} end
    return r and r.ok
end
local function req(op,r,seconds) return note(op,await(r,seconds or 5)) end
local function cast(name,target)
    local p=spells.find(name)
    if p and spells.check(p.id,target).usable then return req(name,spells.cast(p.id,target),5) end
    return false
end
local function step(point,maxyards)
    s.phase="planning_route"
    local route=await(world.path(point.x,point.y,point.z),20)
    if not note("path",route) then return false end
    local previous=me.position()
    local left,dest=maxyards or 10,nil
    for _,p in ipairs(route.data.waypoints or {}) do
        local d=math.sqrt((p.x-previous.x)^2+(p.y-previous.y)^2+(p.z-previous.z)^2)
        if d>left then
            local f=left/d
            dest={x=previous.x+(p.x-previous.x)*f,y=previous.y+(p.y-previous.y)*f,z=previous.z+(p.z-previous.z)*f};break
        end
        left=left-d;dest=p;previous=p
    end
    if not dest then return false end
    local start=me.position()
    if math.sqrt((dest.x-start.x)^2+(dest.y-start.y)^2+(dest.z-start.z)^2)<1 then return true end
    s.phase="walking"
    local handle=move.to(dest.x,dest.y,dest.z)
    local end_at=now()+12000
    while now()<end_at and not me.in_combat() and not c.hold and not c.ending do
        local p=me.position()
        if math.sqrt((p.x-dest.x)^2+(p.y-dest.y)^2+(p.z-dest.z)^2)<3 then break end
        local value=result(handle.id)
        if value and not value.pending and not value.ok then note("walk",value);break end
        wait(.2)
    end
    req("stop_walk",move.stop(),3)
    local arrived=me.position()
    s.last_leg={from=start,to=dest,observed=arrived,at=now()}
    return math.sqrt((arrived.x-start.x)^2+(arrived.y-start.y)^2+(arrived.z-start.z)^2)>=1
end
task.spawn("pb_zulfarrak_tank",function()
    local last_shout=0
    while now()<c.deadline_ms do
        if not me.alive() then
            s.phase="awaiting_native_resurrection"
            req("accept_resurrection",death.accept_res(),2);wait(1)
        else
            local threats=units.threats()
            local u=c.target and units.get(c.target) or nil
            if not u or not u.alive then u=threats[1] end
            if c.ending and not me.in_combat() then break end
            if u and u.alive and (me.in_combat() or (not c.hold and not c.ending)) then
                s.phase="combat";s.target=u.guid
                req("attack",combat.attack(u.guid),3)
                if u.distance>4.5 then
                    -- Defense continues while this ordinary bounded approach runs.
                    req("approach",move.to(u.x,u.y,u.z),10)
                else
                    req("stop_for_melee",move.stop(),2)
                    local p=me.position();req("face",move.turn(math.atan2(u.y-p.y,u.x-p.x)),2)
                    if me.health().current/me.health().max<.3 and items.count(3928)>0 and items.cooldown(3928)==0 then req("health_potion",items.use(3928),4) end
                    if u.casting then cast("Shield Bash",u.guid) end
                    for _,t in ipairs(threats) do if t.target and t.target~=me.guid() then cast("Taunt",t.guid);break end end
                    cast("Shield Block",me.guid())
                    if not cast("Revenge",u.guid) and not cast("Shield Slam",u.guid) then
                        if #threats>1 then cast("Thunder Clap",me.guid()) end
                        cast("Sunder Armor",u.guid)
                    end
                    cast("Heroic Strike",u.guid)
                    if now()-last_shout>90000 and cast("Battle Shout",me.guid()) then last_shout=now() end
                end
                wait(.3)
            elseif not me.in_combat() then
                req("stop_attack",combat.stop(),2)
                if c.hold then s.phase="holding";wait(.5)
                elseif not c.ready then s.phase="resting";wait(1)
                elseif c.interaction and not s.interactions[c.interaction.key] then
                    local q=c.interaction;local object
                    if q.kind=="gossip" then
                        for _,n in ipairs(units.nearby(70)) do if n.entry==q.entry and n.alive then object=n;break end end
                    else object=objects.find(q.entry,70) end
                    if not object then s.phase="interaction_not_visible";wait(1)
                    elseif object.distance>4 then step(object,8)
                    else
                        req("interaction_stop",move.stop(),2)
                        local r
                        if q.kind=="gossip" then
                            r=await(gossip.open(object.guid),8)
                            if note("gossip_open",r) then r=await(gossip.select(q.index or 0),8) end
                        elseif q.kind=="item" then r=await(items.use(q.item,object.guid),8)
                        else r=await(objects.use(object.guid),8) end
                        note("interaction",r)
                        s.interactions[q.key]={result=r,guid=object.guid,at=now()}
                    end
                elseif c.point then
                    if not step(c.point,10) then s.phase="route_wait";wait(1) end
                else s.phase="waiting";wait(.5) end
            else s.phase="defending";wait(.3) end
        end
        wait(.05)
    end
    req("final_stop_attack",combat.stop(),2);req("final_stop_movement",move.stop(),2)
    s.phase="done";s.done=true;s.finished_ms=now()
end)
return true

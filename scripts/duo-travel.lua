-- A verified route leg. The driver supplies duo_destination/travel_seconds.
local dest=duo_destination
if act.dist(dest.x,dest.y,dest.z)<=4 then return {ok=true} end
local request=move.to(dest.x,dest.y,dest.z)
local finish=now()+duo_travel_seconds*1000
local stop_distance=duo_travel_standoff or 0
while now()<finish do
    local threatened=me.in_combat()
    for _,u in ipairs(units.engaged()) do
        -- Threat history can outlive an evading enemy's combat state.
        if u.in_combat~=false or u.target then threatened=true;break end
    end
    if threatened then
        await(move.stop(),2)
        return {ok=false,error={code="travel_combat",message="Party attacked during travel"}}
    end
    if stop_distance>0 then
        local p=me.position()
        local dx,dy,dz=dest.x-p.x,dest.y-p.y,dest.z-p.z
        local length2=dx*dx+dy*dy+dz*dz
        for _,u in ipairs(units.nearby(stop_distance)) do
            local intersects=true
            if u.x and u.y and u.z and length2>0 and u.aggro_radius and u.aggro_radius>0
                and not u.elite and (not u.rank or u.rank=='normal') then
                local t=math.max(0,math.min(1,((u.x-p.x)*dx+(u.y-p.y)*dy+(u.z-p.z)*dz)/length2))
                local clearance=math.min(stop_distance,u.aggro_radius+4)
                intersects=(u.x-p.x-t*dx)^2+(u.y-p.y-t*dy)^2+(u.z-p.z-t*dz)^2<=clearance^2
            end
            if u.alive and u.attackable and u.reaction=="hostile" and u.type~="critter"
                and (not u.roles or #u.roles==0) and u.x and u.y and u.z
                and (u.x-p.x)^2+(u.y-p.y)^2+(u.z-p.z)^2<=stop_distance^2
                and dx*(u.x-p.x)+dy*(u.y-p.y)>0 and intersects then
                local stopped=await(move.stop(),2)
                if not stopped.ok then return stopped end
                return {ok=true,data={camp_staged=true,unit={guid=u.guid,entry=u.entry,
                    name=u.name,distance=u.distance},position=me.position()}}
            end
        end
    end
    local r=await(request,.3)
    if r.ok then
        if act.dist(dest.x,dest.y,dest.z)<=5 then return r end
        return {ok=false,error={code="arrival_gap",message="Outside destination tolerance"}}
    end
    if not r.error or r.error.code~="wait_timeout" then return r end
    -- A completed wait_timeout request need not yield on another await.
    wait(.1)
end
await(move.stop(),2)
return {ok=false,error={code="travel_timeout"}}

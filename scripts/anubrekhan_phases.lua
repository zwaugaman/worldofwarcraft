-- Conservative tactical memory, distinct from an observed native aura.
-- Spell.dbc 28785 -> CastTimes 14 (3000ms), Duration 387 (16000ms).
local policy={cast_ms=3000,duration_ms=16000,observation_watchdog_ms=45000}
function policy.locust(state,at_ms,casting,aura_present,exposed,native_cast_at,boss_known)
    if boss_known==nil then boss_known=true end
    local function begin(start,source,cast)
        state.started_ms=start;state.source=source;state.cycles=(state.cycles or 0)+1
        state.until_ms=start+policy.duration_ms+(cast and policy.cast_ms or 0)
        state.watchdog_ms=start+policy.observation_watchdog_ms
        state.aura_seen=false;state.aura_first_ms=nil;state.complete=false;state.ended_ms=nil
        state.known_absent_since_ms=nil
        state.end_source="requires observed aura and later known absence; cast time is advisory"
    end
    if native_cast_at and native_cast_at~=state.last_native_cast_at then
        -- The source boss schedules this cast every90s. A delayed copy from
        -- another observer must not invent a second cycle of the same spell.
        local same=state.started_ms and math.abs(native_cast_at-state.started_ms)<60000
        if not same then begin(native_cast_at,"native unit_cast_start event",true)
        elseif not state.native_cast_at then
            state.started_ms=native_cast_at;state.until_ms=math.max(state.until_ms,native_cast_at+policy.cast_ms+policy.duration_ms)
            state.watchdog_ms=native_cast_at+policy.observation_watchdog_ms
        end
        state.last_native_cast_at=native_cast_at;state.native_cast_at=native_cast_at
    elseif casting and not state.observed_cast and (not state.started_ms or state.complete) then
        begin(at_ms,"observed native cast snapshot",true)
    elseif aura_present and not state.observed_aura and (not state.started_ms or state.complete) then
        if state.started_ms and at_ms-state.started_ms<60000 then
            state.observation_error="aura reappeared after a completed phase without a new native cast"
        else begin(at_ms,"observed native aura",false) end
    end
    if aura_present and not state.aura_seen then
        state.aura_seen=true;state.aura_first_ms=at_ms
        -- START does not prove GO. The live delayed-start case observed the
        -- aura well after the advertised three-second cast had elapsed.
        state.until_ms=math.max(state.until_ms or 0,at_ms+policy.duration_ms)
    end
    state.observed_cast=casting;state.observed_aura=aura_present
    state.observed_exposure=exposed==true;state.boss_known=boss_known
    state.awaiting_aura=state.started_ms~=nil and not state.aura_seen and not state.complete
    local pending=state.started_ms~=nil and not state.complete and
        (state.awaiting_aura or not boss_known or (state.until_ms and at_ms<state.until_ms))
    if state.started_ms and not state.complete and state.aura_seen and boss_known and not casting and
        not aura_present and not state.observed_exposure and at_ms>=state.until_ms then
        state.known_absent_since_ms=state.known_absent_since_ms or at_ms
        pending=pending or at_ms-state.known_absent_since_ms<1000
    else state.known_absent_since_ms=nil end
    state.active=casting or aura_present or state.observed_exposure or pending
    if state.started_ms and not state.complete and state.watchdog_ms and at_ms>=state.watchdog_ms and state.active then
        state.observation_error="native phase end unconfirmed within45game-second observation watchdog"
    end
    if state.started_ms and not state.active and not state.complete then
        state.complete=true;state.ended_ms=at_ms
    end
    return state.active
end
function policy.begin_circuit(points,position)
    local nearest,best=1,math.huge
    for i,p in ipairs(points) do
        local dx,dy=p.x-position.x,p.y-position.y
        if dx*dx+dy*dy<best then nearest,best=i,dx*dx+dy*dy end
    end
    -- Traverse adjacent ledge vertices. A direct escape across the circle
    -- would cross the slime trench even when both endpoints are dry.
    local half=math.floor(#points/2)
    local bridge=nearest<=half and 1 or half+1
    return nearest%#points+1,(bridge+half-1)%#points+1
end
function policy.escort_point(position,center)
    -- Follow the tank from the dry inner platform, ahead in the same
    -- counterclockwise direction. R30/30 degrees keeps a R55 tank within
    -- 33 yards while leaving room for the boss following behind it.
    local angle=math.atan2(position.y-center.y,position.x-center.x)+math.pi/6
    return {x=center.x+30*math.cos(angle),y=center.y+30*math.sin(angle)}
end
function policy.escape_waypoint(points,position,boss)
    local ax,ay=position.x-boss.x,position.y-boss.y
    if ax*ax+ay*ay<.01 then ax,ay=-1,0 end
    local chosen,best=1,-math.huge
    for i,p in ipairs(points) do
        local dx,dy=p.x-position.x,p.y-position.y
        local length=math.sqrt(dx*dx+dy*dy)
        if length>2 then
            local score=(dx*ax+dy*ay)/length
            if score>best then chosen,best=i,score end
        end
    end
    return chosen
end
function policy.dry_retreat(points,position,boss,distance)
    local chosen,best=nil,math.huge
    for _,p in ipairs(points) do
        local bx,by=p.x-boss.x,p.y-boss.y
        local dx,dy=p.x-position.x,p.y-position.y
        if bx*bx+by*by>=distance*distance and dx*dx+dy*dy<best then
            chosen,best=p,dx*dx+dy*dy
        end
    end
    return chosen
end
function policy.segment_separation(a,b,unit)
    local dx,dy=b.x-a.x,b.y-a.y
    local length=dx*dx+dy*dy
    local t=length>0 and ((unit.x-a.x)*dx+(unit.y-a.y)*dy)/length or 0
    t=math.max(0,math.min(1,t))
    local x,y=a.x+t*dx-unit.x,a.y+t*dy-unit.y
    return math.sqrt(x*x+y*y)
end
function policy.escape_plans(position,boss,center,anchor)
    local plans={}
    local bx,by=position.x-boss.x,position.y-boss.y
    local separation=math.sqrt(bx*bx+by*by)
    if separation<.1 then bx,by,separation=1,0,1 end
    local minimum=math.max(0,math.min(separation,30)-.5)
    local function clamp(p)
        local x,y=p.x-center.x,p.y-center.y
        local length=math.sqrt(x*x+y*y)
        if length>37 then p={x=center.x+x/length*37,y=center.y+y/length*37} end
        return p
    end
    local function add(points,label)
        local previous,cost=position,0
        for _,p in ipairs(points) do
            if (p.x-center.x)^2+(p.y-center.y)^2>39*39 or
                    policy.segment_separation(previous,p,boss)<minimum then return end
            cost=cost+math.sqrt((p.x-previous.x)^2+(p.y-previous.y)^2)
            previous=p
        end
        if (previous.x-boss.x)^2+(previous.y-boss.y)^2<32*32 then return end
        plans[#plans+1]={points=points,label=label,distance=cost,minimum=minimum}
    end
    local destinations={clamp({x=boss.x+bx/separation*34,y=boss.y+by/separation*34})}
    if anchor then destinations[#destinations+1]=anchor end
    for i=0,15 do destinations[#destinations+1]={x=center.x+37*math.cos(i*math.pi/8),y=center.y+37*math.sin(i*math.pi/8)} end
    for _,p in ipairs(destinations) do
        add({p},"direct_away")
        for _,side in ipairs({-1,1}) do
            local middle=clamp({x=position.x-side*by/separation*8,y=position.y+side*bx/separation*8})
            add({middle,p},"tangent_escape")
        end
    end
    table.sort(plans,function(a,b) return a.distance<b.distance end)
    return plans
end
function policy.escape_route_safe(route,position,destination,boss,floor,minimum)
    local data=route and route.data
    if not route or not route.ok or not data or data.status~="verified" or data.map~=533 or
            not data.from or not data.destination or not data.waypoints or #data.waypoints<1 then
        return false,"route_unverified"
    end
    -- world.route returns dense navmesh samples, not only the caller's input
    -- vertices. Even a 34yd route can contain 141 points. Inspect the entire
    -- supported output (SDK route_validator.go caps it at 8192), never a prefix.
    if #data.waypoints>8192 then return false,"route_waypoint_limit" end
    local function finite(v) return type(v)=="number" and v==v and math.abs(v)<math.huge end
    local function close(a,b)
        return a and finite(a.x) and finite(a.y) and finite(a.z) and
            (a.x-b.x)^2+(a.y-b.y)^2+(a.z-b.z)^2<=1
    end
    if not close(data.from,position) or not close(data.destination,destination) then return false,"route_endpoint_changed" end
    local previous=position
    local smallest=math.huge
    for _,p in ipairs(data.waypoints) do
        if not finite(p.x) or not finite(p.y) or not finite(p.z) or math.abs(p.z-floor)>1.25 then return false,"route_floor_unverified" end
        smallest=math.min(smallest,policy.segment_separation(previous,p,boss))
        if smallest<minimum then return false,"route_crosses_toward_boss",smallest end
        previous=p
    end
    if not close(previous,destination) then return false,"route_prefix_only" end
    return true,nil,smallest
end
return policy

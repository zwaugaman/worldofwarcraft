-- Encounter policy for the SDK clients. Native game packets decide every result.
task.stop("concurrency_probe")
concurrency_probe_state={armed=true,done=false,actions=0,failures={},blocked={},attempts={},spellbook={},
    controller={kind="sdk_lua",autonomous=false,name="Anub'Rekhan role tactics v26"},
    suppressed={airborne=0,threat=0,offtank=0},phases={},locust={}}
task.spawn("concurrency_probe",function()
    local c,s=concurrency_probe_config,concurrency_probe_state
    local me_guid,class=me.guid(),me.class()
    local air_totem="Wrath of Air Totem"
    if c.stationary and class=="shaman" then
        wait(0)
        local resist=spells.find("Nature Resistance Totem")
        if resist then air_totem="Nature Resistance Totem" end
        s.stationary_resistance={known=resist~=nil,spell=resist and resist.id,selected=air_totem}
    end
    local deadline,last_move,last_pet,last_auto,last_target,kite_index,kite_request,kite_goal,kite_parked
    local kill_cursor
    local successful,refused,server_range={},{ },{}
    local cast_metadata,cast_cooldowns={},{}
    local ranged_clearance=9 -- the existing ranged repositioning clearance
    local auto_requested,auto_requested_ms
    local resurrection_cursor=events.seq()
    local observe_ok,observe_fn=pcall(function() return units.observe end)
    local scan_ok,scan_fn=pcall(function() return units.scan end)
    if not observe_ok then observe_fn=nil end
    if not scan_ok then scan_fn=nil end
    s.controller.observation_mode=observe_fn and scan_fn and "native cast events; cached units; rich boss at most once per game second" or "rich compatibility queries"
    local function flag(value,mask)
        return value~=nil and math.floor(value/mask)%2==1
    end
    local function cached_shape(u)
        -- Sparse cache words stay unknown; never interpret missing health as 0.
        if not u or u.health==nil or u.max_health==nil or not u.position or u.distance==nil then return nil end
        u.alive=u.health>0 and not flag(u.player_flags,0x10) and not flag(u.dynamic_flags,0x1)
        if u.unit_flags~=nil then u.in_combat=flag(u.unit_flags,0x80000) end
        u.x,u.y,u.z=u.position.x,u.position.y,u.position.z
        return u
    end
    local function unit(guid)
        if guid==me_guid then
            -- The raw self object can retain an old pose after our own walk.
            -- Current client-owned fields, rather than that object, define self.
            local health,p=me.health(),me.position()
            if health and health.current~=nil and health.max and health.max>0 and
                    p and p.x~=nil and p.y~=nil and p.z~=nil then
                return {guid=me_guid,health=health.current,max_health=health.max,alive=me.alive(),
                    in_combat=me.in_combat(),distance=0,x=p.x,y=p.y,z=p.z,observation_source="current owned self fields"}
            end
            return nil
        end
        if not observe_fn then return units.get(guid) end
        local u=cached_shape(observe_fn(guid))
        if not u then
            -- A create packet can omit zero health. The raw cache correctly
            -- keeps that absence unknown. Only a fresh, trusted self snapshot
            -- from this exact owned roster may supply the missing corpse state.
            local f=c.friend_states and c.friend_states[guid]
            local trusted=false;for _,member in ipairs(c.roster or {}) do if member==guid then trusted=true end end
            local p=me.position()
            if trusted and f and c.owner and f.owner==c.owner and f.source=="owned_player_self_snapshot" and
                type(f.observed_ms)=="number" and now()>=f.observed_ms and now()-f.observed_ms<=2000 and
                f.alive==false and f.health and f.health.current==0 and f.health.max>0 and
                f.position and f.position.map==p.map then
                local dx,dy,dz=p.x-f.position.x,p.y-f.position.y,p.z-f.position.z
                u={guid=guid,health=0,max_health=f.health.max,alive=false,in_combat=f.in_combat,
                    x=f.position.x,y=f.position.y,z=f.position.z,distance=math.sqrt(dx*dx+dy*dy+dz*dz),
                    observation_source=f.source,observed_ms=f.observed_ms}
                s.friend_death_observations=s.friend_death_observations or {}
                s.friend_death_observations[guid]={source=f.source,observed_ms=f.observed_ms}
            end
        end
        if not u then s.observation_unknown=(s.observation_unknown or 0)+1 end
        return u
    end
    local function creatures(distance)
        if not scan_fn then return units.nearby(distance) end
        local raw=scan_fn(distance)
        if not raw then s.observation_unknown=(s.observation_unknown or 0)+1; return {} end
        local all={}
        for _,observed in ipairs(raw) do
            local u=cached_shape(observed)
            if u then all[#all+1]=u end
        end
        return all
    end
    local rich_boss,last_rich_ms,last_rich_guid
    local function boss_observation()
        if not observe_fn then return units.get(c.boss) end
        local observed=unit(c.boss)
        if not observed then return nil end
        if last_rich_guid~=c.boss or not last_rich_ms or now()-last_rich_ms>=1000 then
            rich_boss=units.get(c.boss);last_rich_ms=now();last_rich_guid=c.boss
            s.rich_boss_reads=(s.rich_boss_reads or 0)+1
        end
        if rich_boss and rich_boss.guid==c.boss then
            observed.target=rich_boss.target;observed.threat_pct=rich_boss.threat_pct
            observed.casting=rich_boss.casting
        end
        return observed
    end
    local function record(entry)
        if #s.attempts<240 then s.attempts[#s.attempts+1]=entry
        else s.omitted_attempts=(s.omitted_attempts or 0)+1 end
    end
    local function aura(guid,name,mine)
        for _,a in ipairs(units.auras(guid)) do
            if a.name==name and (not mine or a.mine) then return a end
        end
        return nil
    end
    local function fraction(u)
        return u and u.health/math.max(1,u.max_health) or 1
    end
    local function pack_warning()
        if class~="hunter" or not c.pack_escort or not s.started_ms then return false end
        if c.stationary and s.locust.active and s.evacuated_cycle==s.locust.cycles then
            local observed=unit(c.boss)
            if observed and observed.distance>=30 then return false end
        end
        if s.locust.active then return true end
        -- A native cast can arrive midway through the current rotation. Read
        -- it again before a long shot/channel instead of waiting for next loop.
        for _,event in ipairs(events.query{since=s.event_start_seq or 0,types={"unit_cast_start"},last=64}) do
            local data=event.data
            if event.type=="unit_cast_start" and type(data)=="table" and data.unit and data.unit.guid==c.boss and
                data.spell==28785 and type(event.t)=="number" and event.t>=s.started_ms and now()-event.t<=5000 then
                s.native_locust_event={event=event,clock="game_ms",since_seq=s.event_start_seq}
                s.native_phase_preemption={event=event,observed_ms=now(),action="defer long hunter cast"}
                return true
            end
        end
        return false
    end
    local function cast_boundary(stage,name,target)
        -- Metadata/readiness can perform synchronous native work. Do not
        -- accumulate several such calls in one uninterrupted Lua slice.
        wait(0)
        if deadline and now()>=deadline then return false end
        s.cast_step={stage=stage,name=name,target=target,started_ms=now(),clock="game_ms",
            meaning="last entered API boundary; not a wire or CPU timing measurement"}
        return true
    end
    local function range_clear(target,minimum,name)
        local observed=unit(target)
        local distance=observed and observed.distance
        if type(distance)~="number" or distance~=distance or math.abs(distance)>=math.huge or distance<0 then distance=nil end
        if observed and observed.guid==target and observed.alive==true and distance and distance>=minimum then
            s.ranged_deferred=nil
            return true,observed,distance
        end
        s.ranged_deferred={target=target,name=name,distance=distance,minimum=minimum,
            observed_ms=now(),source="current client target observation; not server range proof"}
        return false,observed,distance
    end
    local function cast(name,target,instant,health_ceiling,no_approach,minimum_range)
        if minimum_range and not range_clear(target,minimum_range,name) then return false end
        if target==c.boss and s.boss_missing then return false end
        if refused[name] and now()-refused[name]<1200 then
            local previous=s.cast_refusals and s.cast_refusals[name]
            -- A range refusal on one enemy must not waste a fresh legal shot
            -- on another. Other refusal throttles keep their existing scope.
            if not previous or previous.code~="too_close" or previous.target==target then
                return false,previous and previous.target==target and previous.code or nil
            end
        end
        local cached=true
        -- Tank proc resets (notably Sword and Board) must still get a fresh
        -- readiness check; metadata itself is stable during this owned task.
        local cooldown_cached=c.role=="DPS" or c.role=="Healer"
        if cooldown_cached and cast_cooldowns[name] and now()<cast_cooldowns[name] then
            s.cast_cache=s.cast_cache or {metadata_hits=0,cooldown_skips=0}
            s.cast_cache.cooldown_skips=s.cast_cache.cooldown_skips+1
            return false
        end
        local spell=cached and cast_metadata[name]
        if spell then
            s.cast_cache=s.cast_cache or {metadata_hits=0,cooldown_skips=0}
            s.cast_cache.metadata_hits=s.cast_cache.metadata_hits+1
        else
            if not cast_boundary("spells.find",name,target) then return false end
            spell=spells.find(name)
            s.cast_step.finished_ms=now()
            if cached and spell then cast_metadata[name]=spell end
        end
        if not spell then s.spellbook[name]={known=false}; return false end
        s.spellbook[name]={known=true,id=spell.id,rank=spell.rank,cast_ms=spell.cast_ms}
        if pack_warning() and (spell.cast_ms or 0)>0 then
            s.suppressed.pack_warning=(s.suppressed.pack_warning or 0)+1;return false
        end
        if not cast_boundary("spells.check",name,target) then return false end
        local check=spells.check(spell.id,target)
        s.cast_step.finished_ms=now()
        if c.swarm_anchor and s.locust.active and not c.main and target~=me_guid then
            local observed=unit(target)
            if not observed or observed.distance>38 then return false end
        end
        if not check.usable and check.reason~="unit_not_infront" and check.reason~="out_of_range" and check.reason~="line_of_sight" then
            if cooldown_cached and check.reason=="cooldown" and type(check.cooldown_ms)=="number" and
                    check.cooldown_ms>0 and check.cooldown_ms<math.huge then
                -- Only a freshly observed cooldown is memoized, for at most
                -- five game seconds. Usability, power, range and targets are
                -- checked again for every actual submission.
                cast_cooldowns[name]=now()+math.min(check.cooldown_ms,5000)
            end
            local code=check.reason or "not_available"; s.blocked[code]=(s.blocked[code] or 0)+1; return false,code
        end
        local remaining=deadline and (deadline-now())/1000 or 10
        if remaining<0.1 then return false end
        if not cast_boundary(instant and target==me_guid and "spells.cast" or "act.cast",name,target) then return false end
        remaining=deadline and (deadline-now())/1000 or 10
        if remaining<0.1 then return false end
        if pack_warning() and (spell.cast_ms or 0)>0 then
            s.suppressed.pack_warning=(s.suppressed.pack_warning or 0)+1;return false
        end
        if health_ceiling then
            -- A potion, heal or Last Stand update can arrive during helper
            -- yields. Recheck immediately before the native submission.
            local health=me.health()
            if health.current/math.max(1,health.max)>=health_ceiling then
                s.reactive_defense_cancelled=s.reactive_defense_cancelled or {}
                s.reactive_defense_cancelled[name]={observed_ms=now(),health=health,threshold=health_ceiling}
                return false
            end
        end
        local start=now()
        if minimum_range and not range_clear(target,minimum_range,name) then return false end
        local outcome
        if instant and target==me_guid then
            outcome=await(spells.cast(spell.id,target),math.min(3,remaining))
        else
            local key=tostring(spell.id)..":"..target
            -- An advisory hostile range must not relocate a valid friendly heal.
            -- After a real range refusal, opt into one bounded movement correction.
            local approach=not no_approach and not (c.swarm_anchor and s.locust.active) and
                not (c.stationary and c.role=="Tank" and not c.main and s.guard_control and target==s.guard_control.target) and
                not (c.stationary and c.arena_center and c.role=="DPS" and class~="rogue") and (not check.usable or server_range[key]==true)
            outcome=act.cast(spell.id,target,{approach=approach,max_move_yards=8,max_time_s=math.min(6,remaining)})
            if outcome.ok then server_range[key]=nil
            elseif outcome.error and (outcome.error.code=="out_of_range" or outcome.error.code=="line_of_sight") then server_range[key]=true end
        end
        s.cast_step.finished_ms=now()
        record({at_ms=start,elapsed_ms=now()-start,name=name,spell=spell.id,rank=spell.rank,target=target,check=check,outcome=outcome,
            position=me.position(),power=me.power()})
        if outcome.ok then s.actions=s.actions+1; successful[name]=now(); return true end
        local code=(outcome.error or {}).code or "unknown"
        if c.role=="DPS" and class~="rogue" and (code=="move_limit" or code=="out_of_range") then s.reposition_target=target end
        s.failures[code]=(s.failures[code] or 0)+1; refused[name]=now()
        s.cast_refusals=s.cast_refusals or {}
        s.cast_refusals[name]={target=target,code=code,observed_ms=now()}
        return false,code
    end
    local function refresh(name,target,seconds)
        local a=aura(target,name,true)
        if not a or (a.seconds_left and a.seconds_left<seconds) then return cast(name,target) end
        return false
    end
    local function cast_area(name,point)
        local spell=spells.find(name)
        if not spell or me.casting() or not spells.check(spell.id).usable then return false end
        local remaining=deadline and (deadline-now())/1000 or 5
        if remaining<.1 then return false end
        if me.moving() then
            local stopped=await(move.stop(),1)
            if not stopped.ok then return false end
        end
        local started=now()
        local outcome=await(spells.cast_at(spell.id,point.x,point.y,c.floor_z),math.min(5,remaining))
        record({at_ms=started,elapsed_ms=now()-started,op="spells.cast_at",name=name,spell=spell.id,
            destination={x=point.x,y=point.y,z=c.floor_z},outcome=outcome,
            acknowledgement="cast activation; channel completion is separate"})
        if outcome.ok then s.actions=s.actions+1;return true end
        local code=outcome.error and outcome.error.code or "unknown"
        s.failures[code]=(s.failures[code] or 0)+1
        return false
    end
    local function potion(entry)
        if s.potion_used or not items.find(entry) then return false end
        local result=await(items.use(entry),3)
        record({at_ms=now(),op="items.use",entry=entry,outcome=result})
        if result.ok then s.potion_used=true; return true end
        return false
    end
    local function move_to(x,y,z)
        local started=now()
        local r=await(move.to(x,y,z),math.min(12,math.max(.1,(deadline-now())/1000)))
        record({at_ms=started,elapsed_ms=now()-started,op="move.to",destination={x=x,y=y,z=z},outcome=r,position=me.position()})
        if not r.ok then
            s.failures[r.error.code]=(s.failures[r.error.code] or 0)+1
            await(move.stop(),2)
        end
        last_move=now()
        return r.ok
    end
    local function airborne()
        return me.position().z>c.floor_z+3
    end
    local function stationary_grounded(p,stage)
        -- Impale can arrive after the outer airborne guard or during a route
        -- request. An elevated origin does not establish an unreachable floor.
        if p.z>c.floor_z+1.25 then
            s.suppressed.airborne=s.suppressed.airborne+1
            s.movement_deferred={stage=stage,code="above_platform_wait_for_landing",observed_ms=now(),
                position={map=p.map,x=p.x,y=p.y,z=p.z},source="current owned pose; landing not yet observed"}
            return false
        end
        if p.z<c.floor_z-1.25 then
            s.movement_error={stage=stage,code="current_pose_below_platform",position=p,observed_ms=now()}
            return false
        end
        return true
    end
    local function retreat(boss,distance)
        local p=me.position(); local dx,dy=p.x-boss.x,p.y-boss.y
        local length=math.sqrt(dx*dx+dy*dy)
        if length<1 then dx,dy,length=-1,0,1 end
        combat.stop(); spells.stop_auto_repeat()
        last_auto,auto_requested,last_pet=nil,nil,nil
        if me.pet() then pet.follow() end
        local x,y=boss.x+dx/length*distance,boss.y+dy/length*distance
        local ground=world.ground_z(x,y,c.floor_z)
        if not ground or math.abs(ground-c.floor_z)>1.25 then
            local dry=anubrekhan_phase_policy.dry_retreat(c.kite,p,boss,distance)
            if not dry then s.failures.no_dry_retreat=(s.failures.no_dry_retreat or 0)+1; return false end
            x,y=dry.x,dry.y
        end
        return move_to(x,y,c.floor_z)
    end
    local function stationary_escape(boss,cycle)
        local p=me.position()
        if not stationary_grounded(p,"stationary_escape") then return false end
        local distance=math.sqrt((p.x-boss.x)^2+(p.y-boss.y)^2)
        local state=s.stationary_escape
        if not state or state.cycle~=cycle then state={cycle=cycle,checks=0};s.stationary_escape=state end
        state.observed_ms=now();state.separation=distance
        if distance>=30 then state.ready=true;state.source="current owned pose already outside retreat buffer";return true end
        local plans=anubrekhan_phase_policy.escape_plans(p,boss,c.arena_center,c.swarm_anchor)
        for _,plan in ipairs(plans) do
            if state.checks>=3 then break end
            p=me.position()
            if not stationary_grounded(p,"stationary_escape") then return false end
            local points={}
            for _,point in ipairs(plan.points) do points[#points+1]={x=point.x,y=point.y,z=c.floor_z} end
            local basis={observed_ms=now(),origin={x=p.x,y=p.y,z=p.z},destination=points[#points],
                boss={guid=boss.guid,x=boss.x,y=boss.y,z=boss.z},
                source="captured owned origin and observed boss used for this static route check"}
            state.route_requests=(state.route_requests or 0)+1
            local route=await(world.route(points,{map=533}),math.min(3,math.max(.1,(deadline-now())/1000)))
            local current=me.position()
            local grounded=stationary_grounded(current,"stationary_escape")
            local shifted=(current.x-p.x)^2+(current.y-p.y)^2+(current.z-p.z)^2>1
            if not grounded or shifted then
                state.last_error=not grounded and "pose_not_grounded_after_route" or "route_origin_changed"
                record({at_ms=now(),op="stationary_escape_route",label=plan.label,accepted=false,
                    reason=state.last_error,outcome=route,position=current,basis=basis})
                return false
            end
            -- Count grounded geometry checks, retaining all actual requests
            -- separately. A knock-up must not consume the rejection budget.
            state.checks=state.checks+1
            local minimum=math.max(0,math.min(math.sqrt((p.x-boss.x)^2+(p.y-boss.y)^2),30)-.5)
            local safe,reason,gap=anubrekhan_phase_policy.escape_route_safe(route,p,points[#points],boss,c.floor_z,minimum)
            record({at_ms=now(),op="stationary_escape_route",label=plan.label,minimum=minimum,
                smallest_separation=gap,accepted=safe,reason=reason,outcome=route,basis=basis})
            state.last_route={accepted=safe,reason=reason,smallest_separation=gap,label=plan.label}
            if safe then
                for _,point in ipairs(points) do
                    local fresh=boss_observation()
                    local current=me.position()
                    if not stationary_grounded(current,"stationary_escape") then
                        state.checks=math.max(0,state.checks-1);state.last_error="pose_not_grounded_before_leg";return false
                    end
                    local current_gap=fresh and math.sqrt((current.x-fresh.x)^2+(current.y-fresh.y)^2)
                    if not fresh or anubrekhan_phase_policy.segment_separation(current,point,fresh)<math.max(0,math.min(current_gap,30)-.5) then
                        state.last_error="boss_moved_into_escape_segment";return false
                    end
                    if not move_to(point.x,point.y,point.z) then
                        local grounded=stationary_grounded(me.position(),"stationary_escape")
                        if not grounded then state.checks=math.max(0,state.checks-1) end
                        state.last_error=not grounded and "airborne_deferred" or "escape_move_refused";return false
                    end
                end
                local fresh=boss_observation();p=me.position()
                state.arrival={position=p,boss=fresh,observed_ms=now()}
                if not stationary_grounded(p,"stationary_escape") then
                    state.checks=math.max(0,state.checks-1);state.last_error="arrival_not_grounded";return false
                end
                state.ready=fresh and (p.x-fresh.x)^2+(p.y-fresh.y)^2>=30*30 or false
                if state.ready then return true end
                state.last_error="arrival_separation_unconfirmed";return false
            end
        end
        if not stationary_grounded(me.position(),"stationary_escape") then return false end
        s.movement_error={stage="stationary_escape",code="no_verified_dry_escape_route",checks=state.checks,
            observed_ms=now(),position=me.position(),boss=boss}
        return false
    end
    local function stationary_anchor(boss)
        if not boss then return {ok=false,reason="boss_pose_unknown"} end
        local destination={x=c.anchor.x,y=c.anchor.y,z=c.floor_z}
        if (destination.x-boss.x)^2+(destination.y-boss.y)^2<18*18 then
            return {ok=false,reason="anchor_occupied_by_boss"}
        end
        local p=me.position()
        if not stationary_grounded(p,"stationary_anchor") then return {ok=false,reason="pose_not_grounded"} end
        if (p.x-destination.x)^2+(p.y-destination.y)^2<=1 then return {ok=true,source="already at dry stationary anchor"} end
        if s.anchor_check_ms and now()-s.anchor_check_ms<2000 then return {ok=false,reason="anchor_recheck_bounded"} end
        s.anchor_check_ms=now()
        local route=await(world.route({destination},{map=533}),math.min(3,math.max(.1,(deadline-now())/1000)))
        local current=me.position()
        if not stationary_grounded(current,"stationary_anchor") then
            record({at_ms=now(),op="stationary_anchor_route",accepted=false,reason="pose_not_grounded_after_route",outcome=route})
            return {ok=false,reason="pose_not_grounded_after_route"}
        end
        if (current.x-p.x)^2+(current.y-p.y)^2+(current.z-p.z)^2>1 then
            record({at_ms=now(),op="stationary_anchor_route",accepted=false,reason="route_origin_changed",outcome=route})
            return {ok=false,reason="route_origin_changed"}
        end
        local gap=math.sqrt((p.x-boss.x)^2+(p.y-boss.y)^2)
        local safe,reason=anubrekhan_phase_policy.escape_route_safe(route,p,destination,boss,c.floor_z,math.max(0,math.min(gap,15)-.5))
        record({at_ms=now(),op="stationary_anchor_route",accepted=safe,reason=reason,outcome=route})
        if not safe then return {ok=false,reason=reason} end
        local moved=move_to(destination.x,destination.y,destination.z)
        local actual=me.position()
        if not stationary_grounded(actual,"stationary_anchor") then return {ok=false,reason="arrival_not_grounded"} end
        if moved and ((actual.x-c.arena_center.x)^2+(actual.y-c.arena_center.y)^2>39*39 or math.abs(actual.z-c.floor_z)>1.25) then
            s.movement_error={stage="stationary_anchor",code="arrival_left_dry_platform",position=actual,observed_ms=now()}
            return {ok=false,reason="arrival_left_dry_platform"}
        end
        return {ok=moved,source="dry stationary anchor; spell range is a separate postcondition"}
    end
    local function lowest_friend()
        local lowest,lowest_fraction=nil,1.01
        local all={}
        -- A locally rejected distant patient must not starve an injured tank
        -- inside this caster's stationary Swarm/post-Swarm range. Readiness/LOS and the
        -- native result remain separate checks in cast().
        local limit=c.stationary and c.role=="Healer" and (s.locust.active or (s.locust.cycles or 0)>0) and 38 or nil
        local selection=limit and {observed_ms=now(),maximum_distance=limit,excluded={}} or nil
        if c.roster then
            for _,guid in ipairs(c.roster) do
                local observed=unit(guid)
                if observed then all[#all+1]=observed end
            end
        else
            all={unit(me_guid)}
            for _,member in ipairs((group.info() or {}).members or {}) do all[#all+1]=unit(member.guid) end
        end
        for _,u in ipairs(all) do
            if u and u.alive then
                local f=fraction(u)
                local priority=f-(u.guid==c.main_guid and 0.15 or u.guid==c.off_guid and 0.08 or 0)
                local in_range=not limit or type(u.distance)=="number" and u.distance==u.distance and u.distance>=0 and u.distance<=limit
                if in_range then
                    if priority<lowest_fraction then lowest,lowest_fraction=u,priority end
                elseif selection then
                    selection.excluded[#selection.excluded+1]={guid=u.guid,distance=u.distance,
                        fraction=f,reason=type(u.distance)=="number" and "outside_stationary_heal_range" or "distance_unknown"}
                end
            end
        end
        if selection then selection.selected=lowest and lowest.guid;s.healing_selection=selection end
        return lowest
    end
    local function maintain_pet(target)
        local p=pet.info()
        if not p then return end
        if last_pet~=target then
            for _,spell in ipairs(p.spells or {}) do
                if spell.name=="Growl" then pet.autocast(spell.id,false)
                elseif spell.name=="Bite" or spell.name=="Claw" or spell.name=="Waterbolt" or spell.name=="Shadow Bite" then pet.autocast(spell.id,true) end
            end
            combat.pet_attack(target); last_pet=target
        end
    end
    local function swarm_defense()
        local previous=s.swarm_defensive
        if not previous or previous.cycle~=s.locust.cycles then
            previous={cycle=s.locust.cycles,requested_ms=now(),by_name={}}
            s.swarm_defensive=previous
        end
        local function completed(row)
            if not row.outcome and row.id then
                local outcome=result(row.id)
                if outcome and outcome.ok~=nil then row.outcome=outcome end
            end
            if row.outcome and not row.recorded then
                row.recorded=true
                record({at_ms=row.requested_ms,completed_ms=now(),op="swarm_defensive_result",
                    name=row.name,request_id=row.id,outcome=row.outcome})
                if row.outcome.ok then s.actions=s.actions+1 end
            end
            if previous.id==row.id then previous.outcome=row.outcome end
        end
        for _,slot in pairs(previous.by_name) do for _,row in ipairs(slot.attempts) do completed(row) end end
        -- Locust exposure can pacify the tank: the saved Last Stand refusal
        -- proves that a low-health reactive cast can be too late. Queue the
        -- eligible instant defenses in the native cast prelude instead.
        if units.has_aura(me_guid,28786) or units.has_aura(c.boss,28785) then
            previous.prelude_closed=true;return false
        end
        if previous.last_check and now()-previous.last_check<200 then return true end
        wait(0)
        if units.has_aura(me_guid,28786) or units.has_aura(c.boss,28785) then
            previous.prelude_closed=true;return false
        end
        previous.last_check=now()
        local queued,pending=false,false
        for _,name in ipairs({"Shield Wall","Last Stand"}) do
            local slot=previous.by_name[name] or {attempts={}}
            previous.by_name[name]=slot
            local last=slot.attempts[#slot.attempts]
            local retry=not last
            if last then
                completed(last)
                local code=last.outcome and last.outcome.error and last.outcome.error.code
                retry=last.outcome and last.outcome.ok==false and #slot.attempts<2 and
                    (code=="not_ready" or code=="cooldown") and now()-last.requested_ms>=250
                pending=pending or not last.outcome
            end
            if retry then
                local spell=spells.find(name)
                local check=spell and spells.check(spell.id,me_guid)
                slot.check=check;slot.observed_ms=now()
                if spell and check.usable then
                    local at=now();local request=spells.cast(spell.id,me_guid)
                    local row={id=request.id,name=name,requested_ms=at,outcome=request.ok~=nil and request or nil}
                    slot.attempts[#slot.attempts+1]=row
                    if not previous.id then previous.id=row.id;previous.name=name;previous.requested_ms=at end
                    record({at_ms=at,op="swarm_defensive_requested",name=name,request_id=row.id,attempt=#slot.attempts})
                    completed(row);queued=true
                elseif check and (check.reason=="server_not_ready" or check.reason=="casting" or
                        check.reason=="cooldown" and (check.cooldown_ms or math.huge)<=3000) then
                    pending=true
                end
            end
        end
        return queued or pending
    end
    -- BEGIN owned recovery rebuff
    local function recovery_rebuff(swarm,own_hp)
        local group,name
        if class=="priest" then group,name="fortitude","Power Word: Fortitude"
        elseif class=="druid" then group,name="mark","Mark of the Wild"
        elseif class=="paladin" and c.role=="Tank" then group,name="sanctuary","Blessing of Sanctuary"
        elseif class=="paladin" then group,name="kings","Blessing of Kings"
        else return false end
        local function number(v) return type(v)=="number" and v==v and math.abs(v)<9e15 end
        local function valid(f)
            local t=now()
            return type(f)=="table" and concurrency_probe_owner==c.owner and s.owner==c.owner and f.owner==c.owner
                and f.schema==1 and f.source=="owned_mt_self_auras" and f.clock=="game_ms"
                and f.main_guid==c.main_guid and f.alive==true and type(f.recovery_id)=="string"
                and number(f.recovery) and f.recovery>=1 and f.recovery==math.floor(f.recovery)
                and number(f.started_ms) and number(s.started_ms) and math.abs(f.started_ms-s.started_ms)<=2000
                and number(f.first_observed_ms) and number(f.observed_ms) and number(f.expires_ms)
                and number(f.request_until_ms) and number(f.window_until_ms)
                and f.started_ms<=f.first_observed_ms and f.first_observed_ms<=f.observed_ms
                and f.observed_ms<=t and t<=f.expires_ms and f.expires_ms<=f.observed_ms+2500
                and f.expires_ms<=f.window_until_ms and f.request_until_ms<=f.first_observed_ms+20000
                and f.window_until_ms<=f.first_observed_ms+35000
                and type(f.health)=="table" and number(f.health.current) and number(f.health.max)
                and f.health.max>0 and f.health.current>0 and f.health.current<=f.health.max
                and type(f.position)=="table" and number(f.position.x) and number(f.position.y) and number(f.position.z)
                and type(f.auras)=="table" and #f.auras>0 and type(f.missing)=="table" and type(f.equivalents)=="table"
                and type(f.equivalents[group])=="table"
        end
        local function member(ids,id)
            for _,value in ipairs(ids) do if value==id then return true end end
            return false
        end
        local function effect(f,ids,caster)
            local equivalent
            for _,a in ipairs(f.auras) do
                if a.harmful==false and member(ids,a.spell) and (a.seconds_left==nil or number(a.seconds_left) and a.seconds_left>0) then
                    if caster and a.caster and a.caster.guid==caster then return a end
                    equivalent=equivalent or a
                end
            end
            return equivalent
        end
        local state=s.recovery_buffs
        if not state then
            if not valid(c.mt_recovery) then return false end
            state={attempts={},latest_recovery=0};s.recovery_buffs=state
        end
        local q=state.active
        if q and q.request_id and not q.outcome then
            local value=result(q.request_id)
            if value and value.id==q.request_id and value.ok~=nil then
                q.outcome=value
                if value.ok==true then s.actions=s.actions+1 end
                record({at_ms=q.requested_ms,completed_ms=now(),op="recovery_rebuff_result",request_id=q.request_id,
                    recovery=q.recovery,target=q.target,outcome=value,meaning="request outcome; MT-self aura is separate"})
            end
        end
        local f=c.mt_recovery
        if q and valid(f) and f.recovery_id==q.recovery_id and f.observed_ms>q.requested_ms then
            local observed=effect(f,q.equivalents,me_guid)
            local own=observed and observed.caster and observed.caster.guid==me_guid or false
            if observed and (not q.effect_observed_ms or own and not q.own_effect_observed) then
                q.effect_observed_ms=q.effect_observed_ms or f.observed_ms;q.effect=observed
                q.own_effect_observed=own
                if own then q.own_effect_observed_ms=f.observed_ms end
                q.done=true;q.state=f.observed_ms>q.observe_until and "aura_observed_after_budget"
                    or q.own_effect_observed and "own_mt_aura_observed" or "equivalent_mt_aura_observed"
                record({at_ms=now(),op="recovery_rebuff_aura",recovery=q.recovery,target=q.target,
                    request_id=q.request_id,source=f.source,observed_ms=f.observed_ms,own_caster=q.own_effect_observed,
                    aura=observed,state=q.state})
            end
        end
        if q and not q.done and now()>=q.observe_until then
            q.done=true;q.state="mt_aura_unconfirmed";q.ended_ms=now()
            record({at_ms=now(),op="recovery_rebuff_end",request_id=q.request_id,recovery=q.recovery,state=q.state})
        end
        -- Observing an instant buff's result must not consume later healing ticks.
        if not valid(f) or f.recovery<state.latest_recovery then return false end
        state.latest_recovery=f.recovery
        if state.attempts[f.recovery_id] then return false end
        if q then
            local code=q.outcome and q.outcome.error and q.outcome.error.code
            local unresolved=not q.outcome or code=="timeout" or code=="wait_timeout" or code=="cast_timeout"
            if unresolved and not q.own_effect_observed then
                state.blocked_recovery=f.recovery;return false
            end
        end
        if now()>f.request_until_ms or f.missing[group]~=true or effect(f,f.equivalents[group])
            or swarm or own_hp<.8 or f.health.current/f.health.max<.8 or me.casting() then return false end
        if state.checked_ms and now()-state.checked_ms<1000 then return false end
        state.checked_ms=now()
        wait(0)
        local spell=spells.find(name)
        if not spell or not member(f.equivalents[group],spell.id) then return false end
        wait(0)
        local check=spells.check(spell.id,f.main_guid)
        state.last_check={at_ms=now(),name=name,spell=spell.id,target=f.main_guid,check=check,recovery=f.recovery}
        if check.usable~=true or check.target_valid~=true or check.in_sight~=true or check.cooldown_ms~=0
            or not number(check.range_yards) or check.range_yards<=0 or not number(check.power_needed) then return false end
        local p=me.position();local target=f.position
        if not p or not number(p.x) or not number(p.y) or not number(p.z) then return false end
        local distance=math.sqrt((p.x-target.x)^2+(p.y-target.y)^2+(p.z-target.z)^2)
        if distance>check.range_yards then return false end
        wait(0)
        local power=me.power();local health=me.health()
        if not health or not number(health.current) or not number(health.max) or health.max<=0 or health.current/health.max<.8 then return false end
        if not power or power.type~="mana" or not number(power.current) or power.current<check.power_needed
            or c.mt_recovery~=f or not valid(f) or now()>f.request_until_ms or me.casting() then return false end
        q={recovery=f.recovery,recovery_id=f.recovery_id,target=f.main_guid,group=group,name=name,spell=spell.id,
            requested_ms=now(),observe_until=math.min(now()+15000,f.window_until_ms),equivalents=f.equivalents[group],
            initial_mt_observed_ms=f.observed_ms,initial_check=check,done=false}
        state.attempts[f.recovery_id]=q;state.active=q
        local ok,request=pcall(function()
            local submitted=spells.cast(spell.id,f.main_guid)
            return submitted
        end)
        if ok then
            q.request=request
            q.request_id=type(request)=="table" and number(request.id) and request.id>0 and request.id==math.floor(request.id) and request.id or nil
        else q.request_error=tostring(request) end
        if not q.request_id then q.identity_unconfirmed=true end
        record({at_ms=q.requested_ms,op="recovery_rebuff_requested",recovery=q.recovery,target=q.target,
            spell=q.spell,request_id=q.request_id,request=q.request,request_error=q.request_error})
        return true
    end
    -- END owned recovery rebuff

    local function stationary_protection(swarm,cycle,own_hp)
        if not c.stationary or not swarm or c.role~="Healer" then return false end
        local previous=s.stationary_support
        if previous and previous.cycle==cycle then
            if not previous.outcome then
                local outcome=result(previous.request_id)
                if outcome and outcome.ok~=nil then
                    previous.outcome=outcome
                    record({at_ms=previous.requested_ms,completed_ms=now(),op="stationary_support_result",
                        request_id=previous.request_id,spell=previous.spell,target=previous.target,outcome=outcome})
                    if outcome.ok then s.actions=s.actions+1 end
                end
            end
            return false
        end
        local tank=unit(c.main_guid)
        if own_hp<=.8 or not tank or not tank.alive or fraction(tank)>=.55 then return false end
        local name=class=="priest" and cycle%2==0 and "Guardian Spirit" or
            class=="paladin" and cycle%2==1 and "Hand of Sacrifice"
        if not name then return false end
        local spell=spells.find(name)
        if not spell or not spells.check(spell.id,c.main_guid).usable then return false end
        local request=spells.cast(spell.id,c.main_guid)
        s.stationary_support={cycle=cycle,name=name,spell=spell.id,target=c.main_guid,
            request_id=request.id,requested_ms=now()}
        record({at_ms=now(),op="stationary_support_requested",name=name,spell=spell.id,
            target=c.main_guid,request_id=request.id})
        return true
    end
    local function accept_resurrection()
        local latest
        for _,event in ipairs(events.query{since=resurrection_cursor,types={"resurrect_offered"},last=1}) do
            if not latest or event.seq>latest.seq then latest=event end
        end
        if latest then
            local event=latest
            resurrection_cursor=event.seq
            local offer=event.data or {}
            local trusted=false
            for _,guid in ipairs(c.roster or {c.main_guid,c.off_guid}) do
                if offer.from and offer.from.guid==guid then trusted=true end
            end
            if trusted and offer.sickness==false and event.t>=s.started_ms then
                local outcome=await(death.accept_res(),math.min(5,math.max(.1,(deadline-now())/1000)))
                record({at_ms=now(),op="death.accept_res",offer=event,outcome=outcome})
                s.last_resurrection_offer=event
            end
        end
    end
    local function native_kill()
        for _,event in ipairs(events.query{since=kill_cursor,types={"kill","party_kill","unit_cast_start"},last=100}) do
            if type(event.seq)=="number" then kill_cursor=math.max(kill_cursor,event.seq) end
            local victim=type(event.data)=="table" and event.data.victim
            local caster=type(event.data)=="table" and event.data.unit
            if event.type=="unit_cast_start" and caster and caster.guid==c.boss and event.data.spell==28785 and
                type(event.t)=="number" and event.t>=s.started_ms then
                s.native_locust_event={event=event,clock="game_ms",since_seq=s.event_start_seq}
            end
            if event.type=="unit_cast_start" and caster and caster.guid==c.boss and event.data.spell==28783 and
                type(event.t)=="number" and event.t>=s.started_ms then s.native_impale_event=event end
            if (event.type=="kill" or event.type=="party_kill") and type(victim)=="table" and
                victim.guid==c.boss and victim.entry==15956 and type(event.t)=="number" and event.t>=s.started_ms then
                s.native_kill={event=event,clock="game_ms",since_seq=s.event_start_seq}
                return true
            end
        end
        return false
    end
    local last_melee_scan=-math.huge
    local function boss_melee_on_other()
        if now()-last_melee_scan>=1000 then
            last_melee_scan=now()
            local ok,rows=pcall(function() return combat.log(math.max(s.started_ms,now()-3000)) end)
            if ok and type(rows)=="table" then
                for _,row in ipairs(rows) do
                    if row.kind=="melee" and row.src and row.src.guid==c.boss and row.dst and
                        type(row.t)=="number" and row.t>=s.started_ms and row.t<=now() then
                        local trusted=false
                        for _,guid in ipairs(c.roster or {c.main_guid,c.off_guid}) do
                            if row.dst.guid==guid then trusted=true end
                        end
                        if trusted and (not s.boss_melee or row.t>=s.boss_melee.t) then
                            s.boss_melee={t=row.t,boss=c.boss,target=row.dst.guid,source="native combat.log melee; game_ms"}
                        end
                    end
                end
            else s.boss_melee_observation_error=ok and "combat.log returned no table" or tostring(rows) end
        end
        return s.boss_melee and s.boss_melee.boss==c.boss and now()-s.boss_melee.t<=3000 and s.boss_melee.target~=c.main_guid
    end
    local guard_scan_ms=-math.huge
    local guard_contacts={}
    local guard_boss_control
    local function native_guard_contacts()
        if now()-guard_scan_ms>=500 then
            guard_scan_ms=now()
            wait(0)
            local ok,rows=pcall(function() return combat.log(math.max(s.started_ms,now()-4000)) end)
            if ok and type(rows)=="table" then
                for _,row in ipairs(rows) do
                    if row.kind=="melee" and row.src and row.src.guid==c.boss and row.src.entry==15956 and row.dst and
                            type(row.t)=="number" and row.t>=s.started_ms and row.t<=now() and
                            (not guard_boss_control or row.t>=guard_boss_control.t) then
                        guard_boss_control={victim=row.dst.guid,t=row.t,source="native boss melee; game_ms"}
                    end
                    if row.kind=="melee" and row.src and row.src.guid and row.src.entry==16573 and row.dst and
                            type(row.t)=="number" and row.t>=s.started_ms and row.t<=now() then
                        local trusted=row.dst.guid==me_guid
                        for _,guid in ipairs(c.roster or {}) do if row.dst.guid==guid then trusted=true end end
                        local previous=guard_contacts[row.src.guid]
                        if trusted and (not previous or row.t>=previous.t) then
                            guard_contacts[row.src.guid]={t=row.t,guard=row.src.guid,victim=row.dst.guid,
                                source="native combat.log melee; game_ms"}
                        end
                    end
                end
            else s.guard_observation_error=ok and "combat.log returned no table" or tostring(rows) end
        end
        local fresh={}
        for guid,contact in pairs(guard_contacts) do
            if now()>=contact.t and now()-contact.t<=4000 then fresh[guid]=contact end
        end
        return fresh
    end
    local function guard_rescue_choice(guards)
        local contacts=native_guard_contacts()
        local selected,priority
        for _,guard in ipairs(guards) do
            local contact=contacts[guard.guid]
            local victim=contact and contact.victim~=me_guid and unit(contact.victim) or nil
            if victim and victim.alive then
                local score=fraction(victim)
                if not priority or score<priority then selected,priority=guard,score end
            end
        end
        selected=selected or guards[1]
        s.guard_choice={observed_ms=now(),target=selected and selected.guid,rescue=priority~=nil,
            contact=selected and contacts[selected.guid],source="all engaged Guards; exact native melee victims"}
        return selected
    end
    -- BEGIN verified boss finish policy
    local function finish_boss(boss,guards,scarabs)
        if not c.stationary or c.role~="DPS" or not boss or type(boss.health)~="number" or type(boss.max_health)~="number" or
                boss.max_health<=0 or fraction(boss)>.30 or #guards==0 or #scarabs>=3 or
                type(c.main_guid)~="string" or type(c.off_guid)~="string" then return false end
        local main,off=unit(c.main_guid),unit(c.off_guid)
        if not main or not main.alive or not off or not off.alive then return false end
        local ok,rows=pcall(function() return combat.log(math.max(s.started_ms,now()-4000)) end)
        if not ok or type(rows)~="table" then return false end
        local latest={}
        for _,row in ipairs(rows) do
            if type(row)=="table" and row.kind=="melee" and row.spell==nil and type(row.src)=="table" and type(row.src.guid)=="string" and row.src.entry==16573 and
                    type(row.t)=="number" and row.t>=s.started_ms and row.t<=now() and now()-row.t<=4000 then
                local old=latest[row.src.guid]
                if not old or row.t>=old.t then latest[row.src.guid]=row end
            end
        end
        local evidence={}
        for _,guard in ipairs(guards) do
            local row=latest[guard.guid];local victim=row and type(row.dst)=="table" and row.dst.guid
            if victim~=c.main_guid and victim~=c.off_guid then return false end
            evidence[guard.guid]={victim=victim,t=row.t,source="latest native Guard melee; game_ms"}
        end
        s.finish_burn={boss=boss.guid,health=boss.health,max_health=boss.max_health,
            guards=evidence,observed_ms=now(),threshold=.30,source="low boss health and native Guard contact on living tanks"}
        return true
    end
    local function execute_target(target,u,submit)
        if c.role~="DPS" or not u or u.guid~=target or type(u.health)~="number" or type(u.max_health)~="number" or u.max_health<=0 or u.health<=0 or
                not (target==c.boss or u.entry==16573) then return false end
        submit=submit or cast
        if class=="warlock" and fraction(u)<=.25 then return submit("Drain Soul",target)
        elseif class=="hunter" and fraction(u)<=.20 then return submit("Kill Shot",target) end
        return false
    end
    -- END verified boss finish policy
    -- BEGIN anchored rogue contact
    local function rogue_contact(target,swarm,maximum)
        if class~="rogue" then return true end
        if not swarm or not c.swarm_anchor then s.rogue_contact_hold=nil;return true end
        local observed=unit(target)
        local distance=observed and observed.distance
        local known=type(distance)=="number" and distance==distance and distance>=0 and distance<math.huge
        if observed and observed.guid==target and observed.alive==true and known and distance<=maximum then
            s.rogue_contact_hold=nil;return true
        end
        local previous=s.rogue_contact_hold
        local cycle=s.locust and s.locust.cycles
        local same=previous and previous.target==target and previous.cycle==cycle
        local hold=same and previous or {target=target,cycle=cycle,started_ms=now()}
        hold.observed_ms=now();hold.distance=known and distance or nil;hold.maximum=maximum
        hold.source="current client contact observation; anchored Swarm movement remains disabled"
        s.rogue_contact_hold=hold
        if not same then hold.stop_request=combat.stop() end
        return false
    end
    -- END anchored rogue contact
    -- BEGIN range-aware hunter targeting
    local function hunter_target(target,guards,scarabs)
        if class~="hunter" or c.role~="DPS" then return target,target end
        local previous=s.hunter_target_choice
        s.hunter_target_choice=nil
        local preferred=unit(target)
        local function finite(n) return type(n)=="number" and n==n and math.abs(n)<math.huge end
        if not preferred or preferred.guid~=target or preferred.alive~=true or preferred.in_combat~=true or not finite(preferred.distance) or
                preferred.distance>=ranged_clearance then return target,target end
        local peers=preferred.entry==16573 and guards or preferred.entry==16698 and scarabs or {}
        local ordered={}
        if previous and previous.priority==target then
            for _,candidate in ipairs(peers) do
                if candidate.guid==previous.ranged then ordered[1]=candidate;break end
            end
        end
        for _,candidate in ipairs(peers) do
            if not ordered[1] or candidate.guid~=ordered[1].guid then ordered[#ordered+1]=candidate end
        end
        local choice={priority=target,pet=target,ranged=target,observed_ms=now(),
            reason="no_usable_same_priority_peer",clearance=ranged_clearance}
        s.hunter_target_choice=choice
        for _,candidate in ipairs(ordered) do
            if type(candidate.guid)=="string" and candidate.guid~="" and candidate.guid~=target and candidate.entry==preferred.entry and candidate.alive==true and
                    candidate.in_combat==true and finite(candidate.distance) and candidate.distance>=ranged_clearance then
                if not cast_boundary("spells.check","Auto Shot",candidate.guid) then return target,target end
                local check=spells.check(75,candidate.guid)
                if check and check.usable==true and check.target_valid==true and check.in_sight==true and
                        finite(check.distance_yards) and check.distance_yards>=ranged_clearance and
                        finite(check.range_yards) and check.distance_yards<=check.range_yards and
                        check.nominal_range_exceeded~=true then
                    choice.ranged=candidate.guid;choice.check=check;choice.reason="usable_same_priority_peer"
                    return candidate.guid,target
                end
            end
        end
        return target,target
    end
    -- END range-aware hunter targeting
    local function stationary_guard_wait(guard,own_hp,power)
        local state=s.guard_control
        if not state or state.target~=guard.guid then
            state={target=guard.guid,started_ms=now(),source="stationary add tank; native contact and cached distance"}
            s.guard_control=state
        end
        local contact=native_guard_contacts()[guard.guid]
        state.contact=contact
        state.observed_ms=now();state.distance=guard.distance
        if own_hp<.5 and cast("Divine Protection",me_guid,true) then return true end
        if contact and contact.victim~=me_guid then
            if cast("Hand of Reckoning",guard.guid) then
                state.stage="recovering_native_other_victim";return true
            end
            -- Native31789 targets the friendly player who has attackers.
            -- It can rescue that player without chasing the creature.
            local main=unit(c.main_guid)
            local boss_held=guard_boss_control and guard_boss_control.victim==c.main_guid and
                now()>=guard_boss_control.t and now()-guard_boss_control.t<=3000 and main and main.alive
            -- This friendly taunt affects ALL attackers. Never use it on the
            -- main tank or without fresh native evidence the boss is held.
            if contact.victim~=c.main_guid and boss_held and cast("Righteous Defense",contact.victim,false,nil,true) then
                state.stage="friendly_rescue_acknowledged";return true
            end
        end
        if c.maintain_sanctuary and refresh("Blessing of Sanctuary",me_guid,30) then return true end
        if guard.distance<=5 or contact and contact.victim==me_guid then
            state.stage=contact and "native_melee_contact" or "within_cached_melee_range"
            return false
        end
        -- Pull an add toward the supported tank point before walking at it.
        -- A distance-only wait cannot override an exact native melee victim.
        -- Spell focus/UNIT_FIELD_TARGET is not used as an aggro-owner claim.
        state.stage="waiting_for_incoming_guard"
        combat.stop()
        if cast("Hand of Reckoning",guard.guid) then return true end
        if cast("Avenger's Shield",guard.guid) then return true end
        if power.type=="mana" and power.current<power.max*.85 and not aura(me_guid,"Divine Plea") then
            if cast("Divine Plea",me_guid) then return true end
        end
        refresh("Holy Shield",me_guid,2)
        return true
    end
    local function poll_request(request,op)
        if not request or request.outcome then return end
        local completed=result(request.id)
        if completed and completed.ok~=nil then
            request.outcome=completed
            record({at_ms=request.at_ms,completed_ms=now(),op=op,request_id=request.id,outcome=completed})
            if completed.ok then s.actions=s.actions+1 end
        end
    end
    local function request_raid_haste()
        if c.raid_haste_spell~=32182 or not c.stationary or not c.require_tank_ready or
            class~="shaman" or c.role~="DPS" or type(c.owner)~="string" or c.owner=="" or
            s.owner~=c.owner or concurrency_probe_owner~=c.owner then return false end
        local q=s.raid_haste
        if not q then q={spell=32182,name="Heroism"};s.raid_haste=q end
        if q.id then poll_request(q,"raid_haste_result");return false end
        if q.attempted or q.known==false or q.last_check_ms and now()-q.last_check_ms<1000 then return false end
        q.last_check_ms=now()
        wait(0)
        q.known=spells.known(q.spell)
        if q.known~=true then return false end
        wait(0)
        local check=spells.check(q.spell,me_guid)
        local power=me.power()
        q.check={observed_ms=now(),readiness=check,power=power}
        if not check or check.usable~=true or check.target_valid~=true or check.cooldown_ms~=0 or
            type(check.power_needed)~="number" or check.power_needed<0 or not power or power.type~="mana" or
            type(power.current)~="number" or power.current<check.power_needed then return false end
        local auras=me.auras()
        if type(auras)~="table" or #auras==0 then q.blocked="own_aura_state_unconfirmed";return false end
        for _,a in ipairs(auras) do
            if a.spell==57723 or a.spell==57724 then q.blocked="exhaustion_or_sated";return false end
        end
        q.blocked=nil
        -- The DPS startup gate has already completed. Retain exactly one raw
        -- request, including an unknown submission or a later terminal timeout.
        if now()>=deadline or not me.alive() then return false end
        q.attempted=true;q.at_ms=now();q.target=me_guid
        local ok,request=pcall(function() return spells.cast(q.spell,me_guid) end)
        if ok then
            q.request=request
            local id=type(request)=="table" and request.id
            if type(id)=="number" and id==id and id>0 and id<9e15 and id==math.floor(id) then q.id=id end
        else q.submission_error=tostring(request) end
        q.identity_unconfirmed=not q.id or nil
        record({at_ms=q.at_ms,op="raid_haste_requested",spell=q.spell,name=q.name,target=me_guid,
            request_id=q.id,request=q.request,submission_error=q.submission_error,
            meaning="native request only; party aura application is separate evidence"})
        return true
    end
    local function maintain_shout()
        if class~="warrior" then return false end
        local q=s.commanding_shout
        poll_request(q,"commanding_shout_result")
        local observed=aura(me_guid,"Commanding Shout",true)
        if observed then
            if q then q.effect_observed_ms=now() end
            -- Preserve a full cast + Swarm + residual-exposure reserve before
            -- pacification can prevent refreshing this stamina contribution.
            if not observed.seconds_left or observed.seconds_left>30 then return false end
        end
        if q and not q.effect_observed_ms then
            -- Never repeat a pending or timed-out cast with an unresolved effect.
            local code=q.outcome and q.outcome.error and q.outcome.error.code
            if not ((code=="not_ready" or code=="cooldown" or code=="no_power") and
                now()-q.at_ms>=1000 and q.attempts<3) then return now()-q.at_ms<250 end
        end
        local spell=spells.find("Commanding Shout")
        if spell and spells.check(spell.id,me_guid).usable then
            local request=spells.cast(spell.id,me_guid)
            s.commanding_shout={id=request.id,at_ms=now(),attempts=q and not q.effect_observed_ms and q.attempts+1 or 1}
            record({at_ms=now(),op="commanding_shout_requested",spell=spell.id,request_id=request.id})
            return true
        end
        return false
    end
    local function kite_tank(boss,swarm,phase_cycle)
        if c.stationary then return false end
        if not c.main or not (swarm or kite_index or kite_request or kite_parked) then return false end
        -- Missing visibility cannot cancel an already observed escape phase.
        -- Unknown distance conservatively prevents parking near an unseen boss.
        local distance=boss and boss.alive and boss.distance or 0
        s.phases.kite_boss_observed=boss~=nil and boss.alive==true
        if not s.phases.locust_ms then s.phases.locust_ms=now() end
        combat.stop()
        local pack_present=units.has_aura(me_guid,13159)
        s.pack_support=s.pack_support or {drops=0}
        if pack_present then s.pack_support.last_seen_ms=now()
        elseif s.pack_support.observed then s.pack_support.drops=s.pack_support.drops+1 end
        s.pack_support.observed=pack_present
        local waypoints=c.kite
        if kite_parked then
            if not swarm then
                kite_parked=false;kite_goal=nil;s.kite_finished_cycle=phase_cycle
            elseif distance<38 then
                kite_parked=false;kite_index=kite_goal%#waypoints+1
                kite_goal=(kite_goal+math.floor(#waypoints/2)-1)%#waypoints+1
            end
        elseif not kite_index and s.kite_finished_cycle~=phase_cycle then
            kite_index,kite_goal=anubrekhan_phase_policy.begin_circuit(waypoints,me.position())
            s.phases.initial_escape_waypoint=kite_index
            s.phases.bridge_goal=kite_goal
        end
        if kite_request then
            local progress=await(kite_request,.05)
            if progress.ok or not progress.error or progress.error.code~="wait_timeout" then
                record({at_ms=now(),op="kite_leg",waypoint=kite_index,outcome=progress,position=me.position(),boss_distance=distance})
                kite_request=nil
                if progress.ok then
                    s.kite_leg_failures=0
                    if kite_index==kite_goal then
                        if not swarm then
                            kite_index,kite_goal=nil,nil;s.kite_finished_cycle=phase_cycle
                        else
                            kite_index=nil;kite_parked=true
                            s.phases.bridge_parked_ms=now()
                        end
                    else
                        kite_index=kite_index%#waypoints+1
                    end
                else
                    s.kite_leg_failures=(s.kite_leg_failures or 0)+1
                    if s.kite_leg_failures>=3 then error("kite leg repeatedly failed; see native movement outcomes") end
                end
            end
        elseif kite_index then
            local p=waypoints[kite_index]
            kite_request=move.to(p.x,p.y,c.floor_z)
            s.phases.kite_requests=(s.phases.kite_requests or 0)+1
            -- Queue protection while the boss is casting;
            -- movement continues without waiting for its reply.
            swarm_defense()
        end
        return true
    end
    local function pack_escort(swarm,boss)
        if class~="hunter" or not c.pack_escort then return false end
        s.pack=s.pack or {}
        local state=s.pack
        poll_request(state.activation,"pack_activation_result")
        poll_request(state.restoration,"pack_restoration_result")
        if state.movement then
            local progress=await(state.movement.request,.01)
            if progress.ok or not progress.error or progress.error.code~="wait_timeout" then
                record({at_ms=state.movement.at_ms,completed_ms=now(),op="pack_escort_leg",destination=state.movement.destination,
                    request_id=state.movement.request.id,outcome=progress,position=me.position()})
                state.movement=nil
                state.next_move_ms=now()+(progress.ok and 0 or 1000)
            end
        end
        local function restore_pack()
            local pack=aura(me_guid,"Aspect of the Pack",true)
            if pack then
                -- One request is retained. A timeout never authorizes an
                -- identical recast while its effect could still arrive late.
                local previous=state.restoration
                local code=previous and previous.outcome and previous.outcome.error and previous.outcome.error.code
                local retry=previous and (code=="cooldown" or code=="not_ready") and
                    now()-previous.at_ms>=1000 and (state.restoration_attempts or 0)<3
                if not previous or retry then
                    local name=me.power().current<me.power().max*.3 and "Aspect of the Viper" or "Aspect of the Dragonhawk"
                    local spell=spells.find(name)
                    if spell and spells.check(spell.id,me_guid).usable then
                        local request=spells.cast(spell.id,me_guid)
                        state.restoration={id=request.id,at_ms=now(),name=name}
                        state.restoration_attempts=(state.restoration_attempts or 0)+1
                        record({at_ms=now(),op="pack_restoration_requested",name=name,request_id=request.id})
                    end
                end
                if previous and previous.outcome and not previous.outcome.ok and
                    ((code~="cooldown" and code~="not_ready") or (state.restoration_attempts or 0)>=3) and not state.cancel then
                    -- The SDK has no typed cancel-aura call. This is the stock
                    -- player's CMSG_CANCEL_AURA(13159), a four-byte spell ID.
                    -- Its send is unconfirmed; only fresh aura absence settles it.
                    local request=client.send(0x136,"67330000")
                    state.cancel={at_ms=now(),request=request}
                    record({at_ms=now(),op="pack_cancel_requested",spell=13159,outcome=request,
                        acknowledgement="packet send only; awaiting fresh aura absence"})
                end
                return true
            end
            state.aura_observed=false
            if state.cancel then state.cancel.absence_observed_ms=now() end
            return false
        end
        local tank=unit(c.main_guid)
        local escort=swarm and tank and tank.alive and c.pack_escort.enabled~=false
        if escort then
            if not state.following then
                combat.stop();spells.stop_auto_repeat();last_auto,auto_requested,last_pet=nil,nil,nil
                if me.pet() then pet.follow() end
            end
            state.following=true
            if state.cycle~=s.locust.cycles then
                state.cycle=s.locust.cycles;state.activation=nil;state.restoration=nil;state.attempts=0
                state.restoration_attempts=0;state.cancel=nil;state.disabled_cycle=nil;state.disabled_reason=nil
            end
            local pack=aura(me_guid,"Aspect of the Pack",true)
            state.aura_observed=pack~=nil
            local age=s.locust.started_ms and now()-s.locust.started_ms or math.huge
            local dazed=units.has_aura(c.main_guid,15571)
            local exposed=units.has_aura(c.main_guid,28786)
            local impale=s.native_impale_event and s.native_impale_event.t>=(s.locust.started_ms or math.huge)
            if dazed or exposed or impale or s.locust.aura_seen or age>=3000 then
                state.disabled_cycle=state.cycle
                state.disabled_reason=dazed and "native tank Dazed15571" or exposed and "native tank Swarm exposure" or
                    impale and "native boss Impale start" or "precast support window ended"
                if (dazed or exposed or impale) and pack and not state.cancel then
                    local request=client.send(0x136,"67330000")
                    state.cancel={at_ms=now(),request=request,reason=state.disabled_reason}
                    record({at_ms=now(),op="pack_hazard_cancel_requested",spell=13159,outcome=request,
                        reason=state.disabled_reason,acknowledgement="packet send only; awaiting fresh aura absence"})
                end
            end
            if state.disabled_cycle==state.cycle then
                restore_pack()
            else
            if not pack and (not state.activation or (state.activation.outcome and
                state.activation.outcome.error and (state.activation.outcome.error.code=="cooldown" or
                state.activation.outcome.error.code=="not_ready"))) and
                state.attempts<3 and now()>=(state.next_cast_ms or 0) then
                local spell=spells.find("Aspect of the Pack")
                if spell and spells.check(spell.id,me_guid).usable then
                    local request=spells.cast(spell.id,me_guid)
                    state.activation={id=request.id,at_ms=now()};state.attempts=state.attempts+1;state.next_cast_ms=now()+1000
                    record({at_ms=now(),op="pack_activation_requested",request_id=request.id,spell=spell.id,cycle=state.cycle})
                end
            end
            end
            local point=anubrekhan_phase_policy.escort_point(tank,c.pack_escort.center)
            local pose=me.position();local dx,dy=pose.x-point.x,pose.y-point.y
            state.tank_distance=tank.distance;state.destination=point
            if not state.movement and now()>=(state.next_move_ms or 0) and dx*dx+dy*dy>16 then
                local ground=world.ground_z(point.x,point.y,c.floor_z)
                if ground and math.abs(ground-c.floor_z)<=1.25 and (not boss or
                    (point.x-boss.x)^2+(point.y-boss.y)^2>=30^2) then
                    state.movement={request=move.to(point.x,point.y,c.floor_z),at_ms=now(),destination=point}
                else
                    state.blocked={at_ms=now(),reason="unknown floor or boss too close to escort point",ground=ground}
                end
            end
            return true
        end
        if state.following or aura(me_guid,"Aspect of the Pack",true) then
            if state.movement then await(move.stop(),1);state.movement=nil end
            if restore_pack() then return true end
            state.following=false
        end
        return false
    end
    local function initial_failure(stage,code,detail)
        s.engagement_error={stage=stage,code=code,detail=detail,observed_ms=now(),clock="game_ms"}
        s.done=true;s.reason="initial_engagement_failed";s.ended_ms=now()
        return nil
    end
    local function tank_seed_ready()
        if not c.require_tank_ready then return true end
        local ready=c.main_ready
        local control=ready and ready.control
        local full=ready and ready.owner==c.owner and ready.main_guid==c.main_guid and ready.boss_guid==c.boss and
            ready.source=="owned_mt_seed_and_melee" and ready.clock=="game_ms" and
            type(ready.landed)=="number" and ready.landed>=2 and type(ready.heavy_landed)=="number" and ready.heavy_landed>=1 and
            type(ready.seed_completed_ms)=="number" and type(ready.ready_ms)=="number" and
            type(ready.observed_ms)=="number" and ready.seed_completed_ms<=ready.ready_ms and
            ready.ready_ms<=ready.observed_ms and ready.observed_ms<=now() and
            control and control.boss==c.boss and control.target==c.main_guid and
            type(control.t)=="number" and control.t>=ready.seed_completed_ms and control.t<=ready.ready_ms
        if full then return true end
        if c.role~="Healer" then return false end
        -- BEGIN native opening healer contact
        -- Missed/parried threat builders must not withhold all healing. This
        -- releases healers only: a positive native MT threat hit plus the
        -- latest exact-boss melee victim are required. DPS retain the full
        -- seed/control barrier above. Neither field is a selected-target guess.
        if c.stationary and type(c.owner)=="string" and c.owner~="" and
                concurrency_probe_owner==c.owner and s.owner==c.owner and
                type(c.main_guid)=="string" and c.main_guid~="" and type(c.boss)=="string" and c.boss~="" and
                type(s.started_ms)=="number" and s.started_ms<=now() and now()-s.started_ms<=40000 then
            local ok,rows=pcall(function() return combat.log(s.started_ms) end)
            local latest,hit
            local threat_spells={[57755]=true,[47488]=true,[57823]=true,[47498]=true}
            if ok and type(rows)=="table" then
                for _,row in ipairs(rows) do
                    if type(row)=="table" and type(row.t)=="number" and row.t==row.t and
                            s.started_ms<=row.t and row.t<=now() and type(row.src)=="table" and type(row.dst)=="table" then
                        if row.kind=="melee" and row.spell==nil and row.src.guid==c.boss and row.src.entry==15956 and
                                (not latest or row.t>=latest.t) then latest=row end
                        if row.kind=="spell" and threat_spells[row.spell] and row.src.guid==c.main_guid and
                                row.dst.guid==c.boss and row.dst.entry==15956 and type(row.amount)=="number" and
                                row.amount>0 and row.amount<math.huge and (not hit or row.t>=hit.t) then hit=row end
                    end
                end
            end
            local tank=unit(c.main_guid)
            if latest and hit and latest.dst.guid==c.main_guid and now()-latest.t<=2500 and
                    now()-hit.t<=6000 and tank and tank.alive and tank.health>0 then
                s.opening_healer_release={owner=c.owner,main_guid=c.main_guid,boss_guid=c.boss,
                    observed_ms=now(),started_ms=s.started_ms,clock="game_ms",scope="healer_only_startup",
                    source="native positive MT threat hit and latest boss melee victim",hit=hit,control=latest,
                    meaning="startup healing permission; not a current threat-victim guarantee"}
                return true
            end
        end
        -- END native opening healer contact
        ready=c.healer_seed_ready;control=type(ready)=="table" and ready.control
        local function number(v) return type(v)=="number" and v==v and math.abs(v)<9e15 end
        return type(ready)=="table" and type(c.owner)=="string" and c.owner~="" and
            concurrency_probe_owner==c.owner and s.owner==c.owner and ready.owner==c.owner and
            ready.main_guid==c.main_guid and ready.boss_guid==c.boss and ready.scope=="healer_only_startup" and
            ready.source=="owned_mt_during_seed_melee" and ready.clock=="game_ms" and
            number(ready.landed) and ready.landed>=2 and ready.landed==math.floor(ready.landed) and
            number(ready.heavy_landed) and ready.heavy_landed>=1 and ready.heavy_landed==math.floor(ready.heavy_landed) and
            number(ready.started_ms) and number(s.started_ms) and math.abs(ready.started_ms-s.started_ms)<=2000 and
            number(ready.seed_started_ms) and number(ready.seed_completed_ms) and number(ready.captured_ms) and
            number(ready.observed_ms) and number(ready.expires_ms) and
            ready.started_ms<=ready.seed_started_ms and ready.seed_started_ms<=ready.seed_completed_ms and
            ready.seed_completed_ms<=ready.captured_ms and ready.captured_ms<=ready.observed_ms and
            ready.observed_ms<=now() and now()<=ready.expires_ms and ready.expires_ms<=ready.seed_completed_ms+2500 and
            type(control)=="table" and control.boss==c.boss and control.entry==15956 and control.target==c.main_guid and
            control.source=="native combat.log melee; game_ms" and number(control.t) and
            ready.seed_started_ms<=control.t and control.t<=ready.seed_completed_ms and
            ready.seed_completed_ms-control.t<=2500 or false
    end
    local function stationary_pull()
        -- The whole startup has one game-time bound. Readiness polling can
        -- wait out a short GCD; it never repeats a sent, unresolved request.
        local limit=math.min(deadline,s.started_ms+40000)
        s.engagement={started_ms=now(),deadline_ms=limit,clock="game_ms"}
        local positioned=act.approach{unit=c.boss,range=25,timeout=math.min(6,math.max(.1,(limit-now())/1000))}
        s.engagement.position={outcome=positioned,observed=me.position(),range=25}
        record({at_ms=now(),op="initial_pull_position",outcome=positioned,position=me.position()})
        if not positioned or not positioned.ok then return initial_failure("pull_position","pull_position_unconfirmed",positioned) end
        wait(0)
        local spell=spells.find("Heroic Throw")
        if not spell then return initial_failure("pull_readiness","pull_spell_unknown") end
        await(move.face(c.boss),math.min(2,math.max(.1,(limit-now())/1000)))
        local ready_until=math.min(limit,now()+6000)
        local check
        repeat
            wait(0)
            check=spells.check(spell.id,c.boss)
            s.engagement.readiness={observed_ms=now(),check=check,deadline_ms=ready_until}
            if check.usable then break end
            local reason=check.reason
            local short=reason=="cooldown" or reason=="server_not_ready" or reason=="casting" or reason=="not_ready"
            if not short or (check.cooldown_ms or 0)>ready_until-now() then
                return initial_failure("pull_readiness","pull_not_ready",check)
            end
            wait(.1)
        until now()>=ready_until or not me.alive()
        if not me.alive() or not check or not check.usable or now()>=limit then
            return initial_failure("pull_readiness","pull_not_ready",check)
        end
        wait(0)
        if now()>=limit or not me.alive() then return initial_failure("pull_readiness","pull_not_ready",check) end
        local requested_ms=now()
        local request=spells.cast(spell.id,c.boss)
        local outcome=await(request,math.min(5,math.max(.1,(limit-now())/1000)))
        s.engagement.pull={spell=spell.id,target=c.boss,request_id=request and request.id,
            requested_ms=requested_ms,outcome=outcome}
        record({at_ms=requested_ms,completed_ms=now(),op="initial_pull",spell=spell.id,target=c.boss,
            request_id=request and request.id,outcome=outcome})
        local code=outcome and outcome.error and outcome.error.code
        if outcome and outcome.ok==false and code~="timeout" and code~="wait_timeout" and code~="cast_timeout" then
            return initial_failure("pull_request","pull_refused",outcome)
        end
        local contact_until=math.min(limit,now()+5000)
        local observed
        repeat
            observed=boss_observation()
            if observed and observed.in_combat then break end
            wait(.1)
        until now()>=contact_until or not me.alive()
        if not observed or not observed.in_combat then return initial_failure("boss_contact","contact_unconfirmed") end
        local approach=act.approach{unit=c.boss,range=c.melee_approach or 10,
            timeout=math.min(6,math.max(.1,(limit-now())/1000))}
        s.engagement.melee_approach={outcome=approach,observed_ms=now()}
        if not approach or not approach.ok then return initial_failure("boss_contact","contact_unconfirmed",approach) end
        observed=boss_observation()
        local contact={ok=me.alive() and observed~=nil and observed.in_combat==true and observed.distance<=12,
            observed_ms=now(),source="native boss combat flag and observed distance",boss=observed}
        s.engagement.contact=contact
        -- A late effect can prove contact without changing the false request.
        if not contact.ok then return initial_failure("boss_contact","contact_unconfirmed",contact) end
        return contact,limit
    end
    -- BEGIN native pre-pull protection
    if c.prepull_protection and c.role=="Healer" then
        local protection={started_ms=now(),done=false,casts={},clock="game_ms"}
        s.prepull_protection=protection
        deadline=now()+20000
        local names=class=="priest" and {"Power Word: Shield","Renew"} or
            class=="paladin" and {"Beacon of Light"} or
            class=="druid" and {"Regrowth","Rejuvenation","Lifebloom","Lifebloom","Lifebloom"} or {}
        for _,name in ipairs(names) do
            local spell=spells.find(name)
            local check
            if spell then
                repeat
                    wait(0)
                    check=spells.check(spell.id,c.main_guid)
                    if check.usable then break end
                    if check.reason~="cooldown" and check.reason~="casting" and check.reason~="server_not_ready" and check.reason~="not_ready" then break end
                    wait(.1)
                until now()>=deadline or c.go
            end
            if now()>=deadline or c.go or not spell or not check or not check.usable then
                protection.error={spell=name,check=check,reason="prepull_spell_not_ready",observed_ms=now()};break
            end
            local acknowledged=cast(name,c.main_guid,false,nil,true)
            protection.casts[#protection.casts+1]={spell=name,acknowledged=acknowledged,observed_ms=now()}
            -- A timeout is retained; only the owner's fresh target-self aura
            -- observation can establish protection. Never repeat a sent cast.
        end
        protection.done=true;protection.ended_ms=now()
        deadline=nil
    end
    -- END native pre-pull protection
    s.initial={health=me.health(),power=me.power(),stats=me.stats(),talents_unspent=talents.points(),position=me.position()}
    while not c.go do wait(0.05) end
    s.started_ms=now(); deadline=now()+c.seconds*1000
    s.event_start_seq=events.seq();kill_cursor=s.event_start_seq
    local boss=boss_observation()
    if c.main then
        cast("Bloodrage",me_guid,true)
        cast("Commanding Shout",me_guid)
        if c.stationary then
            local block=spells.find("Shield Block")
            local until_ms=now()+2500
            if block then
                repeat
                    wait(0)
                    local ready=spells.check(block.id,me_guid)
                    if ready.usable then cast("Shield Block",me_guid,true);break end
                    if ready.reason~="cooldown" and ready.reason~="server_not_ready" then break end
                    wait(.1)
                until now()>=until_ms
            end
        end
        -- Native model15931 has CombatReach10. A two-yard center chase can
        -- repeatedly run inside the boss instead of holding melee distance.
        local entered,engagement_limit
        if c.stationary then
            entered,engagement_limit=stationary_pull()
            if not entered then return end
        else
            cast("Heroic Throw",c.boss)
            entered=act.approach{unit=c.boss,range=c.melee_approach or 10,timeout=8}
        end
        record({at_ms=now(),op="tank_engage",outcome=entered})
        await(move.face(c.boss),2); await(combat.attack(c.boss),2)
        if not c.stationary then cast("Shield Block",me_guid,true) end
        s.pull_threat={started_ms=now(),landed=0,heavy_landed=0}
        local until_ms=math.min(now()+12000,engagement_limit or deadline)
        repeat
            local landed
            if cast("Shield Slam",c.boss) then landed="Shield Slam"
            elseif cast("Revenge",c.boss) then landed="Revenge"
            elseif cast("Devastate",c.boss) then landed="Devastate" end
            if landed then
                s.pull_threat.landed=s.pull_threat.landed+1
                if landed~="Devastate" then s.pull_threat.heavy_landed=s.pull_threat.heavy_landed+1 end
            end
            wait(.1)
        until (s.pull_threat.landed>=2 and (not c.stationary or s.pull_threat.heavy_landed>=1)) or not me.alive() or now()>=until_ms
        s.pull_threat.ended_ms=now()
        -- BEGIN owned early healer seed capture
        s.early_healer_seed=nil
        if c.stationary and type(c.owner)=="string" and c.owner~="" and
                concurrency_probe_owner==c.owner and s.owner==c.owner and me_guid==c.main_guid and
                s.pull_threat.landed>=2 and s.pull_threat.heavy_landed>=1 then
            local seed=s.pull_threat
            local ok,rows=pcall(function() return combat.log(seed.started_ms) end)
            local latest
            if ok and type(rows)=="table" then
                for _,row in ipairs(rows) do
                    if type(row)=="table" and row.kind=="melee" and row.spell==nil and type(row.src)=="table" and row.src.guid==c.boss and row.src.entry==15956 and
                            type(row.t)=="number" and row.t==row.t and seed.started_ms<=row.t and row.t<=seed.ended_ms and
                            (not latest or row.t>=latest.t) then
                        latest={t=row.t,boss=c.boss,entry=15956,target=type(row.dst)=="table" and row.dst.guid or nil,
                            source="native combat.log melee; game_ms"}
                    end
                end
            end
            if latest and latest.target==me_guid and seed.ended_ms-latest.t<=2500 then
                s.early_healer_seed={owner=c.owner,main_guid=me_guid,boss_guid=c.boss,scope="healer_only_startup",
                    source="owned_mt_during_seed_melee",clock="game_ms",started_ms=s.started_ms,
                    seed_started_ms=seed.started_ms,seed_completed_ms=seed.ended_ms,captured_ms=now(),
                    landed=seed.landed,heavy_landed=seed.heavy_landed,control=latest}
            else
                s.early_healer_seed_observation={observed_ms=now(),state="full_barrier_fallback",
                    reason=ok and "no_fresh_during_seed_MT_melee" or tostring(rows)}
            end
        end
        -- END owned early healer seed capture
        if c.stationary and (s.pull_threat.landed<2 or s.pull_threat.heavy_landed<1) then
            initial_failure("melee_threat","threat_unconfirmed",s.pull_threat);return
        end
        local returned=move_to(c.tank_anchor.x,c.tank_anchor.y,c.floor_z)
        if c.stationary then
            local p=me.position()
            if not returned or math.sqrt((p.x-c.tank_anchor.x)^2+(p.y-c.tank_anchor.y)^2)>2 or math.abs(p.z-c.floor_z)>1.5 then
                initial_failure("return_to_anchor","anchor_unconfirmed",p);return
            end
            local control_until=math.min(engagement_limit,now()+6000)
            local recovered=false
            repeat
                local other=boss_melee_on_other()
                if s.boss_melee and s.boss_melee.target==me_guid and s.boss_melee.t>=s.pull_threat.ended_ms then break end
                if other and not recovered then
                    recovered=true
                    cast("Taunt",c.boss)
                end
                wait(.1)
            until now()>=control_until or not me.alive()
            if not me.alive() or not s.boss_melee or s.boss_melee.target~=me_guid or s.boss_melee.t<s.pull_threat.ended_ms then
                initial_failure("tank_control","native_melee_control_unconfirmed",s.boss_melee);return
            end
            s.engagement.ready={at_ms=now(),control=s.boss_melee,position=me.position()}
        end
    else
        local wait_until=math.min(deadline,s.started_ms+(c.stationary and 40000 or 25000))
        local established,positioned=false,false
        while now()<wait_until do
            boss=boss_observation()
            local tank=unit(c.main_guid)
            local damage=boss and boss.max_health-boss.health or 0
            if c.require_tank_ready and not positioned and boss and boss.in_combat and
                    (c.role=="Healer" or c.role=="Tank" or c.role=="DPS" and class~="rogue") then
                -- Move after the pull starts, without healing or attacking
                -- before the owner's native threat/control phase is complete.
                if not move_to(c.anchor.x,c.anchor.y,c.floor_z) then
                    initial_failure("support_position","anchor_unconfirmed");return
                end
                positioned=true
            end
            -- This is a participation gate, not a claim about the current
            -- threat victim. UNIT_FIELD_TARGET can follow a random spell.
            if tank_seed_ready() and boss and boss.in_combat and tank and tank.alive and
                ((c.role=="Healer" and (damage>=2000 or fraction(tank)<.65)) or
                 (c.role~="Healer" and now()-s.started_ms>=8000 and damage>=5000)) then established=true; break end
            wait(0.1)
        end
        if not established then
            s.engagement_error={stage="support_wait",code="tank_not_established",observed_ms=now(),clock="game_ms"}
            s.reason="tank_not_established"; s.done=true; s.ended_ms=now(); return
        end
        if not positioned then move_to(c.anchor.x,c.anchor.y,c.floor_z) end
    end
    while now()<deadline do
        if native_kill() then s.reason="native_kill";break end
        if not me.alive() then
            -- Keep the same task, evidence and original encounter deadline.
            -- A battle resurrection offer must not be lost at the death edge.
            s.waiting_for_resurrection=true
            accept_resurrection()
            wait(.25)
        else
            if s.waiting_for_resurrection then
                s.battle_resurrections=(s.battle_resurrections or 0)+1
                s.reengage=true
                last_auto,auto_requested,last_pet,kite_index,kite_request,kite_goal,kite_parked=nil,nil,nil,nil,nil,nil,nil
            end
            s.waiting_for_resurrection=false
            boss=boss_observation()
            if s.clearance and s.clearance.complete then s.reason="clearance_complete";break end
            s.boss_missing=not boss or not boss.alive
            if s.boss_missing then
                s.boss_observation=s.boss_observation or {losses=0}
                if not s.boss_observation.missing_since_ms then
                    s.boss_observation.losses=s.boss_observation.losses+1;s.boss_observation.missing_since_ms=now()
                    combat.stop();spells.stop_auto_repeat();last_auto,auto_requested,last_pet=nil,nil,nil
                    if me.pet() then pet.follow() end
                end
                s.boss_observation.last_missing_ms=now()
                s.boss_observation.kind=boss and "observed not alive; native kill unconfirmed" or "not observed"
            elseif s.boss_observation and s.boss_observation.missing_since_ms then
                s.boss_observation.reobserved_ms=now();s.boss_observation.missing_since_ms=nil
            end
            if airborne() then
            s.suppressed.airborne=s.suppressed.airborne+1; wait(.2)
        else
            local own_hp=me.health().current/math.max(1,me.health().max)
            local power=me.power()
            local swarm=anubrekhan_phase_policy.locust(s.locust,now(),
                boss~=nil and boss.casting~=nil and boss.casting.spell==28785,units.has_aura(c.boss,28785),units.has_aura(me_guid,28786),
                s.native_locust_event and s.native_locust_event.event.t,boss~=nil)
            if s.locust.observation_error then s.phase_observation_error=s.locust.observation_error end
            local phase_cycle=s.locust.cycles or 0
            local defending=c.main and c.stationary and swarm and swarm_defense()
            local escorting=pack_escort(swarm,boss)
            local kiting=kite_tank(boss,swarm,phase_cycle)
            local recovery_hold=false
            if c.main and s.reengage and not swarm then
                local health=me.health()
                recovery_hold=health.current/math.max(1,health.max)<.85
                s.recovery_hold={active=recovery_hold,observed_ms=now(),health=health,minimum_fraction=.85}
                if recovery_hold then
                    if s.recovery_stop_cycle~=s.battle_resurrections then
                        combat.stop();s.recovery_stop_cycle=s.battle_resurrections
                    end
                elseif cast("Taunt",c.boss) then s.reengage=false end
            end
            if not swarm and not kiting then
                if power.type=="mana" and power.current<power.max*.35 then potion(33448)
                elseif own_hp<.28 and c.role~="Healer" then potion(33447) end
            end
            if not escorting and not c.main and swarm and c.swarm_anchor and s.evacuated_cycle~=phase_cycle then
                combat.stop();spells.stop_auto_repeat();last_auto,auto_requested,last_pet=nil,nil,nil
                if me.pet() then pet.follow() end
                local escaped
                if c.stationary and c.arena_center and (c.role=="Healer" or c.role=="DPS" and class~="rogue") then
                    escaped=boss and stationary_escape(boss,phase_cycle) or false
                else escaped=move_to(c.swarm_anchor.x,c.swarm_anchor.y,c.floor_z) end
                if escaped then s.evacuated_cycle=phase_cycle end
                boss=boss_observation()
                s.boss_missing=not boss or not boss.alive
            end
            if c.main and c.stationary and units.has_aura(me_guid,28786) then
                s.suppressed.pacified=(s.suppressed.pacified or 0)+1
            elseif defending then
                -- Preserve the short prelude for the retained defensive requests.
            elseif kiting then
                -- Movement owns this tick even if the boss object disappeared.
            elseif recovery_hold then
                -- Keep the same task/deadline and let the healers restore the
                -- revived tank before deliberately taking the boss back.
            elseif escorting then
                s.suppressed.pack_escort=(s.suppressed.pack_escort or 0)+1
            elseif not c.main and swarm and boss and boss.distance<(c.stationary and 30 or 28) then
                if c.stationary and c.arena_center and (c.role=="Healer" or c.role=="DPS" and class~="rogue") then
                    stationary_escape(boss,phase_cycle)
                else retreat(boss,32) end
            elseif recovery_rebuff(swarm,own_hp) then
                -- One ordinary buff request; result and aura are observed separately.
            elseif stationary_protection(swarm,phase_cycle,own_hp) then
                -- A retained support request is separate from its native result.
            elseif c.role=="Healer" then
                -- BEGIN owned healer support
                local h=s.healer or {capabilities={}}; s.healer=h
                local target,main,tank,primary,ended,residual,exposure,stacks,burst
                local function observe_patients()
                    target=lowest_friend();main=unit(c.main_guid)
                    tank=main and main.alive and main or unit(c.off_guid)
                    primary=tank and tank.alive and tank.guid or (target and target.guid)
                    ended=s.locust and s.locust.ended_ms
                    residual=type(ended)=="number" and ended<=now() and now()-ended<=6000
                    exposure=main and units.has_aura(c.main_guid,28786)==true
                    stacks=0
                    for _,a in ipairs(main and units.auras(c.main_guid) or {}) do
                        if a.spell==28786 then stacks=math.max(stacks,a.stacks or 1) end
                    end
                    burst=main and main.alive and (swarm or exposure or residual) and
                        type(main.distance)=="number" and main.distance<=38
                    if burst and (not target or target.guid==c.main_guid or
                            fraction(target)>=.25 or fraction(main)<=.45) then target=main end
                    h.burst={active=burst==true,observed_ms=now(),residual=residual==true,stacks=stacks,
                        selected=target and target.guid,source="native Swarm state/aura; six-second post-phase healing allowance"}
                end
                observe_patients()
                local function known(name)
                    local spell=spells.find(name)
                    h.capabilities[name]={known=spell~=nil,id=spell and spell.id,observed_ms=now()}
                    return spell
                end
                local function terminal(q,label)
                    q.done=true; q.state=label; q.ended_ms=now()
                    record({at_ms=now(),op="healer_support_end",kind=q.kind,state=label,target=q.target})
                    return false
                end
                local function completion(q,key,op)
                    if q[key] or not q.request_id then return q[key] end
                    local value=result(q.request_id)
                    if value and value.ok~=nil then
                        q[key]=value
                        record({at_ms=q.requested_ms,completed_ms=now(),op=op,request_id=q.request_id,
                            target=q.target,outcome=value,acknowledgement="request result; target/channel state is separate"})
                        if value.ok then s.actions=s.actions+1 end
                    end
                    return q[key]
                end
                local function inner(p)
                    if not p or type(p.x)~="number" or type(p.y)~="number" or type(p.z)~="number" then return false end
                    local dx,dy=p.x-3273.376709,p.y+3475.876709
                    return dx*dx+dy*dy<=900 and math.abs(p.z-c.floor_z)<=1.25
                end
                local function corpse_distance(p,corpse)
                    if not p or not corpse or not corpse.x or not corpse.y or not corpse.z then return math.huge end
                    return math.sqrt((p.x-corpse.x)^2+(p.y-corpse.y)^2+(p.z-corpse.z)^2)
                end
                local function route_verified(route,point)
                    local data=route.data or {}; local leg=(data.legs or {})[1]; local dest=data.destination
                    return route.ok and data.status=="verified" and data.completed_legs==1 and leg and leg.floor_valid
                        and dest and dest.map==533 and type(dest.x)=="number" and type(dest.y)=="number"
                        and math.abs(dest.x-point.x)<=1 and math.abs(dest.y-point.y)<=1
                end
                local function post_phase_known()
                    local phase=s.locust
                    return swarm==false and phase and phase.complete==true and phase.active==false
                        and phase.boss_known==true and (phase.cycles or 0)>0
                end
                local function swarm_follow()
                    local phase_ok=post_phase_known()
                    local mode=swarm and "swarm" or "post"
                    local slot=mode=="swarm" and "swarm_follow" or "post_follow"
                    local q=h.swarm_follow and not h.swarm_follow.done and h.swarm_follow
                        or h.post_follow and not h.post_follow.done and h.post_follow or h[slot]
                    if q and not q.done then
                        local same_phase=q.mode=="swarm" and swarm or q.mode=="post" and phase_ok
                        local separation=q.boss_min or 30
                        if not same_phase or q.cycle~=(phase_cycle or 0) or not main or not main.alive
                            or not main.x or not main.y or not main.z or not boss or boss.guid~=c.boss or not boss.alive
                            or not boss.x or not boss.y or not boss.z or corpse_distance(q.point,boss)<separation
                            or (q.mode=="post" and (not inner(me.position()) or corpse_distance(q.point,main)>q.distance_limit)) then
                            if q.move_id and not q.stop_requested then q.stop_requested=true; q.stop_id=move.stop().id end
                            return terminal(q,"support_hazard_or_target_changed")
                        end
                        if q.stage=="route" then
                            local route=result(q.route_id)
                            if route and route.ok~=nil then
                                q.route=route
                                if not route_verified(route,q.point) then return terminal(q,"swarm_support_route_unverified") end
                                local request=move.to(q.point.x,q.point.y,q.point.z)
                                q.move_id=request.id; q.stage="move"; q.stage_until=math.min(deadline,now()+8000)
                                record({at_ms=now(),op=q.mode=="post" and "post_swarm_healer_support_move" or "swarm_healer_support_move",
                                    request_id=request.id,destination=q.point})
                                if not q.move_id then return terminal(q,"move_request_unidentified") end
                            elseif now()>=q.stage_until then return terminal(q,"swarm_support_route_unresolved") end
                        else
                            local moved=result(q.move_id)
                            if moved and moved.ok~=nil then
                                q.movement=moved; q.position=me.position()
                                local ready=true
                                if q.mode=="post" then
                                    q.arrival_check=spells.check(q.heal_spell,main.guid)
                                    local check=q.arrival_check
                                    ready=check.usable==true and check.target_valid==true and check.in_sight==true
                                        and type(check.range_yards)=="number" and check.range_yards>.25
                                        and corpse_distance(q.position,main)<=math.min(35,check.range_yards-.25)
                                end
                                return terminal(q,moved.ok and ready and inner(q.position)
                                    and corpse_distance(q.position,main)<=(q.distance_limit or 35)
                                    and corpse_distance(q.position,boss)>=separation
                                    and (q.mode=="post" and "post_swarm_support_arrival_verified" or "swarm_support_arrival_verified")
                                    or "swarm_support_arrival_unverified")
                            elseif now()>=q.stage_until then
                                if not q.stop_requested then q.stop_requested=true; q.stop_id=move.stop().id end
                                return terminal(q,"swarm_support_movement_unresolved")
                            end
                        end
                        return true
                    end
                    if not swarm and not phase_ok then return false end
                    if not boss or boss.guid~=c.boss or not boss.alive or not boss.x or not boss.y or not boss.z
                        or not main or not main.alive or not main.x or not main.y or not main.z
                        or not main.distance or main.distance<=36 or own_hp<.65 or me.casting() then return false end
                    if swarm and fraction(main)>=.9 then return false end
                    if mode=="post" and (inner(main) or not inner(me.position())) then return false end
                    local cycle=phase_cycle or 0
                    local cycle_key=mode=="swarm" and "follow_cycle" or "post_follow_cycle"
                    local attempts_key=mode=="swarm" and "follow_attempts" or "post_follow_attempts"
                    if h[cycle_key]~=cycle then h[cycle_key]=cycle; h[attempts_key]=0 end
                    if h[attempts_key]>=2 or (q and now()-q.started_ms<2000) then return false end
                    local heal_spell,distance_limit=nil,35
                    if mode=="post" then
                        if h.last_post_follow_check and now()-h.last_post_follow_check.at_ms<1000 then return false end
                        local name=class=="druid" and "Rejuvenation" or class=="priest" and "Renew"
                            or class=="paladin" and "Flash of Light"
                        local spell=name and spells.find(name)
                        local check=spell and spells.check(spell.id,main.guid)
                        h.last_post_follow_check={at_ms=now(),spell=spell and spell.id,check=check}
                        if not check or check.target_valid~=true or type(check.range_yards)~="number" or check.range_yards<=.25
                            or (check.cooldown_ms or 0)>0
                            or (not check.usable and check.reason~="out_of_range" and check.reason~="line_of_sight"
                                and check.reason~="unit_not_infront") then return false end
                        heal_spell=spell.id; distance_limit=math.min(35,check.range_yards-.25)
                    end
                    h[attempts_key]=h[attempts_key]+1
                    -- Native model15931 has CombatReach10. The20yd normal-phase
                    -- buffer is a planning constraint, not proof against boss pursuit.
                    local separation=mode=="swarm" and 30 or 20
                    q={kind=mode=="swarm" and "swarm_healer_follow" or "post_swarm_healer_follow",
                        mode=mode,cycle=cycle,target=main.guid,started_ms=now(),boss_min=separation,
                        heal_spell=heal_spell,distance_limit=distance_limit}
                    h[slot]=q
                    local angle=math.atan2(main.y+3475.876709,main.x-3273.376709)
                    local candidates={}
                    for _,radius in ipairs({29,24,18,12,6,0}) do
                        for _,offset in ipairs({0,15,-15,30,-30,45,-45,60,-60,90,-90}) do
                            local a=angle+offset*math.pi/180
                            local p={x=3273.376709+radius*math.cos(a),y=-3475.876709+radius*math.sin(a),z=c.floor_z}
                            if corpse_distance(p,main)<=math.min(34,distance_limit) and corpse_distance(p,boss)>=separation+1 then
                                p.score=corpse_distance(p,me.position()); candidates[#candidates+1]=p
                            end
                        end
                    end
                    table.sort(candidates,function(a,b) return a.score<b.score end)
                    for index=1,math.min(3,#candidates) do
                        local p=candidates[index]; local ground=world.ground_z(p.x,p.y,c.floor_z)
                        if ground and math.abs(ground-c.floor_z)<=1.25 then
                            p.z=ground
                            if inner(p) and corpse_distance(p,main)<=distance_limit and corpse_distance(p,boss)>=separation then
                                q.point={x=p.x,y=p.y,z=p.z}; break
                            end
                        end
                    end
                    if not q.point then return terminal(q,"no_verified_dry_swarm_support_point") end
                    local request=world.route({q.point},{map=533})
                    q.route_id=request.id; q.stage="route"; q.stage_until=math.min(deadline,now()+5000)
                    record({at_ms=now(),op=mode=="post" and "post_swarm_healer_support_route" or "swarm_healer_support_route",
                        request_id=request.id,destination=q.point,target=q.target})
                    if not q.route_id then return terminal(q,"route_request_unidentified") end
                    return true
                end
                local function rebirth()
                    if class~="druid" then return false end
                    local q=h.rebirth
                    if main and main.alive then
                        h.rebirth_armed=true
                        if q and not q.done then
                            q.target_alive_observed_ms=now()
                            return terminal(q,q.observe_until and now()>q.observe_until and "target_alive_after_window" or "target_alive_observed")
                        end
                        return false
                    end
                    if not main then
                        if q and not q.done and now()>=q.deadline_ms then return terminal(q,"target_observation_unknown") end
                        return q and not q.done or false
                    end
                    if (not q or h.rebirth_armed) and boss and not swarm and own_hp>=.65 and not me.casting() then
                        h.rebirth_armed=false
                        local spell=known("Rebirth")
                        q={kind="rebirth",target=c.main_guid,started_ms=now(),deadline_ms=math.min(deadline,now()+30000)}
                        h.rebirth=q
                        if not spell then return terminal(q,"spell_not_known") end
                        q.spell=spell.id
                        local check=spells.check(spell.id,q.target); q.initial_check=check
                        if not check.usable and check.reason~="out_of_range" and check.reason~="line_of_sight"
                            and check.reason~="unit_not_infront" then
                            h.last_rebirth_check={at_ms=now(),check=check,state="waiting_for_eligibility"}
                            h.rebirth=nil
                            return false
                        end
                        if check.target_valid~=true or not check.range_yards or check.range_yards<=3 then return terminal(q,"eligibility_or_range_unknown") end
                        q.distance_limit=math.min(35,check.range_yards-.25)
                        if not main.x or not main.y or not main.z then return terminal(q,"corpse_position_unknown") end
                        local dx,dy=main.x-3273.376709,main.y+3475.876709
                        local radial=math.sqrt(dx*dx+dy*dy)
                        local dz=main.z-c.floor_z
                        if math.abs(dz)>=q.distance_limit then return terminal(q,"corpse_height_outside_support_range") end
                        local radius=math.max(0,radial-math.max(0,math.sqrt(q.distance_limit^2-dz^2)-.25))
                        if radius>29 then return terminal(q,"no_inner_platform_support_point") end
                        if radius>0 then radius=math.min(29,radial) end
                        local point={x=3273.376709+(radial>0 and dx*radius/radial or 0),
                            y=-3475.876709+(radial>0 and dy*radius/radial or 0),z=c.floor_z}
                        local ground=world.ground_z(point.x,point.y,c.floor_z)
                        if not ground or math.abs(ground-c.floor_z)>1.25 then return terminal(q,"support_floor_unverified") end
                        point.z=ground; q.point=point
                        if not inner(point) or corpse_distance(point,main)>q.distance_limit then return terminal(q,"support_geometry_unverified") end
                        local request=world.route({point},{map=533})
                        q.route_id=request.id; q.stage="route"; q.stage_until=math.min(q.deadline_ms,now()+5000)
                        record({at_ms=now(),op="rebirth_support_route",destination=point,request_id=request.id,target=q.target})
                        if not q.route_id then return terminal(q,"route_request_unidentified") end
                        return true
                    end
                    if not q or q.done then return false end
                    if q.stage~="observe" and (not boss or swarm or own_hp<.4) then
                        if q.move_id and not q.stop_requested then q.stop_requested=true; q.stop_id=move.stop().id end
                        return terminal(q,"unsafe_support_window")
                    end
                    if q.stage=="route" then
                        local route=result(q.route_id)
                        if route and route.ok~=nil then
                            q.route=route
                            if not route_verified(route,q.point) then return terminal(q,"support_route_unverified") end
                            local request=move.to(q.point.x,q.point.y,q.point.z)
                            q.move_id=request.id; q.stage="move"; q.stage_until=math.min(q.deadline_ms,now()+10000)
                            record({at_ms=now(),op="rebirth_support_move",destination=q.point,request_id=request.id})
                            if not q.move_id then return terminal(q,"move_request_unidentified") end
                        elseif now()>=q.stage_until then return terminal(q,"support_route_unresolved") end
                        return true
                    elseif q.stage=="move" then
                        local moved=result(q.move_id)
                        if moved and moved.ok~=nil then
                            q.movement=moved; q.position=me.position()
                            local check=spells.check(q.spell,q.target); q.cast_check=check
                            if not moved.ok or not inner(q.position) or not check.range_yards
                                or corpse_distance(q.position,main)>math.min(35,check.range_yards-.25)
                                or not check.usable or check.target_valid~=true or check.in_sight~=true then
                                return terminal(q,"support_arrival_or_cast_unverified")
                            end
                            local request=spells.cast(q.spell,q.target)
                            q.request_id=request.id; q.requested_ms=now(); q.stage="observe"
                            q.observe_until=math.min(q.deadline_ms,now()+15000)
                            record({at_ms=now(),op="rebirth_requested",request_id=request.id,spell=q.spell,target=q.target,position=q.position})
                            if not q.request_id then return terminal(q,"cast_request_unidentified") end
                        elseif now()>=q.stage_until then
                            if not q.stop_requested then q.stop_requested=true; q.stop_id=move.stop().id end
                            return terminal(q,"support_movement_unresolved")
                        end
                        return true
                    else
                        local channel=me.casting()
                        if (swarm or own_hp<.4) and channel and channel.spell==q.spell and not q.cancel_requested then
                            q.cancel_requested=true; q.cancel_id=spells.stop_casting().id
                            record({at_ms=now(),op="rebirth_stop_requested",request_id=q.cancel_id,reason="unsafe"})
                        end
                        local outcome=completion(q,"outcome","rebirth_result")
                        if outcome and not outcome.ok and outcome.error and outcome.error.code~="timeout"
                            and outcome.error.code~="wait_timeout" then return terminal(q,"native_rebirth_refused") end
                        if now()>=q.observe_until then return terminal(q,"resurrection_state_unconfirmed") end
                        if outcome and outcome.ok and not channel then return false end
                        return true
                    end
                end
                local busy=swarm_follow()
                if not busy then busy=rebirth() end
                local function support_result(q)
                    if not q then return end
                    completion(q,"outcome","mana_support_result")
                    local check=spells.check(q.spell,q.target)
                    -- spellCheck includes the global cooldown. A short GCD
                    -- cannot establish that this support spell spent its CD.
                    if check.cooldown_ms and check.cooldown_ms>=10000 then q.cooldown_observed=true end
                    local observed=q.aura_observed or (q.channel_observed and q.state=="channel_end_observed")
                    if observed and q.cooldown_observed and check.cooldown_ms==0 and q.done then q.rearmed=true end
                end
                local function request_support(name,recipient)
                    local spell=known(name); if not spell then return nil end
                    local check=spells.check(spell.id,recipient)
                    h.last_support_check={name=name,target=recipient,check=check,at_ms=now()}
                    if not check.usable or check.target_valid~=true then return nil end
                    if recipient~=me_guid then
                        local ally=unit(recipient)
                        if not ally or not ally.alive or check.in_sight~=true or not check.range_yards
                            or not ally.distance or ally.distance>math.min(27,check.range_yards-2) then return nil end
                    end
                    local request=spells.cast(spell.id,recipient)
                    local q={kind=name,spell=spell.id,target=recipient,requested_ms=now(),request_id=request.id,
                        observe_until=math.min(deadline,now()+12000)}
                    record({at_ms=now(),op="mana_support_requested",name=name,target=recipient,spell=spell.id,request_id=request.id,check=check})
                    if not q.request_id then terminal(q,"request_unidentified") end
                    return q
                end
                if class=="druid" then
                    support_result(h.innervate)
                    local q=h.innervate
                    if q and not q.done then
                        for _,a in ipairs(units.auras(q.target)) do
                            if a.spell==q.spell and a.caster and a.caster.guid==me_guid then q.aura_observed=true end
                        end
                        if q.aura_observed then terminal(q,"target_aura_observed")
                        elseif now()>=q.observe_until then terminal(q,"support_state_unconfirmed") end
                    end
                    if not busy and not swarm and not burst and (not q or q.rearmed) then
                        local recipient,lowest=nil,.35
                        if power.type=="mana" and power.max>0 and power.current/power.max<lowest then recipient,lowest=me_guid,power.current/power.max end
                        local trusted={}; for _,guid in ipairs(c.roster or {}) do trusted[guid]=true end
                        for _,member in ipairs((group.info() or {}).members or {}) do
                            local mana=member.power; local ally=trusted[member.guid] and unit(member.guid)
                            if ally and ally.alive and mana and mana.type=="mana" and mana.max>0 and mana.current/mana.max<lowest
                                and ally.distance and ally.distance<=27 then
                                recipient,lowest=member.guid,mana.current/mana.max
                            end
                        end
                        if recipient then h.innervate=request_support("Innervate",recipient) end
                    end
                elseif class=="priest" then
                    local q=h.hymn
                    support_result(q)
                    if q and not q.done then
                        local channel=me.casting(); local own_channel=channel and channel.spell==q.spell
                        if own_channel then q.channel_observed=true end
                        local safe=not swarm and not burst and own_hp>=.65 and tank and tank.alive and fraction(tank)>=.5
                            and target and fraction(target)>=.45 and boss and boss.distance>=28 and boss.target and boss.target~=me_guid
                        if (not safe or now()>=q.observe_until) and own_channel and not q.stop_requested then
                            q.stop_requested=true; q.stop_id=spells.stop_casting().id; q.stop_until=math.min(deadline,now()+3000)
                            record({at_ms=now(),op="hymn_stop_requested",request_id=q.stop_id,reason=not safe and "unsafe" or "channel_budget"})
                        end
                        if q.stop_id and not q.stop_outcome then
                            local value=result(q.stop_id)
                            if value and value.ok~=nil then q.stop_outcome=value end
                        end
                        if q.channel_observed and not own_channel then terminal(q,"channel_end_observed")
                        elseif now()>=(q.stop_until or q.observe_until) then terminal(q,own_channel and "channel_stop_unconfirmed" or "channel_state_unconfirmed")
                        elseif q.outcome and not q.outcome.ok and q.outcome.error and q.outcome.error.code~="timeout"
                            and q.outcome.error.code~="wait_timeout" then terminal(q,"native_support_refused") end
                        busy=busy or not q.done or own_channel
                    end
                    if q and q.done then
                        local channel=me.casting()
                        if channel and channel.spell==q.spell then
                            busy=true
                            if not q.stop_requested then
                                q.stop_requested=true; q.late_channel_observed_ms=now(); q.stop_id=spells.stop_casting().id
                                record({at_ms=now(),op="hymn_stop_requested",request_id=q.stop_id,reason="late_channel_after_budget"})
                            end
                        end
                        if q.stop_id and not q.stop_outcome then
                            local value=result(q.stop_id)
                            if value and value.ok~=nil then q.stop_outcome=value end
                        end
                    end
                    if not busy and (not q or q.rearmed) and power.type=="mana" and power.max>0 and power.current<power.max*.2
                        and not swarm and not burst and own_hp>=.8 and main and main.alive and fraction(main)>=.75 and target and fraction(target)>=.75
                        and boss and boss.distance>=32 and boss.target and boss.target~=me_guid and inner(me.position()) and not me.moving() and not me.casting() then
                        h.hymn=request_support("Hymn of Hope",me_guid)
                        busy=h.hymn and not h.hymn.done or busy
                    end
                end
                if target and not busy then
                    local post_main=not swarm and s.locust and (s.locust.cycles or 0)>0
                    local base_cast,base_refresh=cast,refresh
                    local function stationary_main_cast(name,guid,instant)
                        local proof={name=name,target=guid,started_ms=now(),clock="game_ms",
                            source="stationary post-Swarm current pose; native cast with approach=false"}
                        h.post_main_cast=proof
                        local function reject(reason)
                            proof.reason=reason;proof.ended_ms=now();return false
                        end
                        local function finite(n) return type(n)=="number" and n==n and math.abs(n)<math.huge end
                        local function point(p)
                            return p and finite(p.x) and finite(p.y) and finite(p.z)
                        end
                        local function phase_known()
                            return post_phase_known() and units.has_aura(c.boss,28785)==false
                                and units.has_aura(me_guid,28786)==false
                        end
                        local function observations()
                            if not phase_known() or not c.arena_center or not point({x=c.arena_center.x,y=c.arena_center.y,z=c.floor_z}) then
                                return nil,"phase_or_arena_unknown"
                            end
                            local p=me.position()
                            if not point(p) or p.map~=533 or me.moving()~=false then return nil,"pose_not_stationary" end
                            local dx,dy=p.x-c.arena_center.x,p.y-c.arena_center.y
                            if dx*dx+dy*dy>77.7^2 or math.abs(p.z-c.floor_z)>1.25 then return nil,"pose_outside_encounter_floor" end
                            local observed_boss=unit(c.boss);local observed_main=unit(guid)
                            if not observed_boss or observed_boss.guid~=c.boss or observed_boss.alive~=true
                                or not point(observed_boss) or (observed_boss.casting and observed_boss.casting.spell==28785) then
                                return nil,"boss_unknown_or_unsafe"
                            end
                            if not observed_main or observed_main.guid~=guid or observed_main.alive~=true or not point(observed_main) then
                                return nil,"main_unknown_or_dead"
                            end
                            if corpse_distance(p,observed_boss)<20 then return nil,"boss_too_close" end
                            return {position={map=p.map,x=p.x,y=p.y,z=p.z},
                                boss={guid=observed_boss.guid,x=observed_boss.x,y=observed_boss.y,z=observed_boss.z},
                                main={guid=observed_main.guid,x=observed_main.x,y=observed_main.y,z=observed_main.z}}
                        end
                        local function ready(check,observed)
                            return check and check.usable==true and check.target_valid==true and check.in_sight==true
                                and check.cooldown_ms==0 and finite(check.range_yards) and check.range_yards>.25
                                and finite(check.distance_yards) and check.distance_yards>=0
                                and check.nominal_range_exceeded~=true and check.distance_yards<=check.range_yards-.25
                                and corpse_distance(observed.position,observed.main)<=check.range_yards-.25
                        end
                        local function floor_ok(observed)
                            local p=observed.position;local ground=world.ground_z(p.x,p.y,c.floor_z)
                            observed.ground_z=ground
                            return finite(ground) and math.abs(ground-c.floor_z)<=1.25 and math.abs(p.z-ground)<=1.25
                        end
                        if refused[name] and now()-refused[name]<1200 then return reject("recent_native_refusal") end
                        if not cast_boundary("spells.find",name,guid) then return reject("deadline") end
                        local spell=spells.find(name)
                        if not spell then s.spellbook[name]={known=false};return reject("spell_unknown") end
                        s.spellbook[name]={known=true,id=spell.id,rank=spell.rank,cast_ms=spell.cast_ms}
                        if not cast_boundary("spells.check",name,guid) then return reject("deadline") end
                        local first,reason=observations();if not first then return reject(reason) end
                        proof.first=first;proof.check=spells.check(spell.id,guid)
                        if not ready(proof.check,first) then return reject("native_heal_not_ready") end
                        if not cast_boundary("world.ground_z",name,guid) then return reject("deadline") end
                        if not floor_ok(first) then return reject("dry_floor_unverified") end
                        if not cast_boundary("act.cast",name,guid) then return reject("deadline") end
                        local final;final,reason=observations();if not final then return reject(reason) end
                        proof.final=final;proof.final_check=spells.check(spell.id,guid)
                        if not ready(proof.final_check,final) then return reject("native_heal_changed") end
                        if not floor_ok(final) then return reject("dry_floor_changed") end
                        local current;current,reason=observations();if not current then return reject(reason) end
                        proof.current=current
                        if not ready(proof.final_check,current) or corpse_distance(current.position,first.position)>.25
                            or corpse_distance(current.position,final.position)>.25 then
                            return reject("current_pose_changed")
                        end
                        if not phase_known() or now()<proof.started_ms or now()-proof.started_ms>1000 then
                            return reject("phase_changed_or_proof_expired")
                        end
                        local remaining=deadline and (deadline-now())/1000 or 6
                        if remaining<.1 then return reject("deadline") end
                        -- The general cast helper may approach after a later native
                        -- range refusal. This stationary path never enables it.
                        server_range[tostring(spell.id)..":"..guid]=nil
                        proof.submitted_ms=now()
                        local acknowledged=base_cast(name,guid,instant,nil,true)
                        proof.acknowledged=acknowledged;proof.ended_ms=now()
                        -- The outer helper owns raw results, refusal throttling,
                        -- metadata, deadline and acknowledged-action accounting.
                        return acknowledged
                    end
                    local function cast(name,guid,instant)
                        if post_main and guid==c.main_guid then
                            if c.stationary then return stationary_main_cast(name,guid,instant) end
                            local spell=spells.find(name); local point=me.position()
                            local check=spell and spells.check(spell.id,guid)
                            if not main or not main.alive or not inner(point) or not check or check.usable~=true
                                or check.target_valid~=true or check.in_sight~=true or type(check.range_yards)~="number"
                                or corpse_distance(point,main)>math.min(35,check.range_yards-.25) then return false end
                            -- Preserve the nonstationary strategy's existing behavior.
                            if server_range then server_range[tostring(spell.id)..":"..guid]=nil end
                        end
                        return base_cast(name,guid,instant)
                    end
                    local function refresh(name,guid,seconds)
                        if not post_main or guid~=c.main_guid then return base_refresh(name,guid,seconds) end
                        local value=aura(guid,name,true)
                        if not value or (value.seconds_left and value.seconds_left<seconds) then return cast(name,guid) end
                        return false
                    end
                    if tank and tank.alive and tank.distance>36 and not swarm and not (post_main and tank.guid==c.main_guid) then
                        local previous_target=target.guid
                        local approach=act.approach{unit=tank.guid,range=32,timeout=4}
                        if not approach.ok then record({at_ms=now(),op="healer_follow",outcome=approach}) end
                        -- A blocking follow can outlive the patient, their injury,
                        -- or the current tank. Reuse the same triage policy on new
                        -- snapshots even when the movement itself was refused.
                        observe_patients();power=me.power()
                        h.follow_reassessment={observed_ms=now(),previous_target=previous_target,
                            selected=target and target.guid,tank=tank and tank.guid,
                            health=target and target.health,power=power,
                            source="fresh client observations after approach; not native cast acceptance"}
                    end
                    if target then
                        local f=fraction(target)
                        if burst and target.guid==c.main_guid then
                            -- Predictable tank bursts outrank maintenance buffs and
                            -- mana utility; all casts retain the existing native
                            -- readiness, range, LOS and movement restrictions.
                            if class=="priest" then
                                if f<.50 then cast("Guardian Spirit",primary) end
                                if f<.50 then cast("Flash Heal",primary)
                                elseif f<.98 or stacks>=5 then cast("Greater Heal",primary)
                                else refresh("Renew",primary,2) end
                            elseif class=="paladin" then
                                if f<.20 and cast("Lay on Hands",primary) then
                                elseif f<.60 and cast("Holy Shock",primary) then
                                elseif f<.98 or stacks>=5 then cast("Holy Light",primary) end
                            elseif class=="druid" then
                                if f<.60 and (aura(primary,"Rejuvenation") or aura(primary,"Regrowth")) and cast("Swiftmend",primary) then
                                elseif f<.98 or stacks>=5 then cast("Nourish",primary)
                                else refresh("Rejuvenation",primary,2) end
                            end
                        elseif class=="priest" then
                            if power.current<power.max*.60 and not burst then cast("Shadowfiend",c.boss) end
                            if fraction(tank)<.30 then cast("Guardian Spirit",primary) end
                            if not refresh("Renew",primary,2) then
                                if f<.65 and not units.has_aura(target.guid,6788) and not aura(target.guid,"Power Word: Shield") then
                                    cast("Power Word: Shield",target.guid)
                                elseif not refresh("Prayer of Mending",primary,1) then
                                    if f<.45 then cast("Flash Heal",target.guid)
                                    elseif f<.90 then cast("Greater Heal",target.guid)
                                    end
                                end
                            end
                        elseif class=="paladin" then
                            if power.current<power.max*.7 then cast("Divine Illumination",me_guid,true) end
                            local safe_plea=power.current<power.max*.60 and not swarm and not exposure and not residual and main and main.alive and fraction(main)>.85 and
                                ((s.locust.cycles or 0)==0 and now()-s.started_ms<50000 or
                                 s.locust.complete==true and type(ended)=="number" and now()>=ended+6000 and now()<=ended+45000)
                            if power.current<power.max*.60 and safe_plea then cast("Divine Plea",me_guid,true) end
                            if not refresh("Beacon of Light",primary,5) then
                                if f<.25 then cast("Lay on Hands",target.guid) end
                                if f<.60 and cast("Holy Shock",target.guid) then
                                elseif f<.65 or (swarm and target.guid==primary and f<.95) then cast("Holy Light",target.guid)
                                elseif f<.9 then cast("Flash of Light",target.guid)
                                end
                            end
                        elseif class=="druid" then
                            if not refresh("Rejuvenation",primary,2) and not (fraction(tank)<.85 and refresh("Regrowth",primary,3)) then
                                local bloom=aura(primary,"Lifebloom",true)
                                if not bloom or ((swarm or fraction(tank)<.7) and (bloom.stacks or 1)<3) then cast("Lifebloom",primary)
                                elseif f<.40 and (aura(target.guid,"Rejuvenation") or aura(target.guid,"Regrowth")) and cast("Swiftmend",target.guid) then
                                elseif f<.90 then cast("Nourish",target.guid)
                                end
                            end
                        end
                    end
                end
                -- END owned healer support
            elseif not s.boss_missing then
                local target=c.boss
                local main=unit(c.main_guid)
                local guard,scarabs,guards=nil,{},{}
                for _,observed in ipairs(creatures(80)) do
                    if observed.alive and observed.in_combat then
                        if observed.entry==16573 then guard=guard or observed;guards[#guards+1]=observed
                        elseif observed.entry==16698 then scarabs[#scarabs+1]=observed end
                    end
                end
                if c.stationary and c.role=="Tank" and not c.main and class=="paladin" and #guards>0 then
                    guard=guard_rescue_choice(guards)
                end
                s.adds={scarabs=#scarabs,guard=guard and guard.guid,source="cached engaged creature flags"}
                if not c.main and main and main.alive then target=guard and guard.guid or (scarabs[1] and scarabs[1].guid) or c.boss end
                if finish_boss(boss,guards,scarabs) then target=c.boss end
                if c.stationary and c.role=="DPS" and class~="rogue" and guard and guard.distance>37 then
                    -- An add beyond this caster's safe support range must not
                    -- suppress an otherwise usable boss cast from the platform.
                    target=c.boss
                end
                local pet_target
                target,pet_target=hunter_target(target,guards,scarabs)
                local nearby_scarabs=0
                for _,scarab in ipairs(scarabs) do if scarab.distance<=8 then nearby_scarabs=nearby_scarabs+1 end end
                local cluster=0
                if scarabs[1] then
                    for _,scarab in ipairs(scarabs) do
                        local dx,dy=scarab.x-scarabs[1].x,scarab.y-scarabs[1].y
                        if dx*dx+dy*dy<=64 then cluster=cluster+1 end
                    end
                end
                local u=unit(target)
                local stationary_ranged=c.stationary and c.role=="DPS" and class~="rogue" and u and u.distance>=30
                if not c.main and swarm and c.swarm_anchor and target==c.boss and not stationary_ranged then
                    combat.stop();spells.stop_auto_repeat()
                    s.suppressed.swarm=(s.suppressed.swarm or 0)+1
                elseif c.role=="Tank" and not c.main and target==c.boss and main and main.alive and not c.offtank_assist then
                    combat.stop(); s.suppressed.offtank=s.suppressed.offtank+1
                    refresh("Holy Shield",me_guid,2)
                elseif u then
                    local melee=c.role=="Tank" or class=="rogue"
                    local guard_tank=c.stationary and c.role=="Tank" and not c.main and class=="paladin" and u.entry==16573
                    if not melee and not me.casting() and not (swarm and c.swarm_anchor) and (s.reposition_target==target or u.distance>37) then
                        local moved
                        if c.stationary and c.arena_center then moved=stationary_anchor(boss)
                        else moved=act.approach{unit=target,range=27,timeout=4} end
                        record({at_ms=now(),op="ranged_regroup",target=target,outcome=moved})
                        s.reposition_target=nil
                    end
                    if c.main and (not swarm or c.stationary) and not kite_index and not kite_parked then
                        if not (swarm and c.stationary) then
                            local health=me.health()
                            if health.current/math.max(1,health.max)<.60 then cast("Shield Wall",me_guid,true,.60) end
                            health=me.health()
                            if health.current/math.max(1,health.max)<.40 then cast("Last Stand",me_guid,true,.40) end
                        end
                        if me.power().current<150 then cast("Bloodrage",me_guid,true) end
                    end
                    if c.main and maintain_shout() then
                        -- The next tick still checks Swarm/movement first.
                    elseif c.main and s.kite_finished_cycle==phase_cycle and boss.distance>(c.melee_hold or 12) then
                        -- Stay on the dry bridge and let native pursuit bring
                        -- the boss back. A direct approach from here can cut
                        -- across the lower slime trench.
                        combat.stop();s.phases.bridge_hold_ms=now()
                    elseif c.role=="DPS" and target==c.boss and boss.threat_pct and boss.threat_pct>85 then
                        combat.stop(); spells.stop_auto_repeat(); last_auto,auto_requested=nil,nil
                        s.suppressed.threat=s.suppressed.threat+1
                        if class=="hunter" then cast("Feign Death",me_guid); wait(2)
                        elseif class=="warlock" then cast("Soulshatter",me_guid)
                        elseif class=="mage" then cast("Invisibility",me_guid) end
                    elseif guard_tank and stationary_guard_wait(u,own_hp,power) then
                        -- Keep the add in the healers' supported area; no chase.
                    elseif not melee and me.casting() then
                        s.channel_waits=(s.channel_waits or 0)+1
                    else
                        if kite_request then await(move.stop(),2); kite_request=nil end
                        if c.main then kite_index=nil end
                        local melee_range=target==c.boss and (c.melee_hold or 12) or 5
                        if melee and u.distance>melee_range and not guard_tank and not (swarm and c.swarm_anchor) then
                            local result=act.approach{unit=target,range=target==c.boss and (c.melee_approach or 10) or 3.5,timeout=4}
                            if not result.ok then record({at_ms=now(),op="act.approach",outcome=result}) end
                        elseif not melee and u.distance<ranged_clearance then
                            if c.stationary and c.arena_center then stationary_anchor(boss)
                            else
                                local p=me.position(); local dx,dy=p.x-u.x,p.y-u.y; local length=math.max(1,math.sqrt(dx*dx+dy*dy))
                                move_to(u.x+dx/length*16,u.y+dy/length*16,c.floor_z)
                            end
                        end
                        -- BEGIN melee contact actions
                        if melee and rogue_contact(target,swarm,melee_range) then
                            await(move.face(target),2)
                            if rogue_contact(target,swarm,melee_range) then await(combat.attack(target),2) end
                        end
                        -- END melee contact actions
                        if class=="warrior" then
                            -- UNIT_FIELD_TARGET also follows random spell focus.
                            -- Only a recent native boss melee on another owned
                            -- raider corroborates a need to recover the boss.
                            if c.main and boss_melee_on_other() then cast("Taunt",c.boss) end
                            cast("Shield Block",me_guid,true)
                            local clap=aura(target,"Thunder Clap",true)
                            local demo=aura(target,"Demoralizing Shout",true)
                            if (nearby_scarabs>0 or not clap or (clap.seconds_left or 30)<3) and cast("Thunder Clap",me_guid) then
                            elseif (not demo or (demo.seconds_left or 30)<3) and cast("Demoralizing Shout",me_guid) then
                            else
                                if not cast("Shield Slam",target) and not cast("Revenge",target) then cast("Devastate",target) end
                            end
                            -- Keep the next-swing request asynchronous: waiting
                            -- for a swing must not postpone movement/phase checks.
                            if s.heroic_request then
                                local completed=result(s.heroic_request.id)
                                if completed and completed.ok~=nil then
                                    record({at_ms=s.heroic_request.at_ms,completed_ms=now(),op="queued_heroic_strike",outcome=completed,target=s.heroic_request.target})
                                    if completed.ok then s.actions=s.actions+1 end
                                    if not completed.ok and completed.error and completed.error.code=="timeout" then s.heroic_unresolved=true end
                                    s.heroic_request=nil
                                end
                            elseif not s.heroic_unresolved and me.power().current>600 then
                                local strike=spells.find("Heroic Strike")
                                if strike and spells.check(strike.id,target).usable then
                                    local request=spells.cast(strike.id,target)
                                    s.heroic_request={id=request.id,at_ms=now(),target=target}
                                end
                            end
                        elseif class=="paladin" then
                            if not guard_tank and (target~=c.boss or not main or not main.alive) and u.target~=me_guid then cast("Hand of Reckoning",target) end
                            if own_hp<.5 then cast("Divine Protection",me_guid,true) end
                            if c.maintain_sanctuary then refresh("Blessing of Sanctuary",me_guid,30) end
                            if power.current<power.max*.85 and not aura(me_guid,"Divine Plea") then cast("Divine Plea",me_guid) end
                            if nearby_scarabs>=3 and cast("Holy Wrath",me_guid) then
                            elseif nearby_scarabs>0 and cast("Consecration",me_guid) then
                            elseif not refresh("Holy Shield",me_guid,2) then
                                if not cast("Hammer of the Righteous",target) and not cast("Shield of Righteousness",target) and not cast("Avenger's Shield",target) then
                                    if not cast("Judgement of Light",target) then cast("Consecration",me_guid) end
                                end
                            end
                        elseif class=="rogue" then
                            local cp=me.combo_points()
                            local area=nearby_scarabs>=3 and cast("Fan of Knives",me_guid)
                            local contact=rogue_contact(target,swarm,melee_range)
                            if not area and contact then
                                if cp and cp.target==target and cp.points>=4 then
                                    if not aura(me_guid,"Slice and Dice") then cast("Slice and Dice",target) else cast("Eviscerate",target) end
                                else cast("Sinister Strike",target) end
                            end
                            if area or contact then
                                cast("Blade Flurry",me_guid,true); cast("Adrenaline Rush",me_guid,true)
                            end
                        elseif class=="mage" then
                            if power.current<power.max*.25 and cast("Evocation",me_guid) then
                            elseif cluster>=3 and cast_area("Blizzard",scarabs[1]) then
                            else
                                if not me.pet() then cast("Summon Water Elemental",me_guid) end
                                maintain_pet(target); cast("Icy Veins",me_guid,true); cast("Frostbolt",target)
                            end
                        elseif class=="warlock" then
                            maintain_pet(target)
                            if execute_target(target,u) then
                            elseif cluster>=3 and not aura(scarabs[1].guid,"Seed of Corruption",true) and cast("Seed of Corruption",scarabs[1].guid) then
                            elseif not refresh("Corruption",target,2) and not refresh("Unstable Affliction",target,2) and not refresh("Curse of Agony",target,2) then
                                if not cast("Haunt",target) then cast("Shadow Bolt",target) end
                            end
                            if power.current<power.max*.25 and own_hp>.6 then cast("Life Tap",me_guid) end
                        elseif class=="hunter" then
                            maintain_pet(pet_target or target)
                            local base_cast=cast
                            local range_refused=false
                            local function cast(name,guid,instant)
                                if guid~=me_guid and range_refused then return false end
                                local acknowledged,reason=base_cast(name,guid,instant,nil,nil,guid~=me_guid and ranged_clearance or nil)
                                if guid~=me_guid and reason=="too_close" then range_refused=true end
                                return acknowledged,reason
                            end
                            local function refresh(name,guid,seconds)
                                local value=aura(guid,name,true)
                                if not value or (value.seconds_left and value.seconds_left<seconds) then return cast(name,guid) end
                                return false
                            end
                            local viper=aura(me_guid,"Aspect of the Viper",true)
                            if power.current<power.max*.20 and not viper then cast("Aspect of the Viper",me_guid)
                            elseif power.current>power.max*.60 and viper then cast("Aspect of the Dragonhawk",me_guid) end
                            local ready,observed,distance=range_clear(target,ranged_clearance,"Auto Shot")
                            if not ready then
                                if last_auto or auto_requested then spells.stop_auto_repeat() end
                                last_auto,auto_requested,auto_requested_ms=nil,nil,nil
                                s.hunter_range_hold={target=target,pet=pet_target or target,distance=distance,observed_ms=now()}
                                if observed and observed.alive and cluster>=3 and not pack_warning() then cast_area("Volley",scarabs[1]) end
                            else
                                s.hunter_range_hold=nil
                                if auto_requested==target and last_auto~=target then
                                    for _,event in ipairs(combat.log(auto_requested_ms)) do
                                        if event.spell==75 and event.src and event.src.guid==me_guid and event.dst and event.dst.guid==target then
                                            last_auto=target; s.auto_shot={target=target,confirmed=true,source="native combat log"}; break
                                        end
                                    end
                                end
                                if last_auto~=target and (auto_requested~=target or now()-auto_requested_ms>8000) and
                                        range_clear(target,ranged_clearance,"Auto Shot") then
                                    auto_requested,auto_requested_ms=target,now()
                                    local result=await(spells.cast(75,target),.1)
                                    record({at_ms=now(),op="auto_shot",outcome=result})
                                    if result.ok then last_auto=target; s.auto_shot={target=target,confirmed=true,source="server cast outcome"}
                                    else
                                        s.auto_shot={target=target,confirmed=false,source="request pending or refused",outcome=result}
                                        if result.error and result.error.code=="too_close" then range_refused=true end
                                    end
                                end
                                if not range_refused then cast("Rapid Fire",me_guid,true) end
                                if execute_target(target,observed,cast) then
                                elseif cluster>=3 and not pack_warning() and cast_area("Volley",scarabs[1]) then
                                elseif not refresh("Serpent Sting",target,2) then
                                    if not cast("Chimera Shot",target) and not cast("Aimed Shot",target) and not cast("Arcane Shot",target) then cast("Steady Shot",target) end
                                end
                            end
                        elseif class=="shaman" then
                            if power.current<power.max*.60 then cast("Thunderstorm",me_guid) end
                            if request_raid_haste() then
                                -- Give the retained raid-haste submission its tick.
                            elseif not successful["Totem of Wrath"] or now()-successful["Totem of Wrath"]>100000 then
                                cast("Totem of Wrath",me_guid)
                            elseif not successful["Mana Spring Totem"] or now()-successful["Mana Spring Totem"]>100000 then
                                cast("Mana Spring Totem",me_guid)
                            elseif not successful[air_totem] or now()-successful[air_totem]>100000 then
                                cast(air_totem,me_guid)
                            elseif cluster>=2 and cast("Chain Lightning",scarabs[1].guid) then
                            elseif not refresh("Flame Shock",target,2) then
                                cast("Elemental Mastery",me_guid,true)
                                if not cast("Lava Burst",target) then cast("Lightning Bolt",target) end
                            end
                        end
                    end
                end
            end
            wait(.12)
        end
        end
    end
    combat.stop(); spells.stop_casting(); spells.stop_auto_repeat()
    s.done=true; s.ended_ms=now(); s.reason=s.reason or (me.alive() and "bounded_window" or "died")
end)

-- Bounded five-player exercise. All combat and movement are ordinary SDK actions.
deadmines_owner = deadmines_config.owner
deadmines_state = {actions=0,failures={},attempts={},phase="preparing",talent_policy="role priorities; 11 points at level 20"}
task.spawn("deadmines_driver", function()
    local c,s=deadmines_config,deadmines_state
    local entrance={x=-16.4,y=-383.07,z=61.78}
    local deadline
    local function record(op,r)
        if #s.attempts<120 then s.attempts[#s.attempts+1]={at_ms=now(),op=op,result=r} end
        if r.ok then s.actions=s.actions+1 else
            local code=op..":"..((r.error or {}).code or "unknown")
            s.failures[code]=(s.failures[code] or 0)+1
        end
        return r.ok
    end
    local function cast(name,target)
        local sp=spells.find(name)
        if not sp then return false end
        local check=spells.check(sp.id,target)
        if not check.usable and check.reason~="unit_not_infront" and check.reason~="out_of_range" and check.reason~="line_of_sight" then return false end
        local r=act.cast(sp.id,target,{approach=true,max_move_yards=20,max_time_s=5})
        local ok=record(name,r)
        if not ok and r.error and (r.error.code=="move_limit" or r.error.code=="line_of_sight") and me.guid()~=c.leader then
            -- The movement allowance bounds a cast correction. Rejoining the
            -- tank is a separate, explicit controller decision after refusal.
            s.regroups=(s.regroups or 0)+1
            record("regroup",act.approach{unit=c.leader,range=7,timeout=10})
        end
        return ok
    end
    local function buff(name,target)
        local sp=spells.find(name)
        if sp then
            local r=act.buff(sp.id,target)
            if not r.ok and r.error and r.error.code=="cooldown" then
                wait(math.min(2,math.max(.1,spells.cooldown(sp.id)/1000)))
                r=act.buff(sp.id,target)
            end
            return record(name,r)
        end
        return false
    end
    local function read_unit(guid)
        -- A rich lookup can spend a substantial part of a wall-time execution
        -- slice on geometry. Do not concatenate several of those slices.
        wait(.01)
        local u=units.get(guid)
        wait(.01)
        return u
    end
    local function framed_members()
        wait(.01)
        local members=(group.info() or {}).members or {}
        wait(.01)
        return members
    end
    local function framed_ally(guid,members)
        for _,m in ipairs(members or framed_members()) do
            if m.guid==guid and m.in_range then
                local p=m.position or {}
                return {guid=guid,alive=m.alive,x=p.x,y=p.y,z=p.z,distance=m.distance,
                    target=m.target,in_combat=m.in_combat,health=m.health}
            end
        end
    end
    local function ally(guid,frame_lookup)
        local function frame()
            if frame_lookup then return frame_lookup(guid) end
            return framed_ally(guid)
        end
        if not units.observe then
            -- Party frames already contain health, pose and target. A rich
            -- units.get would add an irrelevant route to the same teammate.
            return frame()
        end
        local u=units.observe(guid)
        if not u then return nil end
        -- Sparse raw fields are unknown. Obtain the party-frame observation
        -- when a living/ghost decision needs evidence absent from the raw API.
        if u.health==nil or u.player_flags==nil then
            local known=frame()
            if known then return known end
        end
        local ghost=u.player_flags~=nil and math.floor(u.player_flags/16)%2==1
        local alive
        if u.health==0 then alive=false
        elseif u.health~=nil and u.player_flags~=nil then alive=u.health>0 and not ghost end
        local in_combat
        if u.unit_flags~=nil then in_combat=math.floor(u.unit_flags/524288)%2==1 end
        return {guid=guid,alive=alive,x=u.position and u.position.x,y=u.position and u.position.y,
            z=u.position and u.position.z,distance=u.distance,target=u.target,
            in_combat=in_combat,
            health={current=u.health or 0,max=u.max_health or 0}}
    end
    local function party_members()
        if units.observe and c.roster_guids then
            local members={}
            local frames
            local function frame(guid)
                frames=frames or framed_members()
                return framed_ally(guid,frames)
            end
            for guid in c.roster_guids:gmatch("[^,]+") do
                if guid~=me.guid() then
                    local u=ally(guid,frame)
                    members[#members+1]={guid=guid,alive=u and u.alive,in_range=u and u.z~=nil,
                        position=u and {x=u.x,y=u.y,z=u.z},distance=u and u.distance,
                        health=u and u.health or {current=0,max=0}}
                end
            end
            return members
        end
        return framed_members()
    end
    local function party_together()
        local here=me.position()
        for _,member in ipairs(party_members()) do
            local p=member.position
            if not member.alive or not member.in_range or not p or p.z==nil
                or math.abs(p.z-here.z)>4 or not member.distance
                or member.distance>(member.guid==c.healer and 23 or 18) then return false end
        end
        return true
    end
    local function pullable(u)
        return u and u.alive and u.reaction=="hostile" and u.reachable==true and u.in_sight==true
            and u.z~=nil and math.abs(u.z-me.position().z)<=4 and party_together()
    end
    local function recover_wipe()
        -- One release and one corpse-run per observed wipe. A timeout is not
        -- permission to release/reclaim again; retain the actual final state.
        s.recovery={started_ms=now()}; s.phase="recovering"
        deadline=math.max(deadline,now()+420000+30000*simulation_speed())
        if not me.ghost() then
            local released=await(death.release(),12*simulation_speed())
            record("wipe_release",released); s.recovery.release=released
            if not me.ghost() then s.recovery.finished_ms=now(); s.phase="recovery_failed"; return end
        end
        local corpse=await(death.corpse(),6*simulation_speed())
        s.recovery.corpse=corpse
        if not record("wipe_corpse",corpse) then s.recovery.finished_ms=now(); s.phase="recovery_failed"; return end
        -- Cold geometry is wall-time work; warm it before the helper's shorter
        -- game-time route lookup. This performs no movement or resurrection.
        local p=corpse.data
        local req=world.path(p.x,p.y,p.z)
        local path=await(req,30*simulation_speed())
        if not path.ok and path.error and path.error.code=="wait_timeout" and req.id then world._cancel(req.id) end
        -- Long graveyard paths contain thousands of points. Keep bounded
        -- evidence in the frequently sampled state; raw SDK events retain the
        -- request/result, and the recovery helper obtains its own route.
        local data=path.data or {}; local waypoints=data.waypoints or {}
        local brief={ok=path.ok,error=path.error,data={reachable=data.reachable,gap=data.gap,
            waypoint_count=#waypoints,first=waypoints[1],last=waypoints[#waypoints]}}
        s.recovery.path=brief; record("wipe_route",brief)
        if not path.ok then s.recovery.finished_ms=now(); s.phase="recovery_failed"; return end
        local recovered=act.recover{safe=true,rest=false,timeout_s=300,max_attempts=1,allow_spirit_fallback=false}
        s.recovery.result=recovered; record("wipe_recover",recovered)
        s.recovery.alive=me.alive() and not me.ghost()
        s.recovery.finished_ms=now(); s.phase=recovered.ok and "recovered" or "recovery_failed"
    end
    local function advance(point)
        local here=me.position()
        if act.dist(point.x,point.y)<=3 and math.abs(here.z-point.z)<=3 then
            s.arrival={position=here,destination=point,at_ms=now()}
            s.phase="at_destination"; c.advance=false; return
        end
        -- Move a short prefix of the supported route, then let the coordinator
        -- observe party spacing before requesting another leg. Interpolate
        -- along that route, never directly through a wall toward the final goal.
        s.phase="planning_route"
        -- Geometry work has a bounded real-time budget. Await uses game time,
        -- so preserve that budget when the simulation is accelerated.
        local path=await(world.path(point.x,point.y,point.z),30*simulation_speed())
        if not path.ok then record("advance_path",path); return end
        if deadmines_owner~=c.owner or not c.advance then s.phase="route_cancelled"; return end
        if (c.ending or now()>=c.end_at_ms) and
            (point.x-entrance.x)^2+(point.y-entrance.y)^2+(point.z-entrance.z)^2>9 then
            s.cancelled_plan={reason="active_window_ended_during_route_query",at_ms=now(),destination=point}
            s.phase="waiting_to_return"; return
        end
        local dest
        -- A curved prefix can end beside its start despite twelve yards of
        -- walking. Extend along the supported route until the endpoint clears
        -- the arrival tolerance, while keeping each requested leg bounded.
        for budget=12,24,2 do
            local previous,left=me.position(),budget
            local candidate
            for _,p in ipairs(path.data.waypoints or {}) do
                local gap=math.sqrt((p.x-previous.x)^2+(p.y-previous.y)^2+(p.z-previous.z)^2)
                if gap>left then
                    local f=left/gap
                    candidate={x=previous.x+(p.x-previous.x)*f,y=previous.y+(p.y-previous.y)*f,z=previous.z+(p.z-previous.z)*f}
                    break
                end
                candidate=p; left=left-gap; previous=p
            end
            if candidate and (act.dist(candidate.x,candidate.y,candidate.z)>=6 or act.dist(point.x,point.y,point.z)<=6) then
                dest=candidate; break
            end
        end
        if not dest then
            s.stall={reason="route_prefix_inside_arrival_tolerance",position=me.position(),at_ms=now()}
            s.phase="stalled"; c.advance=false; wait(1); return
        end
        if dest and act.dist(dest.x,dest.y,dest.z)>1 then
            local before=me.position()
            s.phase="advancing"
            s.advance_legs=(s.advance_legs or 0)+1
            local moved=act.go_to{x=dest.x,y=dest.y,z=dest.z,map=36,tries=1,tolerance=3,vertical_tolerance=3,
                on_attacked=function() return act.fail("advance","interrupted","combat started") end}
            record("advance",moved)
            if moved.ok and act.dist(before.x,before.y,before.z)<.25 then
                s.stall={reason="successful_leg_without_progress",position=me.position(),destination=dest,at_ms=now()}
                s.phase="stalled"
                c.advance=false
                wait(1)
            end
        end
    end
    local class=me.class()
    local policies={warrior={"Shield Specialization","Anticipation","Last Stand"},
        priest={"Healing Focus","Improved Renew","Holy Specialization","Divine Fury"},
        rogue={"Improved Sinister Strike","Dual Wield Specialization","Malice"},
        mage={"Improved Frostbolt","Ice Shards","Precision"},
        paladin={"Benediction","Improved Judgements","Heart of the Crusader","Seal of Command"}}
    for _=1,11 do
        if talents.points()==0 then break end
        local choices={}
        for _,tree in ipairs(talents.list().trees) do for _,t in ipairs(tree.talents) do
            if t.available then choices[t.name]=t.id end
        end end
        local id
        for _,name in ipairs(policies[class]) do if choices[name] then id=choices[name]; break end end
        if not id or not record("talents.learn",await(talents.learn(id))) then break end
    end
    s.unspent_talents=talents.points()
    if class=="warrior" then cast("Defensive Stance",me.guid())
    elseif class=="priest" then
        buff("Inner Fire",me.guid())
        buff("Power Word: Fortitude",me.guid())
        for _,member in ipairs(party_members()) do buff("Power Word: Fortitude",member.guid) end
    elseif class=="mage" then buff("Frost Armor",me.guid())
    elseif class=="paladin" then buff("Seal of Righteousness",me.guid()) end
    s.phase="ready"
    while c.go==false and deadmines_owner==c.owner do wait(.2) end
    if deadmines_owner~=c.owner then return end
    s.started_ms=now()
    deadline=c.end_at_ms+(c.closing_seconds or 300)*1000
    local res_sent={}
    local event_seq=events.seq()
    local killed={}
    while (now()<deadline or (c.wipe_recover and not s.recovery)) and deadmines_owner==c.owner do
        if c.wipe_recover and not s.recovery and (not me.alive() or me.ghost()) then
            recover_wipe()
            -- Recovery ends this combat attempt; only observed return/rest is
            -- allowed afterward, never another pull after a successful res.
            c.ending=true
        elseif not me.alive() or me.ghost() then
            if s.recovery then s.phase="recovery_failed"; wait(.5)
            else
            s.phase="awaiting_resurrection"
            local accepted=await(death.accept_res())
            if accepted.ok then record("accept_res",accepted) end
            wait(.5)
            end
        else
        local threats=units.threats()
        wait(.01)
        local ending=c.ending or now()>=c.end_at_ms
        local next_seq=events.seq()
        for _,event in ipairs(events.query{since=event_seq,types={"kill","party_kill"},last=100}) do
            local victim=event.data and event.data.victim
            if victim and victim.guid then killed[victim.guid]=true end
        end
        event_seq=next_seq
        local target,unresolved
        if s.focus_guid then
            local previous
            for _,u in ipairs(threats) do if u.guid==s.focus_guid then previous=u; break end end
            if not previous and not killed[s.focus_guid] then previous=read_unit(s.focus_guid) end
            if killed[s.focus_guid] or (previous and previous.alive==false) then
                s.focus_guid=nil; s.focus_missing_ms=nil
            elseif previous and previous.alive then
                -- A fleeing wounded enemy can leave the immediate threat list
                -- while still alive. Keep focus instead of starting a new pull.
                target=previous; s.focus_missing_ms=nil
            else
                unresolved=true
                s.focus_missing_ms=s.focus_missing_ms or now()
                if now()-s.focus_missing_ms>5000 then
                    s.target_attention={reason="engaged_target_missing_without_death",guid=s.focus_guid,at_ms=now()}
                    c.ending=true; ending=true
                end
            end
        end
        if not target then
            for _,u in ipairs(threats) do if u.alive and not killed[u.guid] then target=u; break end end
        end
        if not target and not unresolved and not ending and c.pull_allowed and c.target then
            local candidate=read_unit(c.target)
            if pullable(candidate) then target=candidate end
        end
        local resurrecting=false
        if not me.in_combat() and (class=="priest" or class=="paladin") then
            for _,member in ipairs(party_members()) do
                if member.alive==false and member.in_range and (not res_sent[member.guid] or now()-res_sent[member.guid]>30000) then
                    s.phase="resurrecting"
                    if cast(class=="priest" and "Resurrection" or "Redemption",member.guid) then
                        res_sent[member.guid]=now(); s.resurrections=(s.resurrections or 0)+1
                        resurrecting=true; wait(.5); break
                    end
                end
            end
        end
        if resurrecting then
            -- The offered character accepts on its next bounded dead-state tick.
        elseif class=="priest" then
            local lowest,fraction=me.guid(),act.hp()
            for _,member in ipairs(party_members()) do
                if member.alive and member.health.max>0 and member.health.current/member.health.max<fraction then
                    lowest,fraction=member.guid,member.health.current/member.health.max
                end
            end
            if fraction<.84 then
                s.phase="healing"
                if fraction<.35 then cast("Power Word: Shield",lowest) end
                cast(fraction<.45 and "Flash Heal" or "Heal",lowest)
            elseif me.in_combat() then s.phase="watching_health"; wait(.25)
            else
                s.phase="resting"
                if act.mana()<.85 or act.hp()<.9 then record("rest",act.rest{hp=.95,mana=.95,max_s=25})
                else
                    local lead=ally(c.leader)
                    if lead then
                        local separated=lead.z~=nil and math.abs(lead.z-me.position().z)>4
                        if separated or (lead.distance and lead.distance>(ending and 8 or 23)) then
                            s.phase=separated and "rejoining_floor" or "following"
                            record("follow",act.approach{unit=c.leader,range=(separated or ending) and 6 or 20,timeout=12})
                        end
                    end
                end
            end
        elseif target and target.alive then
            s.phase="combat"; s.target=target.guid
            if class=="warrior" then
                for _,u in ipairs(threats) do
                    if u.alive and u.target==c.healer then target=u; s.rescuing=u.guid; break end
                end
            else
                local lead=ally(c.leader)
                local assist=lead and lead.target and read_unit(lead.target)
                if not target.fleeing and lead and lead.in_combat and assist and assist.alive and assist.in_combat and assist.reaction=="hostile" then target=assist end
            end
            if not unresolved then s.focus_guid=target.guid end
            if class=="warrior" or class=="rogue" or class=="paladin" then
                if target.distance>4 then record("approach",act.approach{unit=target.guid,range=3,timeout=5}) end
                if not ending or #units.threats()>0 then move.face(target.guid); combat.attack(target.guid) end
            end
            if class=="warrior" then
                -- Pick up a hostile attacking a healer before continuing focus.
                for _,u in ipairs(threats) do if u.target and u.target~=me.guid() then cast("Taunt",u.guid); break end end
                if not cast("Revenge",target.guid) then
                    if not cast("Sunder Armor",target.guid) then cast("Heroic Strike",target.guid) end
                end
                cast("Thunder Clap",me.guid()); cast("Shield Block",me.guid())
            elseif class=="rogue" then
                if not cast("Eviscerate",target.guid) then cast("Sinister Strike",target.guid) end
            elseif class=="mage" then cast("Frostbolt",target.guid)
            elseif class=="paladin" then
                if not cast("Judgement of Light",target.guid) then cast("Exorcism",target.guid) end
            end
        elseif not me.in_combat() then
            s.phase="resting"
            combat.stop()
            if act.hp()<.90 or act.mana()<.85 then record("rest",act.rest{hp=.95,mana=.95,max_s=25})
            elseif me.guid()~=c.leader then
                local lead=ally(c.leader)
                if lead and ((lead.distance and lead.distance>9) or (lead.z~=nil and math.abs(lead.z-me.position().z)>4)) then
                    record("follow",act.approach{unit=c.leader,range=6,timeout=12})
                end
            elseif c.advance and (c.point or ending) and not s.focus_guid then
                if party_together() then
                    s.phase="advancing"
                    -- The local game deadline must change direction even when
                    -- the supervisor is still waiting on a slow observation.
                    advance(ending and entrance or c.point)
                else s.phase="waiting_for_party" end
            end
        end
        end
        wait(.2)
    end
    if deadmines_owner==c.owner then combat.stop(); spells.stop_casting(); spells.stop_auto_repeat() end
    s.done=true; s.ended_ms=now(); s.phase=(me.alive() and not me.ghost()) and "window_complete" or "dead"
end)

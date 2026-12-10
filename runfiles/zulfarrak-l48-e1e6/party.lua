-- Bounded five-player exercise. All combat and movement are ordinary SDK actions.
zulfarrak_owner = zulfarrak_config.owner
zulfarrak_state = {actions=0,failures={},attempts={},phase="preparing",talent_policy="role priorities; 26 points at level 48"}
task.spawn("zulfarrak_driver", function()
    local c,s=zulfarrak_config,zulfarrak_state
    local deadline=c.end_at_ms+(c.closing_seconds or 600)*1000
    local function record(op,r)
        s.last_operation=op; s.last_result=r; s.last_action_ms=now()
        if #s.attempts>=80 then table.remove(s.attempts,1) end
        s.attempts[#s.attempts+1]={at_ms=now(),op=op,result=r}
        if r.ok then s.actions=s.actions+1 else
            local code=op..":"..((r.error or {}).code or "unknown")
            s.failures[code]=(s.failures[code] or 0)+1
        end
        return r.ok
    end
    local function cast(name,target)
        wait(.03)
        local sp=spells.find(name)
        if not sp then return false end
        local check=spells.check(sp.id,target)
        if not check.usable and check.reason~="unit_not_infront" and check.reason~="out_of_range" and check.reason~="line_of_sight" then return false end
        local r=act.cast(sp.id,target,{approach=true,max_move_yards=20,max_time_s=7})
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
        wait(.03)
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
    local function advance(point)
        -- Move a short prefix of the supported route, then let the coordinator
        -- observe party spacing before requesting another leg. Interpolate
        -- along that route, never directly through a wall toward the final goal.
        s.phase="planning_route"
        -- Geometry work has a bounded real-time budget. Await uses game time,
        -- so preserve that budget when the simulation is accelerated.
        local path=await(world.path(point.x,point.y,point.z),30*simulation_speed())
        if not path.ok then record("advance_path",path); return end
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
            s.phase="route_wait"; s.stall=nil; c.advance=false; wait(1); return
        end
        if dest and act.dist(dest.x,dest.y,dest.z)>1 then
            local before=me.position()
            s.phase="advancing"
            s.advance_legs=(s.advance_legs or 0)+1
            local moved=act.go_to{x=dest.x,y=dest.y,z=dest.z,map=209,tries=1,tolerance=3,vertical_tolerance=3,
                on_attacked=function() return act.fail("advance","interrupted","combat started") end}
            record("advance",moved)
            if moved.ok and act.dist(before.x,before.y,before.z)<.25 then
                s.stall={reason="successful_leg_without_progress",position=me.position(),destination=dest,at_ms=now()}
                s.phase="route_wait"
                c.advance=false
                wait(1)
            end
        end
    end
    local class=me.class()
    if not c.resume then
    local policies={
        warrior={"Shield Specialization","Toughness","Anticipation","Improved Revenge","Last Stand","Concussion Blow","Incite","Shield Mastery","Improved Bloodrage","Gag Order","One-Handed Weapon Specialization","Improved Defensive Stance","Vitality","Focused Rage","Puncture","Vigilance"},
        priest={"Healing Focus","Divine Fury","Holy Specialization","Improved Healing","Spiritual Healing","Inspiration","Holy Reach","Desperate Prayer","Improved Renew","Spirit of Redemption","Spell Warding","Spiritual Guidance","Holy Concentration","Surge of Light","Holy Nova","Blessed Recovery"},
        rogue={"Improved Sinister Strike","Dual Wield Specialization","Precision","Lightning Reflexes","Blade Flurry","Aggression","Weapon Expertise","Deflection","Malice","Adrenaline Rush","Vitality","Combat Potency","Blade Twisting","Improved Slice and Dice","Endurance"},
        mage={"Improved Frostbolt","Ice Shards","Precision","Piercing Ice","Shatter","Cold Snap","Arctic Reach","Ice Floes","Improved Blizzard","Frostbite","Ice Barrier","Frost Channeling","Empowered Frostbolt","Winter's Chill","Improved Cone of Cold","Permafrost"},
        paladin={"Benediction","Improved Judgements","Heart of the Crusader","Seal of Command","Conviction","Sanctity of Battle","Pursuit of Justice","Crusade","Two-Handed Weapon Specialization","Deflection","Sanctified Retribution","Vengeance","The Art of War","Judgements of the Wise","Repentance","Divine Purpose","Improved Blessing of Might"}}
    for _=1,math.max(0,me.level()-9) do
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
        for _,member in ipairs(group.info().members) do buff("Power Word: Fortitude",member.guid) end
    elseif class=="mage" then buff(spells.find("Ice Armor") and "Ice Armor" or "Frost Armor",me.guid()); buff("Arcane Intellect",me.guid())
    elseif class=="paladin" then
        buff(spells.find("Seal of Command") and "Seal of Command" or "Seal of Righteousness",me.guid())
        buff("Blessing of Might",me.guid())
        for _,member in ipairs((group.info() or {}).members or {}) do
            local u=units.get(member.guid)
            buff(u and (u.class=="priest" or u.class=="mage") and "Blessing of Wisdom" or "Blessing of Might",member.guid)
        end
    end
    end -- resuming a watchdog keeps existing talents and auras
    s.unspent_talents=talents.points()
    s.phase="ready"
    local res_sent={}
    local interaction_seen={}
    local last_buff=now()
    local function interact(q)
        if q.kind=="gossip" then
            local npc
            for _,u in ipairs(units.nearby(90)) do if u.entry==q.entry and u.alive then npc=u;break end end
            if not npc then return act.fail("interaction","npc_not_seen","gossip NPC not visible") end
            local r=act.approach{unit=npc.guid,range=3,timeout=15}
            if not r.ok then return r end
            local opened=await(gossip.open(npc.guid),8)
            s.gossip_open=opened
            if not opened.ok then return opened end
            return await(gossip.select(q.index or 0),8)
        end
        if q.kind=="move" then
            return act.go_to{x=q.x,y=q.y,z=q.z,map=209,tries=1,tolerance=3,vertical_tolerance=3,
                on_attacked=function() return act.fail("interaction","interrupted","combat started") end}
        end
        if q.kind=="quest_accept" or q.kind=="quest_turnin" then
            local npc
            for _,u in ipairs(units.nearby(90)) do if u.entry==q.entry and u.alive then npc=u;break end end
            if not npc then return act.fail("interaction","npc_not_seen","quest giver not visible") end
            local approach=act.approach{unit=npc.guid,range=3,timeout=15}
            if not approach.ok then return approach end
            if q.kind=="quest_accept" then return await(quests.accept(npc.guid,q.quest),12) end
            return await(quests.turn_in(npc.guid,q.quest),12)
        end
        local o=objects.find(q.entry,90)
        if not o then return act.fail("interaction","object_not_seen","requested object is not visible") end
        if o.distance>4 then
            local r=act.go_to{x=o.x,y=o.y,z=o.z,map=209,tries=1,tolerance=3,vertical_tolerance=3,
                on_attacked=function() return act.fail("interaction","interrupted","combat started") end}
            if not r.ok then return r end
        end
        if me.in_combat() then return act.fail("interaction","combat","defend before interacting") end
        if q.kind=="item" then return await(items.use(q.item,o.guid),10) end
        return await(objects.use(o.guid),10)
    end
    while now()<deadline and zulfarrak_owner==c.owner do
        if not me.alive() then
            s.phase="awaiting_resurrection"
            local accepted=await(death.accept_res())
            if accepted.ok then record("accept_res",accepted) end
            wait(.5)
        else
        wait(.03)
        local threats=units.threats()
        local ending=c.ending or now()>=c.end_at_ms
        local target=not ending and c.target and units.get(c.target)
        if not target or not target.alive then target=threats[1] end
        local resurrecting=false
        if me.in_combat() and act.hp()<.30 and items.count(3928)>0 and items.cooldown(3928)==0 then record("health_potion",await(items.use(3928),5)) end
        if me.in_combat() and act.mana()<.18 and string.lower(me.power().type)=="mana" and items.count(6149)>0 and items.cooldown(6149)==0 then record("mana_potion",await(items.use(6149),5)) end
        if not me.in_combat() and now()-last_buff>90000 and act.mana()>.8 then
            if class=="warrior" then buff("Battle Shout",me.guid())
            elseif class=="priest" then
                buff("Inner Fire",me.guid());buff("Power Word: Fortitude",me.guid())
                for _,member in ipairs((group.info() or {}).members or {}) do if member.alive then buff("Power Word: Fortitude",member.guid) end end
            elseif class=="mage" then buff(spells.find("Ice Armor") and "Ice Armor" or "Frost Armor",me.guid()); buff("Arcane Intellect",me.guid())
            elseif class=="paladin" then
        buff(spells.find("Seal of Command") and "Seal of Command" or "Seal of Righteousness",me.guid())
        buff("Blessing of Might",me.guid())
        for _,member in ipairs((group.info() or {}).members or {}) do
            local u=units.get(member.guid)
            buff(u and (u.class=="priest" or u.class=="mage") and "Blessing of Wisdom" or "Blessing of Might",member.guid)
        end
    end
            last_buff=now()
        end
        if not me.in_combat() and (class=="priest" or class=="paladin") then
            for _,member in ipairs((group.info() or {}).members or {}) do
                if not member.alive and member.in_range and (not res_sent[member.guid] or now()-res_sent[member.guid]>30000) then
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
        elseif me.guid()==c.leader and c.interaction and not interaction_seen[c.interaction.id] and not me.in_combat() and #threats==0 then
            local q=c.interaction
            interaction_seen[q.id]=true
            s.phase="interacting"
            s.interaction={key=q.key,id=q.id,pending=true,at_ms=now()}
            local r=interact(q)
            record(q.key,r)
            s.interaction={key=q.key,id=q.id,result=r,at_ms=now()}
        elseif class=="priest" then
            local lowest,fraction=me.guid(),act.hp()
            for _,member in ipairs((group.info() or {}).members or {}) do
                if member.alive and member.health.max>0 and member.health.current/member.health.max<fraction then
                    lowest,fraction=member.guid,member.health.current/member.health.max
                end
            end
            local escort=c.escort_guid and units.get(c.escort_guid)
            if escort and escort.alive and escort.max_health>0 and escort.health/escort.max_health<fraction then
                lowest,fraction=escort.guid,escort.health/escort.max_health
            end
            if fraction<.84 then
                s.phase="healing"
                if fraction<.35 then cast("Power Word: Shield",lowest) end
                cast(fraction<.40 and "Flash Heal" or (spells.find("Greater Heal") and "Greater Heal" or "Heal"),lowest)
            elseif me.in_combat() then s.phase="watching_health"; wait(.25)
            elseif c.escort_travel and escort and escort.alive then
                s.phase="following_escort";record("escort_follow",act.approach{unit=escort.guid,range=5,timeout=3})
            else
                s.phase="resting"
                if act.mana()<.95 or act.hp()<.95 then s.rest_active=true; record("rest",act.rest{hp=.95,mana=.95,max_s=c.escort_guid and 5 or 25}); s.rest_active=false
                else
                    local lead=units.get(c.leader)
                    if lead and (lead.distance>18 or math.abs(lead.z-me.position().z)>3) then record("follow",act.approach{unit=c.leader,range=math.abs(lead.z-me.position().z)>3 and 5 or 14,timeout=10}) end
                end
            end
        elseif target and target.alive then
            s.phase="combat"; s.target=target.guid
            if class=="warrior" and not c.finish_runner then
                for _,u in ipairs(threats) do
                    if u.alive and u.target==c.healer then target=u; s.rescuing=u.guid; break end
                end
            end -- DPS keep the coordinator's live focus even when the tank taunts another attacker.
            if class=="warrior" or class=="rogue" or class=="paladin" then
                if target.distance>4 then record("approach",act.approach{unit=target.guid,range=3,timeout=5}) end
                if not ending or #units.threats()>0 then move.face(target.guid); combat.attack(target.guid) end
            end
            if class=="warrior" then
                -- Pick up a hostile attacking a healer before continuing focus.
                if act.hp()<.35 then cast("Last Stand",me.guid()) end
                if target.casting then cast("Shield Bash",target.guid) end
                for _,u in ipairs(threats) do if u.target and u.target~=me.guid() then cast("Taunt",u.guid); break end end
                if #threats>=3 then
                    if now()-(s.demo_at or 0)>25000 and cast("Demoralizing Shout",me.guid()) then s.demo_at=now() end
                    cast("Thunder Clap",me.guid())
                end
                if not cast("Shield Slam",target.guid) and not cast("Revenge",target.guid) then
                    if not cast("Sunder Armor",target.guid) then cast("Heroic Strike",target.guid) end
                end
                cast("Thunder Clap",me.guid()); cast("Shield Block",me.guid())
            elseif class=="rogue" then
                if target.max_health>9000 then cast("Adrenaline Rush",me.guid()) end
                if target.casting then cast("Kick",target.guid) end
                if #threats>=3 then cast("Blade Flurry",me.guid()) end
                if not cast("Eviscerate",target.guid) then cast("Sinister Strike",target.guid) end
            elseif class=="mage" then
                if #threats>=4 and not c.finish_runner and act.mana()>.4 then
                    local sp=spells.find("Blizzard")
                    if sp and spells.check(sp.id,target.guid).usable then
                        await(move.stop(),2);await(move.face(target.guid),2)
                        local started=now()
                        local r=await(spells.cast_at(sp.id,target.x,target.y,target.z),12)
                        record("Blizzard",r)
                        while r.ok and me.casting() and now()-started<11000 and zulfarrak_owner==c.owner do wait(.2) end
                    else cast("Frostbolt",target.guid) end
                elseif (target.fleeing or c.finish_runner) and target.health<=300 then
                    if not cast("Fire Blast",target.guid) then cast("Frostbolt",target.guid) end
                else cast("Frostbolt",target.guid) end
            elseif class=="paladin" then
                if #threats>=3 and act.mana()>.5 then cast("Consecration",me.guid()) end
                local lead=units.get(c.leader)
                if lead and lead.max_health>0 and lead.health/lead.max_health<.45 then cast("Holy Light",c.leader)
                elseif act.hp()<.30 then cast("Holy Light",me.guid())
                elseif target.fleeing and cast("Hammer of Justice",target.guid) then
                elseif not cast("Judgement of Light",target.guid) then cast("Exorcism",target.guid) end
            end
        elseif not me.in_combat() then
            s.phase="resting"
            combat.stop()
            local escort=c.escort_guid and units.get(c.escort_guid)
            if c.escort_travel and escort and escort.alive then
                s.phase="following_escort";record("escort_follow",act.approach{unit=escort.guid,range=3,timeout=3})
            elseif act.hp()<.95 or act.mana()<.95 then s.rest_active=true; record("rest",act.rest{hp=.95,mana=.95,max_s=c.escort_guid and 5 or 25}); s.rest_active=false
            elseif me.guid()~=c.leader then
                local lead=units.get(c.leader)
                if lead and (lead.distance>9 or math.abs(lead.z-me.position().z)>3) then record("follow",act.approach{unit=c.leader,range=math.abs(lead.z-me.position().z)>3 and 3 or 7,timeout=10}) end
            elseif c.advance and c.point then
                s.phase="advancing"
                advance(c.point)
            end
        end
        end
        wait(.2)
    end
    combat.stop(); spells.stop_casting(); spells.stop_auto_repeat()
    s.done=true; s.ended_ms=now(); s.phase=me.alive() and "window_complete" or "dead"
end)

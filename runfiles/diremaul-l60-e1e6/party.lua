-- Bounded five-player exercise. All combat and movement are ordinary SDK actions.
diremaul_owner = diremaul_config.owner
diremaul_state = {actions=0,failures={},attempts={},phase="preparing",talent_policy="role priorities; 51 points at level 60"}
task.spawn("diremaul_driver", function()
    local c,s=diremaul_config,diremaul_state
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
    local frost_immune={}
    local function tank_target(guid) for _,g in ipairs(c.tank_guids or {}) do if guid==g then return true end end;return false end
    local function inside_pull(u)
        local a=c.combat_anchor
        return not (c.conservative_pull and a) or (u and (u.x-a.x)^2+(u.y-a.y)^2+(u.z-a.z)^2<=(c.melee_leash or 15)^2)
    end
    local function cast(name,target)
        if not target then return false end
        wait(.03)
        local sp=spells.find(name)
        if not sp then return false end
        local check=spells.check(sp.id,target)
        local u=units.get(target)
        if u and u.reaction=="hostile" and not inside_pull(u) and not check.usable and check.reason~="unit_not_infront" then return false end
        if not check.usable and check.reason~="unit_not_infront" and check.reason~="out_of_range" and check.reason~="line_of_sight" then return false end
        -- Readiness can remain usable when nominal range is exceeded. A native
        -- range/LOS refusal must not let the helper move a prison formation.
        local r=act.cast(sp.id,target,{approach=not c.conservative_pull,max_move_yards=20,max_time_s=7})
        local ok=record(name,r)
        if name=="Frostbolt" and not ok and r.error and r.error.code=="immune" then frost_immune[target]=(frost_immune[target] or 0)+1 end
        if not ok and r.error and (r.error.code=="move_limit" or r.error.code=="line_of_sight") and me.guid()~=c.leader and not c.conservative_pull then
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
        if not path.ok then
            record("advance_path",path)
            local d=path.data or {};local w=d.waypoints or {};local last=w[#w]
            if last and d.floor_valid and (d.gap or 999)<=3 and (d.vertical_gap or 999)<=3 then
                record("advance_near_endpoint",act.go_to{x=last.x,y=last.y,z=last.z,map=me.position().map,tries=1,tolerance=2,vertical_tolerance=2,on_attacked=function() return act.fail("advance","interrupted","combat started") end})
            end
            return
        end
        local dest
        -- A curved prefix can end beside its start despite twelve yards of
        -- walking. Extend along the supported route until the endpoint clears
        -- the arrival tolerance, while keeping each requested leg bounded.
        for budget=10,32,2 do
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
            local moved=act.go_to{x=dest.x,y=dest.y,z=dest.z,map=me.position().map,tries=1,tolerance=3,vertical_tolerance=3,
                on_attacked=function() return act.fail("advance","interrupted","combat started") end}
            record("advance",moved)
            -- An interpolated prefix can land between stair surfaces. The
            -- original supported endpoint is a separate bounded fallback.
            if not moved.ok and moved.error and moved.error.code=="route_blocked" and act.dist(point.x,point.y,point.z)<180 then
                record("advance_full_fallback",act.go_to{x=point.x,y=point.y,z=point.z,map=me.position().map,tries=1,tolerance=3,vertical_tolerance=3,on_attacked=function() return act.fail("advance","interrupted","combat started") end})
            end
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
    local policies={warrior={"Shockwave","Sword and Board","Devastate","Critical Block","Vigilance","One-Handed Weapon Specialization","Gag Order","Concussion Blow","Shield Mastery","Last Stand","Improved Revenge","Anticipation","Toughness","Shield Specialization","Incite","Improved Bloodrage","Focused Rage","Improved Defensive Stance","Vitality","Puncture","Improved Thunder Clap","Improved Disciplines"},priest={"Guardian Spirit","Divine Providence","Empowered Healing","Circle of Healing","Serendipity","Spiritual Healing","Spiritual Guidance","Holy Concentration","Inspiration","Improved Healing","Divine Fury","Healing Focus","Holy Specialization","Improved Renew","Desperate Prayer","Spirit of Redemption","Blessed Recovery","Test of Faith","Surge of Light","Holy Reach","Spell Warding","Holy Nova"},rogue={"Killing Spree","Prey on the Weak","Savage Combat","Surprise Attacks","Combat Potency","Vitality","Adrenaline Rush","Blade Flurry","Aggression","Weapon Expertise","Precision","Dual Wield Specialization","Improved Sinister Strike","Lightning Reflexes","Deflection","Endurance","Improved Slice and Dice","Blade Twisting","Throwing Specialization"},mage={"Deep Freeze","Chilled to the Bone","Enduring Winter","Summon Water Elemental","Empowered Frostbolt","Fingers of Frost","Brain Freeze","Winter's Chill","Ice Barrier","Frost Channeling","Shatter","Piercing Ice","Ice Shards","Improved Frostbolt","Precision","Permafrost","Improved Blizzard","Ice Floes","Frostbite","Arctic Reach","Cold Snap","Arctic Winds","Improved Cone of Cold"},paladin={"Divine Storm","Righteous Vengeance","Crusader Strike","Fanaticism","The Art of War","Judgements of the Wise","Vengeance","Sanctified Retribution","Sanctified Wrath","Sanctity of Battle","Conviction","Heart of the Crusader","Seal of Command","Two-Handed Weapon Specialization","Crusade","Improved Judgements","Benediction","Pursuit of Justice","Swift Retribution","Sheath of Light","Divine Purpose","Improved Blessing of Might","Deflection"}}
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
    if class=="warrior" then cast("Defensive Stance",me.guid());buff("Vigilance",c.healer)
    elseif class=="priest" then
        buff("Inner Fire",me.guid())
        buff("Fear Ward",c.leader)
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
        if q.kind=="gossip_or_loot" then
            local observed
            for _,u in ipairs(units.nearby(90)) do if u.entry==q.entry then observed=u;break end end
            if not observed then return act.fail("interaction","npc_not_seen","event NPC or corpse not visible") end
            if observed.alive and observed.reaction=="hostile" then return act.fail("interaction","combat","finish the native fight before looting") end
            local mode={}
            for k,v in pairs(q) do mode[k]=v end
            mode.kind=observed.alive and "gossip" or "loot"
            q=mode
        end
        if q.kind=="object_loot" then
            local o=objects.find(q.entry,90)
            if not o then return act.fail("interaction","object_not_seen","chest not visible") end
            local r=act.go_to{x=o.x,y=o.y,z=o.z,map=me.position().map,tries=1,tolerance=3,vertical_tolerance=3}
            if not r.ok then return r end
            local opened=await(objects.use(o.guid),10)
            s.chest_open=opened
            return opened -- objects.use opens the chest and takes its native loot.
        end
        if q.kind=="loot" then
            local corpse
            for _,u in ipairs(units.nearby(90)) do if (q.guid and u.guid==q.guid) or (not q.guid and u.entry==q.entry and not u.alive) then corpse=u;break end end
            if not corpse then return act.fail("interaction","corpse_not_seen","requested corpse not observed") end
            local r=act.approach{unit=corpse.guid,range=3,timeout=15}
            if not r.ok then
                s.loot_approach_failure=r
                local fresh=units.get(corpse.guid)
                if not fresh or fresh.alive or fresh.distance>5 then return r end
            end
            return await(items.loot(corpse.guid),10)
        end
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
            return act.go_to{x=q.x,y=q.y,z=q.z,map=me.position().map,tries=1,tolerance=3,vertical_tolerance=3,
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
            local r=act.go_to{x=o.x,y=o.y,z=o.z,map=me.position().map,tries=1,tolerance=3,vertical_tolerance=3,
                on_attacked=function() return act.fail("interaction","interrupted","combat started") end}
            if not r.ok then return r end
        end
        if me.in_combat() then return act.fail("interaction","combat","defend before interacting") end
        if q.kind=="item" then return await(items.use(q.item,o.guid),10) end
        if q.spell then return await(objects.use(o.guid,q.spell),12) end
        return await(objects.use(o.guid),12)
    end
    while now()<deadline and diremaul_owner==c.owner do
        if not me.alive() then
            s.phase="awaiting_resurrection"
            local accepted=await(death.accept_res())
            if accepted.ok then record("accept_res",accepted) end
            wait(.5)
        else
        wait(.03)
        if diremaul_avoiding_cloud then wait(.15) else
        local threats=units.threats()
        local ending=c.ending or now()>=c.end_at_ms
        local target=not ending and c.target and units.get(c.target)
        if not target or not target.alive then target=threats[1] end
        if c.conservative_pull and (class=="warrior" or class=="rogue" or class=="paladin") then
            target=c.melee_focus and units.get(c.melee_focus) or nil
            if c.melee_hold and not s.melee_hold then combat.stop() end
            s.melee_hold=c.melee_hold
        end
        if class=="warrior" and c.held_boss then
            local assigned
            if c.role=="tank" or (c.role=="offtank" and units.has_aura(c.leader,16805)) then assigned=c.held_boss
            elseif c.role=="offtank" then assigned=c.held_add or c.held_boss end
            local u=assigned and units.get(assigned);if u and u.alive then target=u end
        end
        local guardian
        if c.gandling then
            for _,u in ipairs(units.nearby(22)) do
                if u.entry==11598 and u.alive and u.attackable and u.in_sight then
                    guardian=u;break
                end
            end
            if guardian then target=guardian;s.guardian_defense=(s.guardian_defense or 0)+1 end
        end
        local cc_unit=c.cc_guid and units.get(c.cc_guid)
        local cc_near=cc_unit and cc_unit.alive and cc_unit.distance<12
        -- Short-radius attacks can reach creatures in the room below. Keep
        -- them off while any unengaged hostile is inside the possible area.
        local safe_area=not cc_near
        for _,u in ipairs(units.nearby(18)) do
            if u.alive and u.attackable and u.reaction~="friendly" and u.type~="critter" and not u.in_combat and u.distance<15 then safe_area=false;break end
        end
        local big_area=safe_area and not c.conservative_pull
        -- Rescue is a ranged defensive action; a blocked melee approach must
        -- never prevent a taunt on an enemy already attacking the party.
        if class=="warrior" then
            local sp=spells.find("Taunt")
            local rescue
            if sp then for _,u in ipairs(threats) do
                if u.alive and u.target and u.target~=me.guid() and not tank_target(u.target) and u.distance<28 and u.in_sight~=false and spells.check(sp.id,u.guid).usable then
                    if not rescue or (u.target==c.healer and rescue.target~=c.healer) then rescue=u end
                end
            end end
            if rescue then record("Taunt",await(spells.cast(sp.id,rescue.guid),3)) end
        end
        if class=="paladin" and c.conservative_pull and not s.prison_seal then
            if buff("Seal of Righteousness",me.guid()) then s.prison_seal=true end
        elseif not c.conservative_pull then s.prison_seal=nil end
        local support_heal
        if class=="paladin" then
            local sp=spells.find("Holy Light")
            local candidates={me.guid()}
            for _,member in ipairs((group.info() or {}).members or {}) do if member.alive and member.in_range then candidates[#candidates+1]=member.guid end end
            local lowest=1
            for _,guid in ipairs(candidates) do
                local u=units.get(guid)
                if sp and u and u.alive and (u.max_health or 0)>0 and (u.distance or 999)<38 and u.in_sight~=false then
                    local f=u.health/u.max_health
                    if f<(tank_target(guid) and .45 or .30) and f<lowest and spells.check(sp.id,guid).usable then support_heal=guid;lowest=f end
                end
            end
        end
        local resurrecting=false
        if me.in_combat() and act.hp()<.30 and items.count(13446)>0 and items.cooldown(13446)==0 then record("health_potion",await(items.use(13446),5)) end
        if me.in_combat() and act.mana()<.18 and string.lower(me.power().type)=="mana" and items.count(13444)>0 and items.cooldown(13444)==0 then record("mana_potion",await(items.use(13444),5)) end
        if not me.in_combat() and now()-last_buff>90000 and act.mana()>.8 then
            if class=="warrior" then buff("Battle Shout",me.guid());buff("Vigilance",c.healer)
            elseif class=="priest" then
                buff("Inner Fire",me.guid());buff("Fear Ward",c.leader);buff("Power Word: Fortitude",me.guid())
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
        if not me.in_combat() and act.hp()>.8 and (class=="priest" or class=="paladin") then
            for _,member in ipairs((group.info() or {}).members or {}) do
                if not member.alive and member.in_range and (member.distance or 999)<=35 and (not res_sent[member.guid] or now()-res_sent[member.guid]>30000) then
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
        elseif support_heal then
            s.phase="support_healing";cast("Holy Light",support_heal)
        elseif class=="priest" and guardian then
            s.phase="clearing_teleport_room"
            if act.hp()<.55 then cast("Flash Heal",me.guid())
            elseif not cast("Holy Nova",me.guid()) then cast("Smite",guardian.guid) end
        elseif class=="priest" then
            local lowest,fraction=me.guid(),act.hp()
            for _,member in ipairs((group.info() or {}).members or {}) do
                if member.alive and member.in_range and (member.distance or 999)<38 and member.health.max>0 and member.health.current/member.health.max<fraction then
                    lowest,fraction=member.guid,member.health.current/member.health.max
                end
            end
            local escort=c.escort_guid and units.get(c.escort_guid)
            if escort and escort.alive and escort.max_health>0 and escort.health/escort.max_health<fraction then
                lowest,fraction=escort.guid,escort.health/escort.max_health
            end
            local injured=act.hp()<.8 and 1 or 0
            for _,member in ipairs((group.info() or {}).members or {}) do if member.alive and member.in_range and (member.distance or 999)<38 and member.health.max>0 and member.health.current/member.health.max<.8 then injured=injured+1 end end
            if fraction<.50 then
                s.phase="healing_critical"
                if fraction<.30 then cast("Guardian Spirit",lowest);cast("Power Word: Shield",lowest) end
                cast("Flash Heal",lowest)
            elseif injured>=3 and act.mana()>.25 then
                s.phase="healing_group"
                if not cast("Circle of Healing",lowest) then cast("Prayer of Healing",me.guid()) end
            elseif fraction<.84 then
                s.phase="healing"
                if fraction<.30 then cast("Guardian Spirit",lowest);cast("Power Word: Shield",lowest) end
                cast(fraction<.40 and "Flash Heal" or (spells.find("Greater Heal") and "Greater Heal" or "Heal"),lowest)
            elseif me.in_combat() then
                local lead=units.get(c.leader)
                local ranged=c.conservative_pull and c.melee_hold and c.target and units.get(c.target)
                if fraction>.90 and act.mana()>.60 and ranged and ranged.alive and ranged.in_sight and ranged.distance<30 then
                    s.phase="ranged_support";cast("Smite",ranged.guid)
                elseif lead and lead.alive and ((lead.distance or 999)>24 or lead.in_sight==false) then
                    s.phase="following_tank_in_combat"
                    record("combat_healer_follow",act.approach{unit=c.leader,range=18,timeout=4})
                else s.phase="watching_health";wait(.25) end
            elseif c.escort_travel and escort and escort.alive then
                s.phase="following_escort";record("escort_follow",act.approach{unit=escort.guid,range=5,timeout=3})
            else
                s.phase="resting"
                if act.mana()<.95 or act.hp()<.95 then s.rest_active=true; record("rest",act.rest{hp=.95,mana=.95,max_s=c.escort_guid and 5 or 25}); s.rest_active=false
                else
                    local lead=units.get(c.leader)
                    if lead and (not diremaul_cloud_safe or diremaul_cloud_safe(lead.x,lead.y,lead.z)) and (lead.distance>12 or math.abs(lead.z-me.position().z)>3) then record("follow",act.approach{unit=c.leader,range=math.abs(lead.z-me.position().z)>3 and 4 or 10,timeout=10}) end
                end
            end
        elseif target and target.alive then
            s.phase="combat"; s.target=target.guid
            if class=="warrior" and not c.finish_runner then
                for _,u in ipairs(threats) do
                    if u.alive and u.target==c.healer and u.distance<16 and u.reachable~=false and u.in_sight~=false then target=u; s.rescuing=u.guid; break end
                end
            end -- DPS keep the coordinator's live focus even when the tank taunts another attacker.
            local combat_ready=true
            if class=="warrior" or class=="rogue" or class=="paladin" then
                if not inside_pull(target) then combat_ready=false;s.phase="holding_pull_area";combat.stop()
                elseif target.distance>4 then
                    local r=act.approach{unit=target.guid,range=3,timeout=4};record("approach",r)
                    if not r.ok then
                        combat_ready=false;s.blocked_target=target.guid;s.blocked_at=now()
                        if not c.conservative_pull and r.error and (r.error.code=="unreachable" or r.error.code=="route_unreachable" or r.error.code=="stuck" or r.error.code=="timeout") then
                            s.phase="regrouping_after_blocked_approach"
                            record("regroup_after_block",act.approach{unit=class=="warrior" and c.healer or c.leader,range=5,timeout=5})
                        end
                    end
                end
                if combat_ready and (not ending or #units.threats()>0) then move.face(target.guid);combat.attack(target.guid) end
            end
            if combat_ready then
            if class=="warrior" then
                -- Pick up a hostile attacking a healer before continuing focus.
                if act.hp()<.55 and #threats>=3 then cast("Shield Wall",me.guid()) end
                if act.hp()<.40 then cast("Last Stand",me.guid()) end
                if target.casting then cast("Shield Bash",target.guid) end
                if #threats>=3 and safe_area then cast("Shockwave",target.guid) end
                if #threats>=3 and safe_area then
                    if now()-(s.demo_at or 0)>25000 and cast("Demoralizing Shout",me.guid()) then s.demo_at=now() end
                    cast("Thunder Clap",me.guid())
                end
                if not cast("Shield Slam",target.guid) and not cast("Revenge",target.guid) then
                    if not cast(spells.find("Devastate") and "Devastate" or "Sunder Armor",target.guid) then cast("Heroic Strike",target.guid) end
                end
                if safe_area then cast("Thunder Clap",me.guid()) end; cast("Shield Block",me.guid())
            elseif class=="rogue" then
                if target.max_health>9000 or #threats>=3 then cast("Adrenaline Rush",me.guid()) end
                if #threats>=3 and target.distance<5 and big_area and not c.finish_runner then cast("Killing Spree",target.guid) end
                if target.casting then cast("Kick",target.guid) end
                if #threats>=3 and big_area and not c.finish_runner then cast("Blade Flurry",me.guid()) end
                if not cast("Eviscerate",target.guid) then cast("Sinister Strike",target.guid) end
            elseif class=="mage" then
                if #threats>=3 and not pet.info() then cast("Summon Water Elemental",me.guid()) end
                local companion=pet.info()
                if companion then
                    pet.react("passive")
                    if target.in_sight and target.distance<32 then pet.attack(target.guid) end
                end
                local safe_aoe=not c.conservative_pull and not (cc_unit and cc_unit.alive and (cc_unit.x-target.x)^2+(cc_unit.y-target.y)^2<144)
                for _,u in ipairs(units.nearby(40)) do
                    if u.alive and u.attackable and u.reaction~="friendly" and u.type~="critter" and not u.in_combat and (u.x-target.x)^2+(u.y-target.y)^2+(u.z-target.z)^2<225 then safe_aoe=false;break end
                end
                if safe_aoe and #threats>=4 and target.distance<28 and not c.finish_runner and act.mana()>.4 then
                    local sp=spells.find("Blizzard")
                    if sp and spells.check(sp.id,target.guid).usable then
                        await(move.stop(),2);await(move.face(target.guid),2)
                        local started=now()
                        local r=await(spells.cast_at(sp.id,target.x,target.y,target.z),12)
                        record("Blizzard",r)
                        while r.ok and me.casting() and now()-started<11000 and diremaul_owner==c.owner do wait(.2) end
                    else cast(target.entry==10485 and "Arcane Missiles" or ((frost_immune[target.guid] or 0)>=2 and "Fireball" or "Frostbolt"),target.guid) end
                elseif (target.fleeing or c.finish_runner) and target.health<=300 then
                    if not cast("Fire Blast",target.guid) then cast("Frostbolt",target.guid) end
                else cast(target.entry==10485 and "Arcane Missiles" or ((frost_immune[target.guid] or 0)>=2 and "Fireball" or "Frostbolt"),target.guid) end
            elseif class=="paladin" then
                if #threats>=3 and act.mana()>.5 and big_area then cast("Consecration",me.guid()) end
                local hurt_tank,tank_fraction=nil,.45
                for _,guid in ipairs(c.tank_guids or {c.leader}) do
                    local u=units.get(guid)
                    if u and u.alive and (u.distance or 999)<38 and u.in_sight~=false and u.max_health>0 and u.health/u.max_health<tank_fraction then hurt_tank,tank_fraction=u,u.health/u.max_health end
                end
                if hurt_tank then cast("Holy Light",hurt_tank.guid)
                elseif act.hp()<.30 then cast("Holy Light",me.guid())
                elseif target.fleeing and cast("Hammer of Justice",target.guid) then
                elseif not cast("Crusader Strike",target.guid) and (not big_area or not cast("Divine Storm",target.guid)) and not cast("Judgement of Light",target.guid) then cast("Exorcism",target.guid) end
            end
            end -- combat_ready
        elseif c.conservative_pull and c.melee_hold and class=="paladin" and c.target then
            s.phase="holding_pull_area";if not cast("Judgement of Light",c.target) then cast("Exorcism",c.target) end
        elseif not me.in_combat() then
            s.phase="resting"
            combat.stop()
            local escort=c.escort_guid and units.get(c.escort_guid)
            if c.escort_travel and escort and escort.alive then
                s.phase="following_escort";record("escort_follow",act.approach{unit=escort.guid,range=3,timeout=3})
            elseif act.hp()<.95 or act.mana()<.95 then s.rest_active=true; record("rest",act.rest{hp=.95,mana=.95,max_s=c.escort_guid and 5 or 25}); s.rest_active=false
            elseif me.guid()~=c.leader then
                local lead=units.get(c.leader)
                if lead and (not diremaul_cloud_safe or diremaul_cloud_safe(lead.x,lead.y,lead.z)) and (lead.distance>7 or math.abs(lead.z-me.position().z)>3) then record("follow",act.approach{unit=c.leader,range=math.abs(lead.z-me.position().z)>3 and 2 or 5,timeout=10}) end
            elseif c.advance and c.point then
                s.phase="advancing"
                advance(c.point)
            end
        end
        end -- cloud avoidance
        end
        wait(.2)
    end
    combat.stop(); spells.stop_casting(); spells.stop_auto_repeat()
    s.done=true; s.ended_ms=now(); s.phase=me.alive() and "window_complete" or "dead"
end)

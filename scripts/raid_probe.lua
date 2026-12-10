-- Bounded, scripted native combat for infrastructure testing. No GM actions.
task.stop("concurrency_probe")
concurrency_probe_state = {armed=true, actions=0, failures={}, blocked={}, attempts={}, spellbook={}, done=false,
    controller={kind="sdk_lua", autonomous=false, name="bounded raid infrastructure probe"}}
task.spawn("concurrency_probe", function()
    local c, state = concurrency_probe_config, concurrency_probe_state
    local deadline
    local function record(entry)
        -- Keep enough detail to distinguish fixture, strategy and SDK failures,
        -- without allowing a repeated refusal to grow the live report forever.
        if #state.attempts<160 then state.attempts[#state.attempts+1]=entry
        else state.omitted_attempts=(state.omitted_attempts or 0)+1 end
    end
    local function observe(op,target,fn)
        local started=now()
        local outcome=fn()
        if not outcome.ok then
            local code=op..":"..((outcome.error or {}).code or "unknown")
            state.failures[code]=(state.failures[code] or 0)+1
            record({at_ms=started,elapsed_ms=now()-started,op=op,target=target,outcome=outcome})
        end
        return outcome
    end
    local function cast(name, target)
        local spell=spells.find(name)
        if not spell then
            state.spellbook[name]={known=false}
            state.blocked.not_known=(state.blocked.not_known or 0)+1
            return false
        end
        state.spellbook[name]={id=spell.id,rank=spell.rank,level=spell.level,cast_ms=spell.cast_ms,known=true}
        local check=spells.check(spell.id,target)
        local correctable=check.reason=="unit_not_infront" or check.reason=="out_of_range" or check.reason=="line_of_sight"
        if not check.usable and not correctable then
            local code=check.reason or "not_available"
            state.blocked[code]=(state.blocked[code] or 0)+1
            return false
        end
        local remaining=deadline and (deadline-now())/1000 or 8
        if remaining<=0.05 then return false end
        local started=now()
        local outcome=act.cast(spell.id,target,{approach=true,max_time_s=math.min(8,remaining)})
        record({at_ms=started,elapsed_ms=now()-started,name=name,spell=spell.id,rank=spell.rank,
            target=target,check=check,outcome=outcome})
        if outcome.ok then state.actions=state.actions+1; return true end
        local code=(outcome.error or {}).code or "unknown"
        state.failures[code]=(state.failures[code] or 0)+1
        return false
    end
    local class=me.class()
    state.initial={health=me.health(),power=me.power(),stats=me.stats(),
        talents_unspent=talents.points and talents.points() or talents.list().points}
    if c.role=="Tank" then
        if class=="warrior" then cast("Defensive Stance",me.guid())
        elseif class=="paladin" then
            cast("Righteous Fury",me.guid()); wait(1.5)
            cast("Seal of Righteousness",me.guid())
        end
    end
    while not c.go do wait(0.05) end
    state.started_ms=now()
    deadline=now()+c.seconds*1000
    if c.role=="DPS" then wait(7) elseif c.role=="Tank" and not c.main then wait(3) end
    while now()<deadline and me.alive() do
        local boss=units.get(c.boss)
        if not boss or not boss.alive then state.reason="target_missing_or_dead"; break end
        if c.role=="Healer" then
            local lowest, fraction=me.guid(),me.health().current/math.max(1,me.health().max)
            for _,member in ipairs((group.info() or {}).members or {}) do
                local hp=member.health
                if member.alive and hp and hp.max>0 and hp.current/hp.max<fraction then
                    lowest,fraction=member.guid,hp.current/hp.max
                end
            end
            -- Start the tank's next heal while the boss is swinging. Waiting for
            -- a large deficit before starting a long heal loses the first pull.
            local tank=boss.target and units.get(boss.target)
            if fraction>=0.88 and boss.in_combat and tank and tank.alive and tank.reaction=="friendly" then
                lowest=tank.guid
                fraction=tank.health/math.max(1,tank.max_health)
            end
            if fraction<0.88 or (boss.in_combat and tank and lowest==tank.guid) then
                if class=="priest" then cast(fraction<0.30 and "Flash Heal" or "Greater Heal",lowest)
                elseif class=="paladin" then cast("Holy Light",lowest)
                elseif class=="druid" then cast("Healing Touch",lowest) end
            end
        else
            local target=c.boss
            if not c.main then
                for _,u in ipairs(units.nearby(70)) do
                    if u.entry==16573 and u.alive then target=u.guid; break end
                end
            end
            local melee=c.role=="Tank" or class=="rogue"
            local u=units.get(target)
            if u and u.distance>(melee and 4 or 29) then
                observe("act.approach",target,function()
                    return act.approach{unit=target,range=melee and 3 or 26,timeout=math.max(0.1,math.min(10,(deadline-now())/1000))}
                end)
            end
            if melee then
                observe("move.face",target,function() return await(move.face(target)) end)
                observe("combat.attack",target,function() return await(combat.attack(target)) end)
            end
            if class=="warrior" then
                if boss.target~=me.guid() then cast("Taunt",c.boss) end
                if not cast("Revenge",target) then
                    if not cast("Sunder Armor",target) then cast("Heroic Strike",target) end
                end
                cast("Shield Block",me.guid())
            elseif class=="paladin" then
                if not cast("Judgement of Light",target) then cast("Exorcism",target) end
            elseif class=="rogue" then
                if not cast("Eviscerate",target) then cast("Sinister Strike",target) end
            elseif class=="mage" then cast("Frostbolt",target)
            elseif class=="warlock" then cast("Shadow Bolt",target)
            elseif class=="hunter" then
                if me.pet() then combat.pet_attack(target) end
                if not cast("Arcane Shot",target) then cast("Steady Shot",target) end
            elseif class=="shaman" then cast("Lightning Bolt",target) end
        end
        wait(0.15)
    end
    combat.stop(); spells.stop_auto_repeat()
    state.done=true
    state.ended_ms=now()
    state.reason=state.reason or (me.alive() and "bounded_window" or "died")
end)

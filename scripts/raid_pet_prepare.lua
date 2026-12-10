-- Permanent companions are observed separately from ordinary player buffs.
raid_prepare_state={done=false,actions=0,results={},phase="pets"}
local config=raid_prepare_config
task.spawn("raid_prepare",function()
    local state=raid_prepare_state
    local deadline=now()+90000
    local function fail(code)
        state.error=code; state.done=true
    end
    local function idle()
        return me.alive() and not me.in_combat()
    end
    local function living(p)
        return p and p.guid and p.health and type(p.health.current)=="number" and p.health.current>0
    end
    local function ready(p)
        return living(p) and type(p.health.max)=="number" and p.health.max>0
            and p.level==config.level and p.health.current==p.health.max
            and p.spells and #p.spells>0
    end
    local function observe(seconds,predicate)
        local until_ms=math.min(deadline,now()+seconds*1000)
        repeat
            local p=pet.info()
            if predicate(p) then return p end
            if not idle() or now()>=until_ms then return nil end
            wait(.25)
        until false
    end
    local function cast(name,target)
        local spell=spells.find(name)
        local result
        if not spell then
            result={ok=false,error={code="not_known",message="required pet spell is not known"}}
        elseif not idle() or now()>=deadline then
            result={ok=false,error={code="pet_preparation_interrupted"}}
        else
            result=act.cast(spell.id,target,{approach=false,max_time_s=math.min(15,(deadline-now())/1000)})
        end
        state.results[#state.results+1]={name=name,target=target,result=result}
        if result.ok then state.actions=state.actions+1 end
        return result
    end
    if not idle() then fail("pet_preparation_requires_idle_actor"); return end
    local p=pet.info()
    state.before=p
    if config.kind=="hunter" then
        local needs_revive=p and not living(p)
        if not p then
            local call=cast("Call Pet",me.guid())
            local code=(call.error or {}).code
            local unresolved=code=="wait_timeout" or code=="timeout" or code=="cast_timeout"
            local began=now()
            local until_ms=math.min(deadline,began+(unresolved and 15000 or 3000))
            local observation={started_ms=began,deadline_ms=until_ms,
                budget_game_seconds=unresolved and 15 or 3,samples=0,original_outcome=call}
            state.call_observation=observation
            -- Resolve only from fresh living-pet state. A late same-spell
            -- refusal lacks the request's packet-count identity in this API.
            repeat
                if not idle() or now()>until_ms then break end
                p=pet.info(); observation.samples=observation.samples+1
                observation.observed_ms=now()
                if living(p) and now()<=until_ms then observation.living_pet_observed=true; break end
                p=nil
                if now()>=until_ms then break end
                wait(math.min(.25,(until_ms-now())/1000))
            until false
            if not p then
                needs_revive=code=="dont_report" or code=="targets_dead" or code=="pet_dead"
                if not needs_revive then
                    fail(unresolved and "pet_call_unresolved" or "pet_call_not_observed"); return
                end
            end
        end
        if needs_revive then
            local revived=cast("Revive Pet",me.guid())
            p=observe(3,living)
            if not p then fail(revived.ok and "pet_revive_not_observed" or "pet_revive_refused"); return end
        end
    elseif config.kind=="warlock" then
        if not living(p) then
            local summoned=cast("Summon Felhunter",me.guid())
            p=observe(3,living)
            if not p then fail(summoned.ok and "pet_summon_not_observed" or "pet_summon_refused"); return end
        end
    else
        fail("unsupported_permanent_pet_policy"); return
    end
    if not living(p) then fail("living_permanent_pet_not_observed"); return end
    state.observed_guid=p.guid
    if config.entry then
        local unit=units.get(p.guid)
        if not unit or unit.entry~=config.entry then fail("permanent_pet_entry_mismatch"); return end
    end
    local function heal_warlock(current)
        local hp=me.health()
        if hp.current<=hp.max*.5 then fail("pet_healing_requires_healthy_owner"); return false end
        local funnel=spells.find("Health Funnel")
        cast("Health Funnel",current.guid)
        local healed=observe(12,function(current)
            local own=me.health()
            return (current and current.guid==state.observed_guid and ready(current)) or own.current<=own.max*.5
        end)
        -- A channel can keep spending the owner's health after its request is
        -- acknowledged. Stop only this phase's observed Health Funnel channel.
        local channel=me.casting()
        if funnel and channel and channel.spell==funnel.id then
            local stop_started=now()
            local stopped=await(spells.stop_casting(),3)
            state.results[#state.results+1]={name="stop Health Funnel",target=me.guid(),result=stopped}
            channel=me.casting()
            -- The stop request can time out before the later native channel
            -- update is decoded. Retain that outcome and observe the desired
            -- state briefly, without issuing another cancellation.
            local settle_until=math.min(deadline,now()+5000)
            local samples=1
            while channel and channel.spell==funnel.id and now()<settle_until do
                hp=me.health()
                if not idle() or hp.current<=hp.max*.5 then break end
                wait(.25); samples=samples+1; channel=me.casting()
            end
            state.channel_stop_observation={started_ms=stop_started,observed_ms=now(),samples=samples,
                request_outcome=stopped,channel_ended=not channel or channel.spell~=funnel.id}
            if channel and channel.spell==funnel.id then fail("pet_heal_channel_not_stopped"); return false end
        end
        hp=me.health()
        if hp.current<=hp.max*.5 and not ready(healed) then fail("pet_healing_owner_health_limit"); return false end
        return true
    end
    -- Summoning can publish a living, apparently full pet before its final
    -- stamina/max-health update. Make healing decisions from every fresh
    -- observation rather than only from that first snapshot. Requests remain
    -- bounded: at most three healing attempts, spaced beyond Mend Pet's ticks.
    local healthy_since,last_max,last_heal
    state.heal_attempts=0; state.max_health_changes={}
    while now()<deadline do
        if not idle() then fail("pet_preparation_interrupted"); return end
        p=pet.info()
        if p and p.guid~=state.observed_guid then fail("permanent_pet_identity_changed"); return end
        if p then
            local hp=p.health or {}
            state.last_observation={at_ms=now(),guid=p.guid,level=p.level,health=p.health,
                spell_count=p.spells and #p.spells or 0}
            if hp.max~=last_max then
                state.max_health_changes[#state.max_health_changes+1]={at_ms=now(),before=last_max,after=hp.max}
                last_max=hp.max; healthy_since=nil
            end
            if ready(p) then
                healthy_since=healthy_since or now()
                if now()-healthy_since>=1000 then
                    state.after=p; state.metadata_stable_ms=now()-healthy_since; state.done=true; return
                end
            else
                healthy_since=nil
                if living(p) and type(hp.max)=="number" and hp.current<hp.max
                    and state.heal_attempts<3 and (not last_heal or now()-last_heal>=12000) then
                    state.heal_attempts=state.heal_attempts+1; last_heal=now()
                    if config.kind=="hunter" then cast("Mend Pet",p.guid)
                    elseif not heal_warlock(p) then return end
                end
            end
        end
        wait(.25)
    end
    fail("permanent_pet_not_ready")
end)

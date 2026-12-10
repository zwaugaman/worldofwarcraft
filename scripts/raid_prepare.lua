-- Ordinary character actions only. The Python supervisor owns the exact task ID.
raid_prepare_state={done=false,actions=0,results={},phase=raid_prepare_config.phase}
local prep=raid_prepare_config
task.spawn("raid_prepare",function()
    local state=raid_prepare_state
    local function require_idle()
        local alive,combat=me.alive(),me.in_combat()
        state.safety={alive=alive,combat=combat,observed_game_ms=now(),source="typed_self"}
        if alive~=true or combat~=false then
            state.error=alive==false and "preparation_not_alive" or "preparation_not_quiet_or_unknown"
            state.done=true
            return false
        end
        return true
    end
    if not require_idle() then return end
    local function save(name,target,result)
        state.results[#state.results+1]={name=name,target=target,result=result}
        if result.ok then state.actions=state.actions+1 end
        return result.ok
    end
    local function stand()
        -- AzerothCore CMSG_STANDSTATECHANGE takes a uint32 stand state (0).
        -- The SDK currently exposes this ordinary client action via client.send.
        client.send(0x101,"00000000"); wait(.2)
    end
    if prep.phase=="talents" then
        for _,id in ipairs(prep.talents) do
            if not require_idle() then return end
            if not save("talent",id,await(talents.learn(id),4)) then state.error="talent_refused"; break end
            wait(0.02)
        end
        state.points=talents.points()
    elseif prep.phase=="buffs" then
        local refreshed_group={}
        local group_buff={['Prayer of Fortitude']=true,['Prayer of Spirit']=true,['Prayer of Shadow Protection']=true,
            ['Gift of the Wild']=true,['Arcane Brilliance']=true}
        local function present(buff)
            local auras
            if buff.target==me.guid() then auras=me.auras()
            else auras=units.auras(buff.target) end
            for _,aura in ipairs(auras or {}) do
                local left=aura.seconds_left
                local minimum=buff.minimum_remaining_seconds or 0
                if aura.spell==buff.spell and aura.harmful==false and
                    (aura.caster or {}).guid==buff.caster and
                    ((minimum==0 and left==nil and aura.duration==nil) or
                     (type(left)=="number" and left>0 and left<math.huge and left>=minimum)) then return true end
            end
            return false
        end
        local function settle(buff,row)
            local started=now()
            local deadline=started+15000
            local evidence={advisory=true,spell=buff.spell,caster=buff.caster,target=buff.target,
                started_game_ms=started,budget_game_seconds=15}
            row.timeout_postcondition=evidence
            while true do
                evidence.observed=present(buff)
                evidence.last_game_ms=now()
                if evidence.observed then return true end
                if not me.alive() or me.in_combat() then
                    state.error="buff_settle_not_living_idle"; return false
                end
                if now()>=deadline then return false end
                wait(math.min(.25,(deadline-now())/1000))
            end
        end
        for _,buff in ipairs(prep.buffs) do
            if not require_idle() then return end
            local spell=spells.find(buff.name)
            if not spell then
                save(buff.name,buff.target,{ok=false,error={code="not_known",message="required preparation spell missing"}})
                state.error="required_buff_not_known"; break
            end
            local desired={spell=buff.spell or spell.id,caster=buff.caster or me.guid(),target=buff.target,
                minimum_remaining_seconds=buff.minimum_remaining_seconds}
            if desired.spell~=spell.id or desired.caster~=me.guid() then
                save(buff.name,buff.target,{ok=false,error={code="buff_identity_changed"}})
                state.error="required_buff_identity_changed"; break
            end
            local force=buff.force_refresh and not (group_buff[buff.name] and refreshed_group[spell.id])
            if force or not present(desired) then
                local result
                for attempt=1,3 do
                    if not require_idle() then return end
                    result=act.cast(spell.id,buff.target,{approach=false,max_time_s=12})
                    if not require_idle() then save(buff.name,buff.target,result);return end
                    if result.ok then break end
                    local code=(result.error or {}).code
                    if code=="no_power" and me.power().type=="mana" then
                        local drink=await(items.use(33445),5)
                        if not save("mid_buff_drink",me.guid(),drink) then break end
                        local limit=now()+45000
                        while now()<limit and me.power().current<me.power().max*.7 do
                            if not require_idle() then return end
                            wait(.5)
                        end
                        if not require_idle() then return end
                        stand()
                    elseif code=="not_standing" then stand()
                    elseif code~="not_ready" and code~="cooldown" and code~="global_cooldown" then break end
                    wait(1.6)
                end
                local accepted=save(buff.name,buff.target,result)
                if not accepted and (result.error or {}).code=="timeout" then
                    -- Retain the terminal false request. A precisely observed
                    -- late effect only permits the remaining buffs to proceed;
                    -- Python still requires fresh target-self postconditions.
                    accepted=settle(desired,state.results[#state.results])
                end
                if not accepted then state.error=state.error or "required_buff_refused"; break end
                if group_buff[buff.name] then refreshed_group[spell.id]=true end
                wait(1.6)
            end
        end
    elseif prep.phase=="rest" then
        local rest_owner=(raid_prepare_claim or {}).owner
        local rest_deadline=now()+45000
        -- BEGIN independent rest postcondition settling
        local function settle_rest(kind,row)
            local result=row.result or {}
            local code=(result.error or {}).code
            if result.ok~=false or (code~="timeout" and code~="wait_timeout" and code~="cast_timeout") then return false end
            local evidence={owner=rest_owner,target=me.guid(),started_game_ms=now(),budget_game_seconds=15,
                source="fresh typed self rest readiness; does not acknowledge the failed item request"}
            row.independent_readiness=evidence
            local deadline=math.min(now()+15000,rest_deadline)
            while true do
                if not rest_owner or (raid_prepare_claim or {}).owner~=rest_owner then
                    state.error="rest_settle_owner_changed";return false
                end
                if not require_idle() then return false end
                local hp,power=me.health(),me.power()
                local function known(v)return type(v)=="number" and v==v and v>=0 and v<math.huge end
                local hp_known=type(hp)=="table" and known(hp.current) and known(hp.max) and hp.max>0 and hp.current<=hp.max
                local power_known=type(power)=="table" and type(power.type)=="string"
                if power_known and power.type=="mana" then power_known=known(power.current) and known(power.max) and power.max>0 and power.current<=power.max end
                evidence.health=hp;evidence.power=power;evidence.observed_game_ms=now()
                evidence.ready=kind=="food" and hp_known and hp.current==hp.max
                    or kind=="drink" and power_known and power.type=="mana" and power.current>=power.max*.98
                if evidence.ready then return true end
                if now()>=deadline then return false end
                wait(math.min(.5,(deadline-now())/1000))
            end
        end
        -- END independent rest postcondition settling
        -- Recheck resource metadata before finishing: stamina/aura updates can
        -- arrive after the first full-health observation. Each ordinary item
        -- is submitted at most once; readiness never acknowledges a timeout.
        local used_food,used_drink=false,false
        local stable_since,stable_hp_max,stable_power_max,stable_power_type
        state.rest_readiness={started_game_ms=now(),budget_game_seconds=45,stable_game_ms=1000,
            source="fresh typed self resources; item results retained separately"}
        while true do
            if not require_idle() then return end
            if rest_owner and (raid_prepare_claim or {}).owner~=rest_owner then
                state.error="rest_settle_owner_changed";state.done=true;return
            end
            local hp,p=me.health(),me.power()
            local function known(v)return type(v)=="number" and v==v and v>=0 and v<math.huge end
            local hp_known=type(hp)=="table" and known(hp.current) and known(hp.max) and hp.max>0 and hp.current<=hp.max
            local power_known=type(p)=="table" and type(p.type)=="string" and p.type~="unknown"
            if power_known and p.type=="mana" then power_known=known(p.current) and known(p.max) and p.max>0 and p.current<=p.max end
            local evidence=state.rest_readiness
            evidence.health=hp;evidence.power=p;evidence.observed_game_ms=now()
            local ready=hp_known and power_known and hp.current==hp.max and (p.type~="mana" or p.current>=p.max*.98)
            if ready then
                if not stable_since or stable_hp_max~=hp.max or stable_power_max~=p.max or stable_power_type~=p.type then
                    stable_since=now();stable_hp_max=hp.max;stable_power_max=p.max;stable_power_type=p.type
                end
                evidence.full_since_game_ms=stable_since
                if now()-stable_since>=1000 then evidence.ready=true;break end
            else
                stable_since=nil;evidence.full_since_game_ms=nil;evidence.ready=false
            end
            if now()>=rest_deadline then state.error="rest_readiness_not_observed";state.done=true;return end
            if hp_known and hp.current<hp.max and not used_food then
                used_food=true
                if not save("food",me.guid(),await(items.use(33454),5)) and not settle_rest("food",state.results[#state.results]) then
                    state.error=state.error or "required_food_refused";state.done=true;return
                end
                wait(1.6)
            elseif power_known and p.type=="mana" and p.current<p.max*.98 and not used_drink then
                used_drink=true
                if not save("drink",me.guid(),await(items.use(33445),5)) and not settle_rest("drink",state.results[#state.results]) then
                    state.error=state.error or "required_drink_refused";state.done=true;return
                end
            else
                wait(math.min(.25,(rest_deadline-now())/1000))
            end
        end
        stand()
    end
    state.done=true
end)

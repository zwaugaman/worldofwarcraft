-- A solo, nonlethal class challenge. Quest credit, never NPC death, is success.
local target, quest_id = duo_challenge_target, duo_challenge_quest
local finish, settling = now()+90000, nil
local attacks, abilities, failures = 0, {}, {}
local function quest()
    for _,q in ipairs(quests.log()) do if q.id==quest_id then return q end end
end
local function done(ok,code)
    local stopped=await(combat.stop(),3)
    local enemy=units.get(target)
    return {ok=ok and stopped.ok,quest_complete=ok,code=code,stop=stopped,
            target_alive=enemy and enemy.alive,alive=me.alive(),attacks=attacks,
            abilities=abilities,failures=failures}
end
while now()<finish do
    local q=quest()
    if not q or q.failed then return done(false,'quest_missing_or_failed') end
    if not me.alive() then return done(false,'player_dead') end
    if q.complete then return done(true,'quest_complete') end
    local enemy=units.get(target)
    if not enemy or not enemy.alive or not enemy.attackable or enemy.reaction=='friendly' then
        -- Surrender can reach the observer before quest credit. Stop immediately
        -- and allow only a bounded credit wait, without further attacks.
        if not settling then
            settling=now()+2000
            local r=await(combat.stop(),3)
            if not r.ok then return done(false,'stop_failed') end
        end
        if now()>=settling then return done(false,'challenge_ended_without_credit') end
        wait(.1)
    else
        if settling then return done(false,'challenge_reactivated_without_credit') end
        if enemy.distance>5 then return done(false,'challenge_out_of_range') end
        local p=me.position()
        local turn=await(move.turn(math.atan2(enemy.y-p.y,enemy.x-p.x)),2)
        if not turn.ok then return done(false,'turn_failed') end
        -- Re-observe both surrender and quest state after yielding to the turn.
        q=quest();enemy=units.get(target)
        if not q or q.failed then return done(false,'quest_missing_or_failed') end
        if not me.alive() then return done(false,'player_dead') end
        if q.complete then return done(true,'quest_complete') end
        if enemy and enemy.alive and enemy.attackable and enemy.reaction~='friendly' then
            local r=await(combat.attack(target),3)
            if not r.ok then return done(false,'attack_failed') end
            attacks=attacks+1
            q=quest();enemy=units.get(target)
            if not q or q.failed then return done(false,'quest_missing_or_failed') end
            if not me.alive() then return done(false,'player_dead') end
            if q.complete then return done(true,'quest_complete') end
            local strike=spells.find('Heroic Strike')
            if enemy and enemy.alive and enemy.attackable and enemy.reaction~='friendly'
                and strike and spells.known(strike.id) and spells.check(strike.id,target).usable then
                local result=await(spells.cast(strike.id,target),5)
                abilities[#abilities+1]=result
                if not result.ok then failures[#failures+1]=result end
            end
        end
        wait(.3)
    end
end
return done(false,'challenge_timeout')

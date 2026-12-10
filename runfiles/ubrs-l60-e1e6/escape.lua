chat_escape_state={attempts=0}
task.spawn("chat_escape",function()
    local owner=upperblackrock_owner
    while upperblackrock_owner==owner and now()<upperblackrock_config.end_at_ms do
        if me.alive() then
            local me_unit=units.get(me.guid())
            local controlled=false
            local fear=false
            for _,a in ipairs((me_unit or {}).control or {}) do if a.mechanic=="fear" then fear=true end
                if a.mechanic=="fear" or a.mechanic=="stun" or a.mechanic=="charm" or a.mechanic=="root" or a.mechanic=="freeze" or a.mechanic=="horror" then controlled=true end end
            if controlled then
                local sp=fear and me.class()=="warrior" and spells.find("Berserker Rage")
                if not sp or spells.cooldown(sp.id)>0 then sp=spells.find("Every Man for Himself") end
                if sp and spells.cooldown(sp.id)==0 then
                    chat_escape_state.attempts=chat_escape_state.attempts+1
                    chat_escape_state.last=await(spells.cast(sp.id,me.guid()),4)
                end
            end
        end
        wait(.4)
    end
end)

chat_cc_state={casts=0}
task.spawn("chat_crowd_control",function()
    local owner=upperblackrock_owner
    while upperblackrock_owner==owner and now()<upperblackrock_config.end_at_ms do
        local guid=upperblackrock_config.cc_guid
        local u=guid and units.get(guid)
        if me.alive() and u and u.alive and not me.moving() and not me.casting() then
            local controlled=false
            for _,a in ipairs(u.control or {}) do if a.mechanic=="shackle" then controlled=true end end
            local sp=spells.find("Shackle Undead")
            if not controlled and sp and spells.check(sp.id,guid).usable then
                local r=await(spells.cast(sp.id,guid),5)
                chat_cc_state.last={target=guid,result=r,at_ms=now()}
                if r.ok then chat_cc_state.casts=chat_cc_state.casts+1 end
            end
        end
        wait(.4)
    end
end)

-- React only to the coordinator's current target. This task never moves or retargets.
chat_interrupt_state={requests=0,accepted=0,started_ms=now()}
task.spawn("chat_interrupts",function()
    local owner=upperblackrock_owner
    local class=me.class()
    local spell=spells.find(class=="mage" and "Counterspell" or class=="rogue" and "Kick" or "Shield Bash")
    if not spell then return end
    local deadline=now()+14400000
    while upperblackrock_owner==owner and now()<deadline do
        local target=upperblackrock_config and upperblackrock_config.target and units.get(upperblackrock_config.target)
        if me.alive() and target and target.alive and target.casting and target.distance<=(class=="mage" and 30 or 5) and not me.moving() and not me.casting() then
            local check=spells.check(spell.id,target.guid)
            if check.usable then
                local s=chat_interrupt_state
                s.requests=s.requests+1
                local r=await(spells.cast(spell.id,target.guid),4)
                s.last={at_ms=now(),target=target.guid,casting=target.casting,result=r}
                if r.ok then s.accepted=s.accepted+1 end
            end
        end
        wait(.35)
    end
end)

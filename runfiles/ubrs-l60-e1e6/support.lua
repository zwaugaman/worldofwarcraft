-- Bounded support: dispel only observed harmful auras; this task never moves or pulls.
chat_dispel_state={casts=0,failures=0}
task.spawn("chat_dispels",function()
    local owner=upperblackrock_owner
    local class=me.class()
    local policy=class=="mage" and {curse="Remove Curse"} or class=="paladin" and {magic="Cleanse",disease="Cleanse",poison="Cleanse"} or class=="priest" and {magic="Dispel Magic",disease="Cure Disease"} or {}
    while upperblackrock_owner==owner and now()<upperblackrock_config.end_at_ms do
        if me.alive() and not me.moving() and not me.casting() then
            local targets={{guid=me.guid(),alive=true,health=me.health()}}
            for _,u in ipairs((group.info() or {}).members or {}) do targets[#targets+1]=u end
            local safe=true
            if class=="priest" then
                for _,u in ipairs(targets) do if u.alive and u.health and u.health.max>0 and u.health.current/u.health.max<.70 then safe=false;break end end
            end
            if safe then
                local done=false
                for _,u in ipairs(targets) do
                    if u.alive then
                        for _,a in ipairs(units.auras(u.guid)) do
                            local name=a.harmful and policy[a.dispel]
                            local sp=name and spells.find(name)
                            if sp and spells.check(sp.id,u.guid).usable then
                                local r=await(spells.cast(sp.id,u.guid),5)
                                local s=chat_dispel_state
                                s.last={spell=name,aura=a.name,target=u.guid,result=r,at_ms=now()}
                                if r.ok then s.casts=s.casts+1 else s.failures=s.failures+1 end
                                done=true;break
                            end
                        end
                    end
                    if done then break end
                end
            end
        end
        wait(1)
    end
end)

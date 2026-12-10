-- Stay at the recovery point until observed resurrection sickness expires.
local finish=now()+(duo_recovery_budget_s or 605)*1000
local function sickness()
    for _,aura in ipairs(me.auras()) do
        if aura.spell==15007 then return aura end
    end
end
while sickness() do
    if not me.alive() then return {ok=false,error={code="dead_during_recovery_wait"}} end
    if me.in_combat() or #units.engaged()>0 then return {ok=false,error={code="attacked"}} end
    if now()>=finish then return {ok=false,error={code="recovery_wait_timeout"},observed=sickness()} end
    wait(1)
end
return {ok=true,observed_sickness=false}

clock=10000;class="priest";me_guid="caster";own_hp=.9;swarm=false
concurrency_probe_owner="owner";c={owner="owner",main_guid="7",role="Healer"};s={owner="owner",started_ms=1000,actions=0}
calls={};records={};healing_ticks=0;busy_ticks=0;health={current=90,max=100};power={type="mana",current=80,max=100}
position={x=0,y=0,z=0};responses={};request_number=0
function new_fact(recovery)
    return {schema=1,owner="owner",realm="isolated",main_guid="7",started_ms=1000,recovery=recovery,
        recovery_id="owner:7:"..recovery,source="owned_mt_self_auras",clock="game_ms",alive=true,
        health={current=90,max=100},position={x=10,y=0,z=0},first_observed_ms=clock-1000,observed_ms=clock,
        request_until_ms=clock+19000,window_until_ms=clock+34000,expires_ms=clock+2500,
        auras={{spell=71,harmful=false,caster={guid="7"}}},
        missing={fortitude=true,mark=true,kings=true,sanctuary=true},
        equivalents={fortitude={1243,48161,48162},mark={1126,48469,48470},kings={20217,25898},sanctuary={20911,25899}}}
end
c.mt_recovery=new_fact(1)
function now() return clock end
function wait() end
function record(row) records[#records+1]=row end
me={health=function() return health end,power=function() return power end,position=function() return position end,
    casting=function() return channel end}
spell_ids={["Power Word: Fortitude"]=48161,["Mark of the Wild"]=48469,
    ["Blessing of Kings"]=20217,["Blessing of Sanctuary"]=20911}
spells={find=function(name) if not unknown_spell then return {id=spell_ids[name]} end end,
    check=function(id,target)
        local value={usable=not unusable,target_valid=not bad_target,in_sight=not bad_sight,
            range_yards=30,cooldown_ms=gcd and 1000 or 0,power_needed=10}
        if unknown_range then value.range_yards=nil end
        return value
    end,
    cast=function(id,target)
        request_number=request_number+1
        calls[#calls+1]={id=request_number,spell=id,target=target,at_ms=clock}
        if throw_request then error("submission observation lost") end
        if bad_handle then return {pending=true} end
        return {id=request_number,op="spells.cast",pending=true}
    end}
function result(id)
    if responses[id] then return responses[id] end
    if hold_result then return {id=id,pending=true} end
    if foreign_result then return {id=id+999,ok=true} end
    if timeout then return {id=id,ok=false,error={code="timeout"}} end
    return {id=id,ok=true}
end
move={to=function() error("rebuff must not move") end,face=function() error("rebuff must not turn") end}
act={cast=function() error("rebuff must use one retained raw request") end}
function run(n,step)
    for _=1,n do
        if hook then hook(clock) end
        if not freeze_fact and c.mt_recovery then
            c.mt_recovery.observed_ms=clock
            c.mt_recovery.expires_ms=math.min(clock+2500,c.mt_recovery.window_until_ms)
        end
        if recovery_tick() then busy_ticks=busy_ticks+1 else healing_ticks=healing_ticks+1 end
        clock=clock+(step or 250)
    end
end

local c={role="DPS",boss="boss"}
local s={spellbook={},actions=0,blocked={},failures={},suppressed={}}
local class,me_guid="hunter","self"
local ranged_clearance=9
local deadline=100000
local cast_metadata,cast_cooldowns,successful,refused,server_range={},{},{},{},{}
local clock,boundaries=1000,0
local submissions,records,pet_calls,area_calls={},{},{},{}
local stops=0
local warning=false
local last_auto,auto_requested,auto_requested_ms
local power={current=100,max=100}
local cluster=0
local units_by_guid={
    close={guid="close",entry=16698,alive=true,in_combat=true,distance=3.4435079610684647,health=100,max_health=100},
    peer={guid="peer",entry=16698,alive=true,in_combat=true,distance=20,health=100,max_health=100},
    guard={guid="guard",entry=16573,alive=true,in_combat=true,distance=20,health=100,max_health=100},
    boss={guid="boss",entry=15956,alive=true,in_combat=true,distance=30,health=100,max_health=100}}
local check_overrides={}
local guards,scarabs={},{units_by_guid.close,units_by_guid.peer}
function now() return clock end
function wait(seconds)
    clock=clock+seconds*1000
    boundaries=boundaries+1
    if on_wait then on_wait(boundaries) end
end
function await(value) return value end
function unit(guid) return units_by_guid[guid] end
function fraction(u) return u.health/u.max_health end
function pack_warning() return warning end
function record(row) records[#records+1]=row end
function maintain_pet(target) pet_calls[#pet_calls+1]=target end
function aura() return nil end
function cast_area(name,point) area_calls[#area_calls+1]={name=name,guid=point.guid};return true end
me={position=function() return {map=533,x=3253.4,y=-3451.9,z=287.3} end,
    health=function() return {current=100,max=100} end,power=function() return power end}
spells={
    find=function(name) if name=="Rapid Fire" then return nil end;return {id=1,rank=1,cast_ms=0} end,
    check=function(_,target)
        if check_overrides[target] then return check_overrides[target] end
        local u=unit(target)
        return {usable=true,target_valid=true,in_sight=true,cooldown_ms=0,
            distance_yards=u and u.distance or 0,range_yards=35,nominal_range_exceeded=false}
    end,
    cast=function(_,target)
        submissions[#submissions+1]={target=target,op="spells.cast"}
        if target=="close" then return {ok=false,error={code="too_close"}} end
        return {ok=true}
    end,
    stop_auto_repeat=function() stops=stops+1 end}
act={cast=function(_,target,options)
    submissions[#submissions+1]={target=target,op="act.cast",options=options}
    if target=="close" or native_refusal then return {ok=false,error={code="too_close"}} end
    return {ok=true}
end}
combat={log=function() return {} end}

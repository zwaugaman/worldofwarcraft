-- Run the actual party controller against a scattered raid and a dead main tank.
for _,class in ipairs({"priest","paladin"}) do
    local clock,casts=0,{}
    function now() return clock end
    function wait(s) clock=clock+s*1000;assert(clock<2000,"unbounded healing fixture") end
    function await(r) return r end
    local function ok() return {ok=true} end
    upperblackrock_config={owner="healing-test",leader="main",healer="self",tank_guids={"main","off"},target="enemy",resume=true,end_at_ms=1000,closing_seconds=0}
    task={spawn=function(_,fn) fn() end}
    me={class=function() return class end,guid=function() return "self" end,alive=function() return true end,
        in_combat=function() return true end,position=function() return {x=0,y=0,z=0} end,power=function() return {type="mana"} end}
    talents={points=function() return 0 end}
    local enemy={guid="enemy",alive=true,health=1000,max_health=1000,distance=2,reachable=true,in_sight=true,z=0}
    local main={guid="main",alive=false,health=1,max_health=1000,distance=2,in_sight=true}
    local off={guid="off",alive=true,health=200,max_health=1000,distance=10,in_sight=true}
    units={nearby=function() return {} end,threats=function() return {} end,
        get=function(g) return ({enemy=enemy,main=main,off=off})[g] end}
    group={info=function() return {members={
        {guid="far",alive=true,in_range=false,distance=100,health={current=1,max=100}},
        {guid="near",alive=true,in_range=true,distance=10,health={current=40,max=100}},
        {guid="dead",alive=false,in_range=true,distance=5,health={current=1,max=100}}
    }} end}
    items={count=function() return 0 end,cooldown=function() return 0 end}
    spells={find=function(n) return {id=n} end,check=function() return {usable=true} end,
        stop_casting=function() end,stop_auto_repeat=function() end}
    combat={stop=function() end,attack=function() end}
    move={face=function() end}
    act={hp=function() return .6 end,mana=function() return 1 end,approach=ok,
        cast=function(id,g) casts[#casts+1]={id=id,target=g};return ok() end}
    assert(loadfile("runfiles/ubrs-l60-e1e6/party.lua"))()
    assert(#casts>0,"healer never cast")
    for _,c in ipairs(casts) do
        assert(c.target==(class=="priest" and "near" or "off"),class.." selected an unreachable or dead patient: "..tostring(c.target))
    end
end
print("Healing checks passed: priest chose the reachable patient; paladin healed the living off-tank")

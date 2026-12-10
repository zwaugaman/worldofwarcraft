package main

import (
    "fmt"
    "os"
    lua "github.com/yuin/gopher-lua"
)

func main() {
    state := lua.NewState()
    defer state.Close()
    if _, err := state.LoadFile("runfiles/razorfen-l35-2361-speed10/party.lua"); err != nil {
        fmt.Fprintln(os.Stderr, err)
        os.Exit(1)
    }
    source, err := os.ReadFile("runfiles/razorfen-l35-2361-speed10/party.lua")
    if err != nil { panic(err) }
    for _, class := range []string{"mage", "rogue", "paladin", "warrior"} {
        check := lua.NewState()
        prelude := `
clock=0; casts={}; attacks={}
function now() return clock end
function wait(s) clock=clock+s*1000;assert(clock<2000,"unbounded test") end
function await(r) return r end
function ok() return {ok=true} end
razorfen_config={owner="test",leader="tank",healer="healer",target="runner",finish_runner=true,end_at_ms=1000,closing_seconds=0}
task={spawn=function(_,fn) fn() end}
me={class=function() return CLASS end,guid=function() return CLASS=="warrior" and "tank" or CLASS end,
    alive=function() return true end,level=function() return 35 end,in_combat=function() return true end,
    position=function() return {x=0,y=0,z=0} end,power=function() return {type="mana"} end}
talents={points=function() return 0 end}
runner={guid="runner",alive=true,fleeing=true,health=100,max_health=1000,distance=2,reaction="hostile"}
add={guid="add",alive=true,health=1000,max_health=1000,distance=2,target="healer",reaction="hostile"}
tank={guid="tank",alive=true,health=100,max_health=100,target="add",distance=2,z=0}
units={get=function(id) return ({runner=runner,add=add,tank=tank})[id] end,threats=function() return {add} end}
group={info=function() return {members={}} end}
items={count=function() return 0 end,cooldown=function() return 0 end}
spells={find=function(name) if name=="Frost Armor" or name=="Seal of Righteousness" or name=="Defensive Stance" then return nil end;return {id=name} end,
    check=function() return {usable=true} end,stop_casting=function() end,stop_auto_repeat=function() end}
act={hp=function() return 1 end,mana=function() return 1 end,buff=ok,approach=ok,
    cast=function(id,target) casts[#casts+1]={id=id,target=target};return {ok=true} end}
combat={stop=function() end,attack=function(id) attacks[#attacks+1]=id end}
move={face=function() end}
`
        check.SetGlobal("CLASS", lua.LString(class))
        for _, script := range []string{prelude, string(source)} {
            if err := check.DoString(script); err != nil { panic(err) }
        }
        assertion := `assert(#casts>0,"no damage cast");for _,c in ipairs(casts) do if c.id~="Taunt" and c.target~="tank" then assert(c.target=="runner","DPS abandoned fleeing focus for tank assist") end end;for _,id in ipairs(attacks) do assert(id=="runner","melee abandoned runner") end`
        if err := check.DoString(assertion); err != nil { panic(class+": "+err.Error()) }
        check.Close()
    }
    for _, class := range []string{"warrior", "priest", "rogue", "mage", "paladin"} {
        check := lua.NewState()
        check.SetGlobal("CLASS", lua.LString(class))
        prelude := `
clock=0; follows=0
function now() return clock end
function wait(s) clock=clock+s*1000;assert(clock<2000,"unbounded test") end
function await(r) return r end
razorfen_config={owner="test",leader="tank",healer="healer",escort_guid="escort",escort_travel=true,resume=true,end_at_ms=1000,closing_seconds=0}
task={spawn=function(_,fn) fn() end}
me={class=function() return CLASS end,guid=function() return CLASS=="warrior" and "tank" or CLASS end,
 alive=function() return true end,in_combat=function() return false end,power=function() return {type="mana"} end}
talents={points=function() return 0 end}
units={get=function(id) if id=="escort" then return {guid=id,alive=true,health=100,max_health=100} end end,threats=function() return {} end}
group={info=function() return {members={}} end}
items={count=function() return 0 end,cooldown=function() return 0 end}
spells={find=function() return nil end,stop_casting=function() end,stop_auto_repeat=function() end}
combat={stop=function() end}
act={hp=function() return 1 end,mana=function() return .9 end,
 approach=function(v) assert(v.unit=="escort","followed tank instead of escort");follows=follows+1;return {ok=true} end,
 rest=function() error("mana readiness delayed moving escort") end}
`
        for _, script := range []string{prelude, string(source), `assert(follows>0,"did not follow moving escort")`} {
            if err := check.DoString(script); err != nil { panic(class+": "+err.Error()) }
        }
        check.Close()
    }
    fmt.Println("Party Lua parsed; four combat roles retained fleeing focus; all five roles followed the moving escort without stopping to drink")
}

package main

import (
    "encoding/json"
    "fmt"
    "os"
    "path/filepath"
    "strings"
    "github.com/pthm/leeroy/internal/bench/config"
    "github.com/pthm/leeroy/internal/bench/loadout"
)

func main() {
    if err:=prepare(); err!=nil { panic(err) }
}

func prepare() error {
    root:="runfiles/razorfen-l35-2361"
    b,err:=config.LoadBench("suite");if err!=nil{return err}
    scenarios,err:=b.LoadTask("suite/tasks/deadmines-local.yaml",[]string{"none"});if err!=nil{return err}
    s:=scenarios[0]
    s.Name="razorfen-level35-chat";s.Description="Five fresh level-35 Humans in ordinary green gear, trained spells and class talents. Native Razorfen Downs at speed 1."
    s.Goal="achievement:636";s.Minutes=240;s.Level=0
    s.Start=&config.Place{X:-8949.95,Y:-132.49,Z:83.53,Map:0,Zone:12}
    s.Checkpoints=[]config.Checkpoint{{Name:"Tuten'kash",Kill:7355},{Name:"Mordresh Fire Eye",Kill:7357},{Name:"Plaguemaw the Rotting",Kill:7356},{Name:"Glutton",Kill:8567},{Name:"Ragglesnout",Kill:7354},{Name:"Amnennar the Coldbringer",Kill:7358}}
    names:=[]string{"Aldren","Brielle","Caldric","Delyra","Edrin"}
    roles:=map[string]string{}
    for i:=range s.Agents {
        a:=&s.Agents[i]
        a.Char=names[i];a.Name=strings.ToLower(names[i]);a.Runtime="none";a.Effort="";a.Provider=""
        kit,notes,err:=loadout.GenKit(config.Classes[a.Class],1,a.Spec,35,2,45,129);if err!=nil{return err}
        kit.Items=append(kit.Items,config.Stack{Entry:4599,Count:60},config.Stack{Entry:1645,Count:100},config.Stack{Entry:3928,Count:10},config.Stack{Entry:6149,Count:10})
        a.Kit=kit;roles[a.Char]=b.Specs[a.Spec].Role
        content:=loadout.KitYAML(kit,notes,"Fresh level-35 Razorfen Downs party; green gear, item level <=45; dungeon loot excluded. Talents spent through native gameplay.")
        if err:=os.WriteFile(filepath.Join(root,a.Class+"-35.yaml"),[]byte(content),0644);err!=nil{return err}
        fmt.Fprintf(os.Stderr,"%s: %s level %d; %d gear slots\n",a.Char,a.Class,kit.Level,len(kit.Gear))
    }
    if err:=b.Check(s);err!=nil{return err}
    p:=map[string]any{"task":"chat-owned-razorfen-level35","scenario":s,"roles":roles}
    encoded,err:=json.MarshalIndent(p,"","  ");if err!=nil{return err}
    return os.WriteFile(filepath.Join(root,"plan-template.json"),encoded,0644)
}

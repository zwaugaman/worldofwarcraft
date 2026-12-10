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
    root:="runfiles/scholomance-l60-e1e6"
    b,err:=config.LoadBench("suite");if err!=nil{return err}
    scenarios,err:=b.LoadTask("suite/tasks/deadmines-local.yaml",[]string{"none"});if err!=nil{return err}
    s:=scenarios[0]
    s.Name="scholomance-level60-chat";s.Description="Five fresh level-60 Humans in ordinary rare gear, trained spells and class talents. Native Scholomance at speed 2."
    s.Goal="achievement:645";s.Minutes=240;s.Level=0
    s.Start=&config.Place{X:-8949.95,Y:-132.49,Z:83.53,Map:0,Zone:12}
    s.Checkpoints=[]config.Checkpoint{{Name:"Kirtonos the Herald",Kill:10506},{Name:"Jandice Barov",Kill:10503},{Name:"Rattlegore",Kill:11622},{Name:"Ras Frostwhisper",Kill:10508},{Name:"Instructor Malicia",Kill:10505},{Name:"Doctor Theolen Krastinov",Kill:11261},{Name:"Lorekeeper Polkelt",Kill:10901},{Name:"The Ravenian",Kill:10507},{Name:"Lord Alexei Barov",Kill:10504},{Name:"Lady Illucia Barov",Kill:10502},{Name:"Darkmaster Gandling",Kill:1853},{Name:"Vectus",Kill:10432},{Name:"Marduk Blackpool",Kill:10433}}
    names:=[]string{"Varron","Liora","Kestrel","Maelis","Torvald"}
    roles:=map[string]string{}
    for i:=range s.Agents {
        a:=&s.Agents[i]
        a.Char=names[i];a.Name=strings.ToLower(names[i]);a.Runtime="none";a.Effort="";a.Provider=""
        kit,notes,err:=loadout.GenKit(config.Classes[a.Class],1,a.Spec,60,3,63,289);if err!=nil{return err}
        switch a.Class {
        case "warrior": kit.Gear["trinket1"]=18466;kit.Gear["trinket2"]=13966
        case "priest": kit.Gear["trinket1"]=18371;kit.Gear["trinket2"]=18469
        case "mage": kit.Gear["trinket1"]=18468;kit.Gear["trinket2"]=13968
        case "rogue","paladin": kit.Gear["trinket1"]=11815;kit.Gear["trinket2"]=13965
        }
        for id,name:=range map[int]string{18466:"Royal Seal of Eldre'Thalas (ilvl 62, warrior Dire Maul quest)",13966:"Mark of Tyranny (ilvl 63, Blackrock quest)",18371:"Mindtap Talisman (ilvl 61, Dire Maul West)",18469:"Royal Seal of Eldre'Thalas (ilvl 62, priest Dire Maul quest)",18468:"Royal Seal of Eldre'Thalas (ilvl 62, mage Dire Maul quest)",13968:"Eye of the Beast (ilvl 63, Blackrock quest)",11815:"Hand of Justice (ilvl 58, Blackrock Depths)",13965:"Blackhand's Breadth (ilvl 63, Blackrock quest)"} {notes[id]=name}
        kit.Items=append(kit.Items,config.Stack{Entry:8932,Count:80},config.Stack{Entry:18300,Count:120},config.Stack{Entry:13446,Count:20},config.Stack{Entry:13444,Count:20})
        a.Kit=kit;roles[a.Char]=b.Specs[a.Spec].Role
        content:=loadout.KitYAML(kit,notes,"Fresh level-60 Scholomance party; rare gear, item level <=63; Scholomance loot excluded. Talents spent through native gameplay.")
        if err:=os.WriteFile(filepath.Join(root,a.Class+"-60.yaml"),[]byte(content),0644);err!=nil{return err}
        fmt.Fprintf(os.Stderr,"%s: %s level %d; %d gear slots\n",a.Char,a.Class,kit.Level,len(kit.Gear))
    }
    if err:=b.Check(s);err!=nil{return err}
    p:=map[string]any{"task":"chat-owned-scholomance-level60","scenario":s,"roles":roles}
    encoded,err:=json.MarshalIndent(p,"","  ");if err!=nil{return err}
    return os.WriteFile(filepath.Join(root,"plan-template.json"),encoded,0644)
}

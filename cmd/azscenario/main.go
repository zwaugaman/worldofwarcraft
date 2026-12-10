// azscenario prepares native Windows sessions without the Unix benchmark supervisor.
package main

import (
	"encoding/json"
	"fmt"
	"log"
	"math"
	"os"
	"strconv"
	"strings"

	"github.com/pthm/leeroy/azsdk/textfile"
	"github.com/pthm/leeroy/internal/bench/config"
	"github.com/pthm/leeroy/internal/bench/loadout"
	"github.com/pthm/leeroy/world"
)

type plan struct {
	Task     string            `json:"task"`
	Scenario *config.Scenario  `json:"scenario"`
	Roles    map[string]string `json:"roles"`
}

func main() {
	log.SetFlags(0)
	if err := command(os.Args[1:]); err != nil {
		log.Fatal(err)
	}
}

func command(args []string) error {
	if len(args) < 2 {
		return fmt.Errorf("usage: azscenario plan <task.yaml> | apply <plan.json> [--hub] [--position-only] [--restore] | kit-gen <class> <race> <spec> <output.yaml>")
	}
	b, err := config.LoadBench("suite")
	if err != nil {
		return err
	}
	switch args[0] {
	case "plan":
		ss, err := b.LoadTask(args[1], []string{"none"})
		if err != nil {
			return err
		}
		if len(ss) != 1 {
			return fmt.Errorf("expected one native scenario")
		}
		roles := map[string]string{}
		for _, a := range ss[0].Agents {
			roles[a.Char] = b.Specs[a.Spec].Role
		}
		return json.NewEncoder(os.Stdout).Encode(plan{args[1], ss[0], roles})
	case "kit-gen":
		if len(args) != 5 {
			return fmt.Errorf("kit-gen needs class, race, spec and output path")
		}
		class, race := config.Classes[args[1]], config.Races[strings.ReplaceAll(args[2], "_", " ")]
		if class == 0 || race == 0 {
			return fmt.Errorf("unknown class or race")
		}
		k, notes, err := loadout.GenKit(class, race, args[3], 80, 3, 200, 533)
		if err != nil {
			return err
		}
		for _, item := range []config.Stack{{Entry: 33454, Count: 40}, {Entry: 33445, Count: 40}, {Entry: 33447, Count: 10}, {Entry: 33448, Count: 10}} {
			k.Items = append(k.Items, item)
		}
		for entry, name := range map[int]string{33454: "Salted Venison", 33445: "Honeymint Tea", 33447: "Runic Healing Potion", 33448: "Runic Mana Potion"} {
			notes[entry] = name + " (test supplies)"
		}
		for _, item := range map[int][]config.Stack{2: {{Entry: 21177, Count: 100}, {Entry: 17033, Count: 10}}, 5: {{Entry: 44615, Count: 40}}, 8: {{Entry: 17020, Count: 40}}, 11: {{Entry: 44605, Count: 40}, {Entry: 44614, Count: 10}}}[class] {
			k.Items = append(k.Items, item)
			notes[item.Entry] = "class reagent"
		}
		if len(k.Gear) < 14 {
			return fmt.Errorf("refusing incomplete raid kit: %d slots", len(k.Gear))
		}
		return os.WriteFile(args[4], []byte(loadout.KitYAML(k, notes, "Anub'Rekhan 10-player test: level 80, non-raid gear, rare quality, item level <= 200.\nTalents are unspent; the character controller chooses its build.")), 0644)
	case "apply":
		var p plan
		if err := textfile.ReadJSON(args[1], &p); err != nil {
			return err
		}
		if p.Scenario == nil {
			return fmt.Errorf("missing scenario")
		}
		if err := b.Check(p.Scenario); err != nil {
			return err
		}
		hub, positionOnly, restore := false, false, false
		for _, option := range args[2:] {
			switch option {
			case "--hub":
				hub = true
			case "--position-only":
				positionOnly = true
			case "--restore":
				restore = true
			default:
				return fmt.Errorf("unknown apply option %q", option)
			}
		}
		db := world.DB(world.Admin, "acore_characters")
		// Check the entire roster before changing any character.
		for _, a := range p.Scenario.Agents {
			r, err := world.Rows(db, "SELECT class,race,online FROM characters WHERE name=?", a.Char)
			if err != nil {
				return err
			}
			if len(r) != 1 || r[0][0] != strconv.Itoa(config.Classes[a.Class]) || r[0][1] != strconv.Itoa(config.Races[a.Race]) || r[0][2] != "0" {
				return fmt.Errorf("%s must exist, match its class/race and be offline", a.Char)
			}
		}
		for i, a := range p.Scenario.Agents {
			if restore {
				for _, query := range []string{
					"UPDATE characters SET health=100000,power1=100000,playerFlags=playerFlags & ~16,death_expire_time=0 WHERE name=?",
					"DELETE FROM character_aura WHERE guid=(SELECT guid FROM characters WHERE name=?)",
					"UPDATE item_instance ii JOIN acore_world.item_template it ON it.entry=ii.itemEntry SET ii.durability=it.MaxDurability WHERE ii.owner_guid=(SELECT guid FROM characters WHERE name=?)",
				} {
					if _, err := db.Exec(query, a.Char); err != nil {
						return err
					}
				}
			}
			if a.Kit != nil && !positionOnly {
				if err := loadout.ApplyKit(a.Kit, a.Char); err != nil {
					return err
				}
			}
			place := p.Scenario.Start
			if hub {
				v := b.Places["stormwind-trade"]
				place = &v
			}
			if place != nil {
				x, y := place.X, place.Y
				if !hub && p.Scenario.Spread > 0 {
					theta := 2 * math.Pi * float64(i) / float64(len(p.Scenario.Agents))
					x += p.Scenario.Spread / 2 * math.Cos(theta)
					y += p.Scenario.Spread / 2 * math.Sin(theta)
				}
				if _, err := db.Exec("UPDATE characters SET position_x=?,position_y=?,position_z=?,orientation=0,map=?,zone=?,instance_id=0,health=100000,power1=100000 WHERE name=?", x, y, place.Z, place.Map, place.Zone, a.Char); err != nil {
					return err
				}
			}
		}
		return nil
	default:
		return fmt.Errorf("unknown command %q", args[0])
	}
}

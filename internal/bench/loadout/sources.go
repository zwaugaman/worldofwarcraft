package loadout

import (
	"fmt"
	"slices"
	"strings"

	"github.com/pthm/leeroy/world"
)

type lootLink struct{ item, reference int }

type lootCreature struct {
	loot     int
	variants [3]int
}

// A dungeon's heroic creatures are template substitutions, not separate spawn
// rows. Follow only variants of already eligible spawns, retaining that spawn's
// map eligibility. The visited set bounds traversal by the loaded template set,
// including malformed cycles/shared aliases. Loot-reference depth is separate.
func difficultyLootEntries(roots []int, creatures map[int]lootCreature) []int {
	seen, loot := map[int]bool{}, map[int]bool{}
	pending := append([]int(nil), roots...)
	for len(pending) > 0 {
		entry := pending[len(pending)-1]
		pending = pending[:len(pending)-1]
		if entry <= 0 || seen[entry] {
			continue
		}
		seen[entry] = true
		creature, ok := creatures[entry]
		if !ok {
			continue
		}
		if creature.loot > 0 {
			loot[creature.loot] = true
		}
		for _, variant := range creature.variants {
			if variant > 0 && !seen[variant] {
				pending = append(pending, variant)
			}
		}
	}
	out := make([]int, 0, len(loot))
	for entry := range loot {
		out = append(out, entry)
	}
	slices.Sort(out)
	return out
}

// Resolve shared loot references once per node instead of expanding duplicate
// paths in a recursive SQL join. The depth bound matches the original generator.
func resolveLoot(roots []lootLink, refs map[int][]lootLink) map[int]bool {
	out, seen := map[int]bool{}, map[int]int{}
	var visit func(lootLink, int)
	visit = func(link lootLink, depth int) {
		if link.reference == 0 {
			if link.item > 0 {
				out[link.item] = true
			}
			return
		}
		if depth >= 4 {
			return
		}
		if old, ok := seen[link.reference]; ok && old <= depth {
			return
		}
		seen[link.reference] = depth
		for _, child := range refs[link.reference] {
			visit(child, depth+1)
		}
	}
	for _, root := range roots {
		visit(root, 0)
	}
	return out
}

func kitSources(class, race, level, notFrom int) (map[int]string, error) {
	db := world.DB(world.Admin, "acore_world")
	rows, err := world.Rows(db, fmt.Sprintf(`SELECT DISTINCT id FROM wowbench.creature_spawn
 WHERE map NOT IN (%s) AND map<>?`, notMaps), notFrom)
	if err != nil {
		return nil, err
	}
	spawned := make([]int, 0, len(rows))
	for _, row := range rows {
		spawned = append(spawned, atoi(row[0]))
	}
	rows, err = world.Rows(db, `SELECT entry,lootid,difficulty_entry_1,difficulty_entry_2,difficulty_entry_3 FROM creature_template`)
	if err != nil {
		return nil, err
	}
	creatures := make(map[int]lootCreature, len(rows))
	for _, row := range rows {
		creatures[atoi(row[0])] = lootCreature{atoi(row[1]), [3]int{atoi(row[2]), atoi(row[3]), atoi(row[4])}}
	}
	roots := []lootLink{}
	entries := difficultyLootEntries(spawned, creatures)
	if len(entries) > 0 {
		ids := make([]string, len(entries))
		for i, entry := range entries {
			ids[i] = fmt.Sprint(entry) // positive integers read from native templates
		}
		rows, err = world.Rows(db, `SELECT DISTINCT Item,Reference FROM creature_loot_template WHERE Entry IN (`+strings.Join(ids, ",")+`)`)
		if err != nil {
			return nil, err
		}
		for _, row := range rows {
			roots = append(roots, lootLink{atoi(row[0]), atoi(row[1])})
		}
	}
	rows, err = world.Rows(db, fmt.Sprintf(`SELECT l.Item,l.Reference FROM gameobject_loot_template l
 JOIN gameobject_template gt ON gt.type=3 AND gt.Data1=l.Entry
 WHERE EXISTS (SELECT 1 FROM gameobject g WHERE g.id=gt.entry AND g.map NOT IN (%s) AND g.map<>?)`, notMaps), notFrom)
	if err != nil {
		return nil, err
	}
	for _, r := range rows {
		roots = append(roots, lootLink{atoi(r[0]), atoi(r[1])})
	}
	rows, err = world.Rows(db, "SELECT Entry,Item,Reference FROM reference_loot_template")
	if err != nil {
		return nil, err
	}
	refs := map[int][]lootLink{}
	for _, r := range rows {
		refs[atoi(r[0])] = append(refs[atoi(r[0])], lootLink{atoi(r[1]), atoi(r[2])})
	}
	out := map[int]string{}
	for item := range resolveLoot(roots, refs) {
		out[item] = "drop"
	}
	add := func(item int, source string) {
		if item > 0 && !slices.Contains(strings.Split(out[item], ","), source) {
			if out[item] != "" {
				out[item] += ","
			}
			out[item] += source
		}
	}
	alliance := slices.Contains([]int{1, 3, 4, 7, 11}, race)
	rows, err = world.Rows(db, fmt.Sprintf(`SELECT q.RewardItem1,q.RewardItem2,q.RewardItem3,q.RewardItem4,
 q.RewardChoiceItemID1,q.RewardChoiceItemID2,q.RewardChoiceItemID3,q.RewardChoiceItemID4,q.RewardChoiceItemID5,q.RewardChoiceItemID6
 FROM quest_template q LEFT JOIN quest_template_addon a ON a.ID=q.ID
 WHERE q.QuestSortID NOT IN (%s) AND q.QuestSortID NOT IN (SELECT id FROM wowbench.area WHERE map=? AND zone=0)
 AND q.MinLevel<=? AND q.QuestLevel<=?+2 AND (q.AllowableRaces=0 OR q.AllowableRaces & ?)
 AND (COALESCE(a.AllowableClasses,0)=0 OR a.AllowableClasses & ?)
 AND (EXISTS (SELECT 1 FROM creature_queststarter s JOIN creature_template ct ON ct.entry=s.id
 JOIN wowbench.reaction r ON r.faction_template=ct.faction WHERE s.quest=q.ID AND IF(?,r.to_alliance,r.to_horde)<>'hostile'
 AND EXISTS (SELECT 1 FROM wowbench.creature_spawn c WHERE c.id=ct.entry))
 OR EXISTS (SELECT 1 FROM gameobject_queststarter s WHERE s.quest=q.ID))`, raidZones), notFrom, level, level, 1<<(race-1), 1<<(class-1), alliance)
	if err != nil {
		return nil, err
	}
	for _, r := range rows {
		for _, item := range r {
			add(atoi(item), "quest")
		}
	}
	rows, err = world.Rows(db, `SELECT DISTINCT s.create_item FROM trainer_spell ts JOIN trainer t ON t.Id=ts.TrainerId AND t.Type=2
 JOIN wowbench.spell s ON s.id=ts.SpellId WHERE s.create_item>0`)
	if err != nil {
		return nil, err
	}
	for _, r := range rows {
		add(atoi(r[0]), "crafted")
	}
	rows, err = world.Rows(db, `SELECT DISTINCT v.item FROM npc_vendor v JOIN creature_template ct ON ct.entry=v.entry
 JOIN wowbench.reaction r ON r.faction_template=ct.faction WHERE v.ExtendedCost=0 AND IF(?,r.to_alliance,r.to_horde)<>'hostile'
 AND EXISTS (SELECT 1 FROM wowbench.creature_spawn c WHERE c.id=ct.entry)`, alliance)
	if err != nil {
		return nil, err
	}
	for _, r := range rows {
		add(atoi(r[0]), "vendor")
	}
	return out, nil
}

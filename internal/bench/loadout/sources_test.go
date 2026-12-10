package loadout

import (
	"reflect"
	"testing"
)

func TestDifficultyLootIncludesNativeHadronoxHeroicAlias(t *testing.T) {
	// Native evidence: map 601 spawns 28921, whose heroic replacement 31611
	// owns loot 31611 (Essence of Gossamer 37220). It has no direct spawn row.
	creatures := map[int]lootCreature{
		28921: {loot: 28921, variants: [3]int{31611}},
		31611: {loot: 31611},
		15956: {loot: 15956}, // raid-only root was filtered out by map eligibility
	}
	if got := difficultyLootEntries([]int{28921}, creatures); !reflect.DeepEqual(got, []int{28921, 31611}) {
		t.Fatalf("normal and heroic loot = %v", got)
	}
	if got := difficultyLootEntries(nil, creatures); len(got) != 0 {
		t.Fatalf("unseeded/raid-only templates became eligible: %v", got)
	}
}

func TestDifficultyLootAliasesHandleAllSlotsSharedLootCyclesAndMissingTemplates(t *testing.T) {
	creatures := map[int]lootCreature{
		1: {loot: 10, variants: [3]int{2, 3, 4}},
		2: {loot: 20, variants: [3]int{1, 5}},
		3: {loot: 20, variants: [3]int{999}},
		4: {variants: [3]int{5}}, // zero loot still permits a valid replacement
		5: {loot: 50, variants: [3]int{2}},
		9: {loot: 90}, // not reachable from an eligible spawn
	}
	before := creatures[1]
	got := difficultyLootEntries([]int{1, 1, 0, -1, 999}, creatures)
	if !reflect.DeepEqual(got, []int{10, 20, 50}) {
		t.Fatalf("deduplicated eligible loot = %v", got)
	}
	if creatures[1] != before {
		t.Fatal("traversal mutated native template input")
	}
}

func TestDifficultyAliasesRetainBoundedReferenceLootResolution(t *testing.T) {
	entries := difficultyLootEntries([]int{1}, map[int]lootCreature{1: {loot: 10, variants: [3]int{2}}, 2: {loot: 20}})
	loot := map[int][]lootLink{10: {{item: 100}}, 20: {{reference: 30}}}
	var roots []lootLink
	for _, entry := range entries {
		roots = append(roots, loot[entry]...)
	}
	got := resolveLoot(roots, map[int][]lootLink{30: {{item: 200}, {reference: 40}}, 40: {{reference: 50}}, 50: {{reference: 60}}, 60: {{item: 600}, {reference: 70}}, 70: {{item: 700}}})
	if !got[100] || !got[200] || !got[600] || got[700] {
		t.Fatalf("difficulty/reference traversal changed the reference depth bound: %v", got)
	}
}

func TestResolveLootSharedReferencesCyclesAndDepth(t *testing.T) {
	refs := map[int][]lootLink{
		10: {{item: 100}, {reference: 20}},
		20: {{item: 200}, {reference: 10}},
		30: {{reference: 40}}, 40: {{reference: 50}}, 50: {{reference: 60}}, 60: {{item: 600}, {reference: 70}}, 70: {{item: 700}},
	}
	got := resolveLoot([]lootLink{{reference: 10}, {reference: 20}, {reference: 30}, {item: 1}}, refs)
	for _, item := range []int{1, 100, 200, 600} {
		if !got[item] {
			t.Errorf("missing item %d", item)
		}
	}
	if got[700] {
		t.Error("followed a reference past depth four")
	}
}

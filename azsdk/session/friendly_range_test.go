package session

import (
	"os"
	"path/filepath"
	"sync"
	"testing"

	"github.com/pthm/leeroy/azsdk/client"
)

func TestSpellRangeChoosesFriendlyAndPreservesUnknown(t *testing.T) {
	sp := &spellRec{Range: 20, FriendlyRange: 40, RangeVariantsKnown: true}
	friendly, hostile := false, true
	for _, tc := range []struct {
		name    string
		hostile *bool
		want    float64
		variant string
	}{
		{"friendly", &friendly, 40, "friendly"}, {"hostile", &hostile, 20, "hostile"}, {"unknown", nil, 0, "unknown"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got, variant := spellRangeForRelation(sp, tc.hostile)
			if variant != tc.variant || (tc.hostile == nil && got != nil) || (tc.hostile != nil && (got == nil || *got != tc.want)) {
				t.Fatalf("range=%v branch=%s", got, variant)
			}
		})
	}
	sp.FriendlyRange = 20
	if got, variant := spellRangeForRelation(sp, nil); got == nil || *got != 20 || variant != "shared" {
		t.Fatal("shared range required a relationship")
	}
	sp.RangeVariantsKnown = false
	if got, _ := spellRangeForRelation(sp, &friendly); got != nil {
		t.Fatal("missing DBC range was certified")
	}
}

func TestRangeFactionEstimateUsesCasterDirectionAndKeepsMissingUnknown(t *testing.T) {
	ftOnce = sync.Once{}
	ftOnce.Do(func() {
		ftByID = map[uint32]factionTemplate{1: {faction: 1, enemies: [4]uint32{2}}, 2: {faction: 2}, 3: {faction: 3}}
	})
	t.Cleanup(func() { ftOnce = sync.Once{}; ftByID = nil })
	b := testBot()
	b.world.PutObjectForTest(&client.WorldObject{GUID: b.world.CharGUID(), Values: map[uint16]uint32{fieldUnitFaction: 1}})
	for _, tc := range []struct {
		faction uint32
		hostile bool
		known   bool
	}{{1, false, true}, {2, true, true}, {3, false, true}, {999, false, false}, {0, false, false}} {
		target := &client.WorldObject{GUID: 42, Values: map[uint16]uint32{fieldUnitFaction: tc.faction}}
		got, source := observedSpellHostility(b.world, target)
		if tc.known {
			if got == nil || *got != tc.hostile || source != "faction_template_estimate" {
				t.Errorf("faction %d: %v/%s", tc.faction, got, source)
			}
		} else if got != nil || source != "unavailable" {
			t.Errorf("unknown faction %d became a known relation", tc.faction)
		}
	}
}

func TestHolyShockFriendlyRangeFromActualDBC(t *testing.T) {
	dir, _ := filepath.Abs("../../data")
	if _, err := os.Stat(filepath.Join(dir, "dbc", "Spell.dbc")); err != nil {
		t.Skip("no game data in ../../data")
	}
	previous := spellsDir
	t.Cleanup(func() { spellsDir, spellsOnce = previous, sync.Once{}; spells, openLock = nil, nil })
	spellsDir, spellsOnce = dir, sync.Once{}
	sp := spellInfo(48825)
	if sp == nil || !sp.RangeVariantsKnown || sp.Range != 20 || sp.FriendlyRange != 40 {
		t.Fatalf("Holy Shock range metadata: %+v", sp)
	}
	friend := false
	got, variant := spellRangeForRelation(sp, &friend)
	if got == nil || *got != 40 || variant != "friendly" || 31.78958185708704 > *got {
		t.Fatal("valid friendly heal treated as hostile-range excess", got, variant)
	}
}

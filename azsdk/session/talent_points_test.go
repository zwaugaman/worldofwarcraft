package session

import (
	"sync"
	"testing"

	"github.com/pthm/leeroy/azsdk/client"
)

func TestTalentPointsWithoutMetadata(t *testing.T) {
	// Keep the metadata cold so a regression through talents.list is observable
	// even when the developer's game assets are installed.
	reset := func() { talentOnce = sync.Once{}; talentList = nil; talentTabs = nil }
	reset()
	t.Cleanup(reset)
	b := testBot()
	b.setupTalents()
	read := func(want float64) {
		t.Helper()
		got, err := b.lua.Eval("return talents.points()")
		if err != nil || got != want {
			t.Fatalf("points = %v, error = %v; want %v", got, err, want)
		}
		if talentTabs != nil || talentList != nil {
			t.Fatal("scalar points query loaded talent metadata")
		}
	}
	read(0) // no player create/update has arrived
	for _, points := range []uint32{71, 70, 0} {
		b.world.PutObjectForTest(&client.WorldObject{GUID: b.world.CharGUID(), Values: map[uint16]uint32{fieldCharacterPoints: points}})
		read(float64(points))
	}
}

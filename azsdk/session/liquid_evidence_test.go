package session

import (
	"testing"

	"github.com/pthm/leeroy/azsdk/pathfinding"
)

func TestLiquidEvidencePreservesRawProvenance(t *testing.T) {
	c := &pathfinding.CollisionCheck{State: "blocked", Reason: "hazardous_liquid", Segment: 3, Liquid: &pathfinding.LiquidEvidence{Entry: 20, Kind: 3, Level: 293.68, Ground: 293.34, Source: "installed_wmo_and_liquid_dbc"}}
	e := collisionEvidence(c, false)
	if e.Liquid == nil || e.Liquid.Entry != 20 || e.Liquid.Kind != 3 || e.Liquid.RawSpell != 0 || e.Liquid.Source != "installed_wmo_and_liquid_dbc" || e.Reason != "hazardous_liquid" {
		t.Fatalf("public evidence lost: %+v", e)
	}
	c.Liquid.Entry = 21
	if e.Liquid.Entry != 20 {
		t.Fatal("public evidence aliases source")
	}
}

package navigation

import (
	"testing"

	"github.com/pthm/leeroy/azsdk/pathfinding"
)

func TestLiquidEvidenceCloneDoesNotMutateCachedPath(t *testing.T) {
	r := &PathResult{Collision: &pathfinding.CollisionCheck{Reason: "hazardous_liquid", Liquid: &pathfinding.LiquidEvidence{Entry: 20, Kind: 3}}}
	c := r.Clone()
	c.Collision.Liquid.Entry = 1
	if r.Collision.Liquid.Entry != 20 {
		t.Fatal("cloned evidence aliased cached path")
	}
}

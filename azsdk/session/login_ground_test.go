package session

import (
	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/navigation"
	"math"
	"testing"
)

type loginGroundNavigator struct {
	navigation.Navigator
	height, terrain     float32
	found, terrainFound bool
	hint                float32
}

func (n *loginGroundNavigator) GetHeight(_ uint32, _, _, hint float32) (float32, bool) {
	n.hint = hint
	return n.height, n.found
}
func (n *loginGroundNavigator) GetTerrainHeight(_ uint32, _, _ float32) (float32, bool) {
	return n.terrain, n.terrainFound
}

func TestLoginGroundCorrectionPreservesObservedFloor(t *testing.T) {
	const initial float32 = 259.4154
	for _, c := range []struct {
		name         string
		height       float32
		found        bool
		terrain      float32
		terrainFound bool
		want         float32
	}{
		{"native Naxx lower surface", 170, true, 0, false, initial},
		{"underlying terrain fallback", 0, false, 128, true, initial},
		{"distant upper floor", 287, true, 0, false, initial},
		{"near lower floor", 259, true, 0, false, 259},
		{"near upper floor", 260, true, 0, false, 260},
		{"unknown ground", 0, false, 0, false, initial},
		{"nonfinite ground", float32(math.Inf(-1)), true, 0, false, initial},
		{"NaN ground", float32(math.NaN()), true, 0, false, initial},
	} {
		t.Run(c.name, func(t *testing.T) {
			w := client.NewWorldClient("test", nil, func(string, ...any) {})
			w.UpdatePosition(3350, -3705, initial, 1.57)
			n := &loginGroundNavigator{height: c.height, found: c.found, terrain: c.terrain, terrainFound: c.terrainFound}
			b := &Bot{world: w, nav: n}
			b.correctLoginGround()
			x, y, z, o, _ := w.Position()
			if x != 3350 || y != -3705 || o != 1.57 || z != c.want {
				t.Fatalf("pose=(%v,%v,%v,%v), wanted unchanged x/y/orientation and z=%v", x, y, z, o, c.want)
			}
			if n.hint != initial+5 {
				t.Fatalf("navigation height hint=%v", n.hint)
			}
		})
	}
}

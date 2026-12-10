package world

import (
	"testing"

	"github.com/pthm/leeroy/azsdk/clientdata"
)

func TestPlacementCacheSeparatesMapsAndModelKinds(t *testing.T) {
	model := &clientdata.Model{
		Verts: [][3]float32{{0, 0, 0}, {1, 0, 0}, {0, 1, 0}},
		Tris:  [][3]uint32{{0, 1, 2}},
	}
	const name = "test/placement-cache.m2"
	modelMu.Lock()
	modelFiles[name] = model
	modelMu.Unlock()
	pl := clientdata.Placement{Name: name, UniqueID: ^uint32(0) - 17, Scale: 1}
	keys := []placementKey{{0, pl.UniqueID, false}, {1, pl.UniqueID, false}, {0, pl.UniqueID, true}}
	t.Cleanup(func() {
		modelMu.Lock()
		delete(modelFiles, name)
		modelMu.Unlock()
		for _, key := range keys {
			placements.Delete(key)
		}
	})
	first := placedOf(0, pl, false)
	if len(first) != 1 {
		t.Fatalf("first placement: %v", first)
	}
	if repeated := placedOf(0, pl, false); len(repeated) != 1 || repeated[0] != first[0] {
		t.Fatal("the same placement should reuse its geometry")
	}
	pl.Pos[0] = 100
	otherMap := placedOf(1, pl, false)
	if len(otherMap) != 1 || otherMap[0] == first[0] || otherMap[0].verts[0] == first[0].verts[0] {
		t.Fatal("one map reused another map's model placement")
	}
	pl.Pos[0] = 200
	otherKind := placedOf(0, pl, true)
	if len(otherKind) != 1 || otherKind[0] == first[0] || otherKind[0].verts[0] == first[0].verts[0] {
		t.Fatal("a WMO reused an M2 placement with the same ID")
	}
}

package pathfinding

import (
	"context"
	"testing"
)

func TestControlledGroundOnlyRejectsEveryNonGroundMode(t *testing.T) {
	pf := interiorFinder(t, floorCell{10, 10, 0})
	route, err := pf.FindPath(Point3D{12, 12, 0}, Point3D{18, 18, 0})
	if err != nil {
		t.Fatal(err)
	}
	svc := &PathFindingService{pools: map[uint32]*pathFinderPool{0: {finders: []*PathFinder{pf}}}}
	for _, flags := range []uint16{1, 0, 2, 4, 8, 9} {
		pf.navMesh.SetPolyFlags(route.Corridor[0], flags)
		e := svc.ValidateGroundOnlyContext(context.Background(), 0, route)
		if (flags == 1) != (e == nil) {
			t.Fatalf("flags %d: %v", flags, e)
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if svc.ValidateGroundOnlyContext(ctx, 0, route) == nil {
		t.Fatal("cancelled ground check succeeded")
	}
	if svc.ValidateGroundOnlyContext(context.Background(), 0, nil) == nil {
		t.Fatal("missing refs passed")
	}
}

package pathfinding

import (
	"context"
	"testing"
)

func TestAirborneBodySweepIncludesFootRegionAndCancellation(t *testing.T) {
	vm, _ := collisionFixture(t, []Vector3{{-5, -3, .1}, {-5, 3, .1}, {-5, 3, .6}, {-5, -3, .6}}, []MeshTriangle{{0, 1, 2}, {0, 2, 3}})
	svc := &PathFindingService{vmapMgr: vm}
	if !svc.StaticCollisionConfigured() {
		t.Fatal("configured backend hidden")
	}
	a, b := Point3D{}, Point3D{X: 10}
	if hit := svc.SweepBodyContext(context.Background(), 0, a, b, WalkingBody()); hit.State != "clear" {
		t.Fatalf("walking control: %+v", hit)
	}
	body := WalkingBody()
	body.StepHeight = 0
	if hit := svc.SweepBodyContext(context.Background(), 0, a, b, body); hit.State != "blocked" || hit.Normal.X > -.9 {
		t.Fatalf("air foot region missed: %+v", hit)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if hit := svc.SweepBodyContext(ctx, 0, a, b, body); hit.State != "unknown" {
		t.Fatalf("cancel ignored: %+v", hit)
	}
	var absent *PathFindingService
	if absent.StaticCollisionConfigured() || (&PathFindingService{}).StaticCollisionConfigured() {
		t.Fatal("absent backend advertised as configured")
	}
	if hit := absent.SweepBodyContext(context.Background(), 0, a, b, body); hit.State != "unknown" {
		t.Fatalf("absent geometry: %+v", hit)
	}
}

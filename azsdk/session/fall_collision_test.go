package session

import (
	"context"
	"os"
	"path/filepath"
	"testing"

	"github.com/pthm/leeroy/azsdk/navigation"
	"github.com/pthm/leeroy/azsdk/pathfinding"
)

type fallBodyProbe struct {
	t      *testing.T
	want   context.Context
	called bool
}

func (p *fallBodyProbe) StaticCollisionConfigured() bool { return true }

func (p *fallBodyProbe) SweepBodyContext(ctx context.Context, m uint32, a, b navigation.Point3D, body pathfinding.BodyProfile) pathfinding.CollisionCheck {
	p.called = true
	if ctx != p.want || m != 533 || a != (navigation.Point3D{X: 1, Y: 2, Z: 3}) || b != (navigation.Point3D{X: 4, Y: 5, Z: 6}) || body.StepHeight != 0 || body.Radius != .3 || body.Height != 2.03128 {
		p.t.Fatalf("airborne adapter changed inputs/body: %v %v %v %+v", m, a, b, body)
	}
	return pathfinding.CollisionCheck{State: "blocked", Fraction: .25, Normal: pathfinding.Point3D{X: -1}, Reason: "fixture"}
}
func TestFallingBodyAdapterPreservesContextAndEvidence(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	nav := &fallBodyProbe{t: t, want: ctx}
	hit := sweepFallingBody(ctx, nav, 533, [3]float32{1, 2, 3}, [3]float32{4, 5, 6})
	if !nav.called || hit.State != "blocked" || hit.Fraction != .25 || hit.Normal != ([3]float32{-1, 0, 0}) || hit.Reason != "fixture" {
		t.Fatalf("lost collision evidence: %+v", hit)
	}
}

func TestFallCollisionBackendConfiguration(t *testing.T) {
	if fallCollisionEnabled(nil) || fallCollisionEnabled(navigation.NewEmbeddedNavigator("")) {
		t.Fatal("unconfigured navigator would replace legacy ground-only physics")
	}
	// A configured but currently incomplete map remains an unknown collision
	// query, distinct from an SDK intentionally opened without a backend.
	dir := t.TempDir()
	for _, name := range []string{"maps", "vmaps", "mmaps"} {
		if err := os.Mkdir(filepath.Join(dir, name), 0700); err != nil {
			t.Fatal(err)
		}
	}
	nav := navigation.NewEmbeddedNavigator(dir)
	if !fallCollisionEnabled(nav) {
		t.Fatal("configured backend did not enable collision checks")
	}
	if hit := nav.(navigation.BodySweeper).SweepBodyContext(context.Background(), 533, navigation.Point3D{}, navigation.Point3D{X: 1}, pathfinding.WalkingBody()); hit.State != "unknown" {
		t.Fatalf("configured backend confused with known map coverage: %+v", hit)
	}
}

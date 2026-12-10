package navigation

import (
	"context"
	"os"
	"testing"
	"time"
)

func TestControlledRouteInstalledRazuvious(t *testing.T) {
	data := os.Getenv("CONTROLLED_WALK_DATA")
	if data == "" {
		t.Skip("set CONTROLLED_WALK_DATA for the installed static room check")
	}
	n := NewEmbeddedNavigator(data)
	defer n.Close()
	strict, ok := n.(interface {
		ControlledPathContext(context.Context, uint32, Point3D, Point3D) (*PathResult, error)
	})
	if !ok {
		t.Fatal("missing controlled navigation")
	}
	a := Point3D{X: 2758.24, Y: -3110.97, Z: 267.685}
	b := Point3D{X: 2764, Y: -3088, Z: 267.685}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	p, e := strict.ControlledPathContext(ctx, 533, a, b)
	if e != nil {
		t.Fatal(e)
	}
	if !p.Found || p.Partial || len(p.Points) < 2 || p.Collision == nil || p.Collision.State != "clear" || len(p.Jumps) != 0 {
		t.Fatalf("invalid strict route: %+v", p)
	}
	if d := p.Points[0].DistanceTo(a); d > 0.5 {
		t.Fatalf("origin projection %.3f", d)
	}
	if d := p.Points[len(p.Points)-1].DistanceTo(b); d > 0.5 {
		t.Fatalf("endpoint projection %.3f", d)
	}
	t.Logf("room-only offline route: %d checked points; endpoints %+v -> %+v", len(p.Points), p.Points[0], p.Points[len(p.Points)-1])
}

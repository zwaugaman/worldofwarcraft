package session

import (
	"context"

	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/navigation"
	"github.com/pthm/leeroy/azsdk/pathfinding"
)

func (b *Bot) configureFallCollision() {
	if b.world == nil {
		return
	}
	if !fallCollisionEnabled(b.nav) {
		// New flights retain legacy behavior. An existing collision-aware
		// flight keeps its motion record and treats removal as unknown.
		b.world.SetFallSweepFunc(nil)
		return
	}
	b.world.SetFallSweepFunc(func(ctx context.Context, mapID uint32, a, dest [3]float32) client.FallSweepResult {
		nav, ok := b.nav.(navigation.BodySweeper)
		if !ok || !nav.StaticCollisionConfigured() {
			return client.FallSweepResult{State: "unknown", Reason: "navigator no longer supplies static collision"}
		}
		return sweepFallingBody(ctx, nav, mapID, a, dest)
	})
}

func fallCollisionEnabled(nav navigation.Navigator) bool {
	sweep, ok := nav.(navigation.BodySweeper)
	return ok && sweep.StaticCollisionConfigured()
}

func sweepFallingBody(ctx context.Context, nav navigation.BodySweeper, mapID uint32, a, dest [3]float32) client.FallSweepResult {
	body := pathfinding.WalkingBody()
	body.StepHeight = 0 // airborne characters cannot step over an obstacle
	hit := nav.SweepBodyContext(ctx, mapID, navigation.Point3D{X: a[0], Y: a[1], Z: a[2]}, navigation.Point3D{X: dest[0], Y: dest[1], Z: dest[2]}, body)
	return client.FallSweepResult{State: hit.State, Fraction: hit.Fraction, Normal: [3]float32{hit.Normal.X, hit.Normal.Y, hit.Normal.Z}, Reason: hit.Reason}
}

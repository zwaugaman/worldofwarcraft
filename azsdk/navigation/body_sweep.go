package navigation

import (
	"context"

	"github.com/pthm/leeroy/azsdk/pathfinding"
)

// BodySweeper is an optional static collision capability. Navigator implementations
// without collision data keep their existing interface and behavior.
type BodySweeper interface {
	StaticCollisionConfigured() bool
	SweepBodyContext(context.Context, uint32, Point3D, Point3D, pathfinding.BodyProfile) pathfinding.CollisionCheck
}

func (n *embeddedNavigator) StaticCollisionConfigured() bool {
	return n.svc.StaticCollisionConfigured()
}

func (n *embeddedNavigator) SweepBodyContext(ctx context.Context, mapID uint32, a, b Point3D, body pathfinding.BodyProfile) pathfinding.CollisionCheck {
	return n.svc.SweepBodyContext(ctx, mapID, pathfinding.Point3D(a), pathfinding.Point3D(b), body)
}

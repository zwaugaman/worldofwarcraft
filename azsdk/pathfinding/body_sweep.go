package pathfinding

import "context"

// StaticCollisionConfigured reports backend configuration, not loaded coverage
// or clearance for any particular map or segment.
func (s *PathFindingService) StaticCollisionConfigured() bool {
	return s != nil && s.vmapMgr != nil
}

// SweepBodyContext checks static WMO/M2 body clearance without planning a route.
// It preserves unknown coverage and cancellation; terrain support remains a
// separate height query, as in prepared walking and jumping routes.
func (s *PathFindingService) SweepBodyContext(ctx context.Context, mapID uint32, a, b Point3D, body BodyProfile) CollisionCheck {
	if err := ctx.Err(); err != nil {
		return unknownCollision(err.Error())
	}
	if s == nil || s.vmapMgr == nil {
		return unknownCollision("static collision unavailable")
	}
	return s.vmapMgr.SweepBodyContext(ctx, mapID, a, b, body)
}

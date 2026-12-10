package pathfinding

import (
	"context"
	"fmt"
	"github.com/pthm/leeroy/azsdk/internal/detour"
)

// ValidateGroundOnlyContext is deliberately stricter than ordinary player
// navigation: no water, hazardous/unknown modes or unobserved polygon flags.
func (s *PathFindingService) ValidateGroundOnlyContext(ctx context.Context, m uint32, r *PathResult) error {
	if r == nil || len(r.Corridor) == 0 {
		return fmt.Errorf("ground surface references missing")
	}
	for _, offmesh := range r.Transitions {
		if offmesh {
			return fmt.Errorf("controlled off-mesh traversal unsupported")
		}
	}
	pf, err := s.acquirePathFinderContext(ctx, m)
	if err != nil {
		return err
	}
	defer s.releasePathFinder(m, pf)
	if err = lockContext(ctx, pf.meshMu.TryRLock); err != nil {
		return err
	}
	defer pf.meshMu.RUnlock()
	for _, ref := range r.Corridor {
		if err = ctx.Err(); err != nil {
			return err
		}
		var flags uint16
		if detour.DtStatusFailed(pf.navMesh.GetPolyFlags(ref, &flags)) || flags != 1 {
			return fmt.Errorf("controlled walk requires only observed NAV_GROUND polygons")
		}
	}
	return nil
}

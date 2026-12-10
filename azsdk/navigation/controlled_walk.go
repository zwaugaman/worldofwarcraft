package navigation

import (
	"context"
	"fmt"
	"github.com/pthm/leeroy/azsdk/pathfinding"
)

// ControlledPathContext supplies a strict walking route. It never trusts a
// short collision disagreement and never authorizes a jump or water polygon.
func (n *embeddedNavigator) ControlledPathContext(ctx context.Context, m uint32, a, b Point3D) (*PathResult, error) {
	raw, err := n.svc.FindPathContext(ctx, m, pathfinding.Point3D{X: a.X, Y: a.Y, Z: a.Z}, pathfinding.Point3D{X: b.X, Y: b.Y, Z: b.Z})
	if err != nil {
		return nil, err
	}
	if raw == nil || raw.Type != pathfinding.PathfindNormal || len(raw.Points) < 2 {
		return nil, fmt.Errorf("complete controlled route required")
	}
	p, err := n.svc.PrepareWalkingContext(ctx, m, raw, pathfinding.WalkingBody())
	if err != nil {
		return nil, err
	}
	if p.NavmeshWins != 0 || len(p.Jumps) != 0 {
		return nil, fmt.Errorf("controlled route needs unsupported traversal")
	}
	for _, wet := range p.Swimming {
		if wet {
			return nil, fmt.Errorf("controlled route requires swimming")
		}
	}
	if err = n.svc.ValidateGroundOnlyContext(ctx, m, p.Surface); err != nil {
		return nil, err
	}
	out := convertResult(p.Surface)
	out.Collision = &p.Collision
	out.Replanned = p.Replanned
	out.Points = make([]Point3D, len(p.Points))
	for i, v := range p.Points {
		out.Points[i] = Point3D{X: v.X, Y: v.Y, Z: v.Z}
	}
	return out, nil
}

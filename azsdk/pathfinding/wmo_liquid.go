package pathfinding

import (
	"context"
	"encoding/binary"
	"fmt"
	"io"
	"math"
)

const liquidTileSize = float32(533.33333333 / 128)

// Layout/interpolation: AzerothCore WorldModel.cpp WmoLiquid::{readFromFile,
// GetLiquidHeight}. Type is the raw WMO LiquidType.dbc entry, before area overrides.
type wmoLiquid struct {
	w, h    uint32
	corner  Vector3
	entry   uint32
	heights []float32
	flags   []byte
}

func readWMOLiquid(r io.Reader, size uint32) (*wmoLiquid, error) {
	if size < 28 || size > maxVMapChunkBytes {
		return nil, fmt.Errorf("invalid LIQU size %d", size)
	}
	var head struct {
		W, H   uint32
		Corner Vector3
		Entry  uint32
	}
	if err := binary.Read(r, binary.LittleEndian, &head); err != nil {
		return nil, err
	}
	if head.W > maxVMapChunkBytes/4 || head.H > maxVMapChunkBytes/4 {
		return nil, fmt.Errorf("LIQU dimensions exceed bound")
	}
	n, tiles := uint64(1), uint64(0)
	if head.W != 0 && head.H != 0 {
		n = (uint64(head.W) + 1) * (uint64(head.H) + 1)
		tiles = uint64(head.W) * uint64(head.H)
	}
	if n > uint64(maxVMapChunkBytes)/4 || 24+4*n+tiles != uint64(size) {
		return nil, fmt.Errorf("inconsistent LIQU dimensions %d x %d", head.W, head.H)
	}
	l := &wmoLiquid{w: head.W, h: head.H, corner: head.Corner, entry: head.Entry, heights: make([]float32, int(n)), flags: make([]byte, int(tiles))}
	if err := binary.Read(r, binary.LittleEndian, l.heights); err != nil {
		return nil, err
	}
	if _, err := io.ReadFull(r, l.flags); err != nil {
		return nil, err
	}
	if !finiteLiquid(l.corner.X) || !finiteLiquid(l.corner.Y) || !finiteLiquid(l.corner.Z) {
		return nil, fmt.Errorf("non-finite LIQU corner")
	}
	for _, v := range l.heights {
		if math.IsNaN(float64(v)) || math.IsInf(float64(v), 0) {
			return nil, fmt.Errorf("non-finite LIQU height")
		}
	}
	return l, nil
}

func (l *wmoLiquid) level(p Vector3) (float32, bool) {
	if l == nil {
		return 0, false
	}
	if len(l.flags) == 0 {
		return l.heights[0], true
	}
	x, y := (p.X-l.corner.X)/liquidTileSize, (p.Y-l.corner.Y)/liquidTileSize
	if x < 0 || y < 0 || x >= float32(l.w) || y >= float32(l.h) {
		return 0, false
	}
	i, j := uint32(x), uint32(y)
	if l.flags[i+j*l.w]&15 == 15 {
		return 0, false
	}
	dx, dy := x-float32(i), y-float32(j)
	row := l.w + 1
	z := l.heights[i+j*row]
	if dx > dy {
		return z + dx*(l.heights[i+1+j*row]-z) + dy*(l.heights[i+1+(j+1)*row]-l.heights[i+1+j*row]), true
	}
	return z + dx*(l.heights[i+1+(j+1)*row]-l.heights[i+(j+1)*row]) + dy*(l.heights[i+(j+1)*row]-z), true
}

type liquidContact struct {
	Entry            uint32
	Level, Ground    float32
	Model            string
	Position, Normal Point3D
}

func modelWorldPoint(mi *ModelInstance, p Vector3) Vector3 {
	r := mi.iInvRot
	v := Vector3{r[0][0]*p.X + r[1][0]*p.Y + r[2][0]*p.Z, r[0][1]*p.X + r[1][1]*p.Y + r[2][1]*p.Z, r[0][2]*p.X + r[1][2]*p.Y + r[2][2]*p.Z}.Mul(mi.spawn.iScale)
	return Vector3{mi.iPos.X - v.X, mi.iPos.Y - v.Y, mi.iPos.Z + v.Z}
}

// wmoLiquidContacts checks a prospective foot position, without asserting the
// server's phase, dynamic objects, area override or aura state. A liquid below
// the highest solid floor is not contact with the upper floor.
func (vm *VMapManager) wmoLiquidContacts(ctx context.Context, m uint32, p Point3D) ([]liquidContact, error) {
	box := boundsOf(vec(p))
	box = box.expanded(.3)
	tree, instances, err := vm.collisionModels(ctx, m, box)
	if err != nil {
		return nil, err
	}
	origin := Vector3{p.X, p.Y, p.Z + .1}
	ground := float32(math.Inf(-1))
	models := make([]*WorldModel, len(instances))
	for i, mi := range instances {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		model, ok := tree.modelForInstanceContext(ctx, mi)
		if !ok {
			return nil, fmt.Errorf("liquid model unavailable")
		}
		models[i] = model
		if d := tree.intersectModelHeightContext(ctx, mi, model, origin, DEFAULT_HEIGHT_SEARCH); d > 0 && d < DEFAULT_HEIGHT_SEARCH {
			ground = max(ground, origin.Z-d)
		}
	}
	contacts := []liquidContact{}
	for i, mi := range instances {
		mp := modelPoint(mi, vec(p))
		for _, g := range models[i].groupModels {
			if err := ctx.Err(); err != nil {
				return nil, err
			}
			if g.liquid == nil || mp.X < g.bounds.Low.X || mp.X > g.bounds.High.X || mp.Y < g.bounds.Low.Y || mp.Y > g.bounds.High.Y || mp.Z+.1 < g.bounds.Low.Z {
				continue
			}
			level, ok := g.liquid.level(mp)
			if !ok {
				continue
			}
			world := modelWorldPoint(mi, Vector3{mp.X, mp.Y, level})
			if world.Z <= ground || !fuzzyGe(p.Z, ground-GROUND_HEIGHT_TOLERANCE) || world.Z-p.Z <= -.1 {
				continue
			}
			// Nearest liquid-grid edge supplies a general detour direction.
			n := Vector3{X: -1}
			best := mp.X - g.liquid.corner.X
			for _, c := range []struct {
				d float32
				n Vector3
			}{{g.liquid.corner.X + float32(g.liquid.w)*liquidTileSize - mp.X, Vector3{X: 1}}, {mp.Y - g.liquid.corner.Y, Vector3{Y: -1}}, {g.liquid.corner.Y + float32(g.liquid.h)*liquidTileSize - mp.Y, Vector3{Y: 1}}} {
				if c.d < best {
					best, n = c.d, c.n
				}
			}
			contacts = append(contacts, liquidContact{Entry: g.liquid.entry, Level: world.Z, Ground: ground, Model: mi.spawn.name, Position: p, Normal: point(worldNormal(mi, n))})
		}
	}
	return contacts, ctx.Err()
}

func finiteLiquid(v float32) bool { return !math.IsNaN(float64(v)) && !math.IsInf(float64(v), 0) }

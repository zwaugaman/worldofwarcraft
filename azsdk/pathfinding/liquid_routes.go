package pathfinding

import (
	"context"
	"encoding/binary"
	"fmt"
	"math"
	"os"
	"path/filepath"
)

// LiquidEvidence identifies installed, raw WMO/DBC data, not a live aura or the
// server's area override. Entry 20 may, for example, be overridden by the server.
type LiquidEvidence struct {
	Entry  uint32  `json:"entry"`
	Kind   uint32  `json:"kind"`
	Spell  uint32  `json:"raw_spell"`
	Level  float32 `json:"level"`
	Ground float32 `json:"ground"`
	Source string  `json:"source"`
}

type liquidType struct{ kind, spell uint32 }

func readLiquidTypes(file string) (map[uint32]liquidType, error) {
	f, err := os.Open(file)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return nil, err
	}
	if st.Size() < 20 || st.Size() > 16*1024*1024 {
		return nil, fmt.Errorf("invalid LiquidType.dbc size")
	}
	b := make([]byte, st.Size())
	if _, err = f.ReadAt(b, 0); err != nil {
		return nil, err
	}
	n, fields, size, strings := binary.LittleEndian.Uint32(b[4:]), binary.LittleEndian.Uint32(b[8:]), binary.LittleEndian.Uint32(b[12:]), binary.LittleEndian.Uint32(b[16:])
	if string(b[:4]) != "WDBC" || fields < 6 || uint64(fields)*4 != uint64(size) || uint64(20)+uint64(n)*uint64(size)+uint64(strings) != uint64(len(b)) {
		return nil, fmt.Errorf("invalid LiquidType.dbc layout")
	}
	entries := make(map[uint32]liquidType, n)
	for i := uint32(0); i < n; i++ {
		row := b[20+int(i)*int(size):]
		id := binary.LittleEndian.Uint32(row)
		kind := binary.LittleEndian.Uint32(row[12:])
		spell := binary.LittleEndian.Uint32(row[20:])
		if kind > 3 {
			return nil, fmt.Errorf("invalid liquid kind %d", kind)
		}
		entries[id] = liquidType{kind, spell}
	}
	return entries, nil
}

func (s *PathFindingService) liquidType(entry uint32) (liquidType, error) {
	s.liquidOnce.Do(func() {
		s.liquidTypes, s.liquidErr = readLiquidTypes(filepath.Join(s.vmapMgr.basePath, "..", "dbc", "LiquidType.dbc"))
	})
	if s.liquidErr != nil {
		return liquidType{}, s.liquidErr
	}
	t, ok := s.liquidTypes[entry]
	if !ok {
		return t, fmt.Errorf("liquid entry %d missing from LiquidType.dbc", entry)
	}
	return t, nil
}

// harmfulLiquid checks actual WMO foot contact. A coarse NAV_WATER polygon can
// cover both a dry platform and shallow slime, so its flag cannot decide this.
func (s *PathFindingService) harmfulLiquid(ctx context.Context, m uint32, p Point3D) (*CollisionCheck, error) {
	contacts, err := s.vmapMgr.wmoLiquidContacts(ctx, m, p)
	if err != nil {
		return nil, err
	}
	for _, c := range contacts {
		kind, err := s.liquidType(c.Entry)
		if err != nil {
			return nil, err
		}
		if kind.kind >= 2 || kind.spell != 0 {
			if !finiteLiquid(c.Ground) {
				return nil, fmt.Errorf("harmful liquid floor unavailable")
			}
			return &CollisionCheck{State: "blocked", Reason: "hazardous_liquid", Position: p, Normal: c.Normal, Model: c.Model, Liquid: &LiquidEvidence{Entry: c.Entry, Kind: kind.kind, Spell: kind.spell, Level: c.Level, Ground: c.Ground, Source: "installed_wmo_and_liquid_dbc"}}, nil
		}
	}
	return nil, ctx.Err()
}

// Validate the final walking/jumping path, including the actual start connector
// and long legs. Checking only source vertices misses a pool between dry ends.
func (s *PathFindingService) harmfulLiquidPath(ctx context.Context, m uint32, points []Point3D) *CollisionCheck {
	for i, p := range points {
		a := p
		if i > 0 {
			a = points[i-1]
		}
		dx, dy, dz := float64(p.X-a.X), float64(p.Y-a.Y), float64(p.Z-a.Z)
		steps := max(1, int(math.Ceil(math.Sqrt(dx*dx+dy*dy+dz*dz)/.25)))
		for k := 1; k <= steps; k++ {
			if err := ctx.Err(); err != nil {
				c := unknownCollision(err.Error())
				return &c
			}
			f := float32(k) / float32(steps)
			at := Point3D{a.X + (p.X-a.X)*f, a.Y + (p.Y-a.Y)*f, a.Z + (p.Z-a.Z)*f}
			c, err := s.harmfulLiquid(ctx, m, at)
			if err != nil {
				v := unknownCollision("liquid coverage unavailable: " + err.Error())
				v.Segment = max(1, i)
				v.Position = at
				return &v
			}
			if c != nil {
				c.Segment = max(1, i)
				return c
			}
		}
	}
	return nil
}

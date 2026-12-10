package pathfinding

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/internal/detour"
)

func TestInstalledSlimeRouteAudit(t *testing.T) {
	dir, out := os.Getenv("SLIME_DATA"), os.Getenv("SLIME_AUDIT")
	if dir == "" || out == "" {
		t.Skip("set SLIME_DATA and SLIME_AUDIT for offline installed-data audit")
	}
	s := NewPathFindingServiceFromDataDir(dir)
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	from, to, cross := Point3D{3040, -3250, 293.9}, Point3D{3103.86, -3199.29, 294.063}, Point3D{3050.3475, -3244.4171, 293.3652}
	p, err := s.acquirePathFinderContext(ctx, 533)
	if err != nil {
		t.Fatal(err)
	}
	type sample struct {
		Position Point3D
		Ref      string
		Flags    uint16
		Area     uint8
	}
	samples := func(r *PathResult) []sample {
		rows := []sample{}
		p.navMeshRLock()
		defer p.navMeshRUnlock()
		for i, point := range r.Points {
			var flags uint16
			var area uint8
			ref := detour.DtPolyRef(0)
			if i < len(r.PointPolys) {
				ref = r.PointPolys[i]
			}
			p.navMesh.GetPolyFlags(ref, &flags)
			p.navMesh.GetPolyArea(ref, &area)
			rows = append(rows, sample{point, formatRef(ref), flags, area})
		}
		return rows
	}
	result := map[string]any{"scope": "offline path + installed polygons; native aura/authoritative liquid assignment remains separate", "from": from, "to": to, "crossing": cross}
	r, err := p.FindPathContext(ctx, from, to)
	if err != nil {
		t.Fatal(err)
	}
	result["normal_path_type"] = r.Type
	result["normal_points"] = samples(r)
	p.navMeshRLock()
	var nearest detour.DtPolyRef
	var closest [3]float32
	p.query.FindNearestPoly([]float32{cross.Y, cross.Z, cross.X}, []float32{.5, 3, .5}, p.filter, &nearest, closest[:])
	var f uint16
	var a uint8
	p.navMesh.GetPolyFlags(nearest, &f)
	p.navMesh.GetPolyArea(nearest, &a)
	p.navMeshRUnlock()
	result["crossing_nearest"] = map[string]any{"ref": formatRef(nearest), "flags": f, "area": a, "recast_position": closest}
	p.filter.SetIncludeFlags(1)
	dry, e := p.FindPathContext(ctx, from, to)
	result["ground_only_error"] = errorText(e)
	if dry != nil {
		result["ground_only_type"] = dry.Type
		result["ground_only_points"] = samples(dry)
	}
	p.filter.SetIncludeFlags(9)
	s.releasePathFinder(533, p)
	prepared, e := s.PrepareWalkingContext(ctx, 533, r, WalkingBody())
	result["normal_prepare_error"] = errorText(e)
	result["normal_prepared"] = prepared
	if dry != nil && completePath(dry) {
		prepared, e := s.PrepareWalkingContext(ctx, 533, dry, WalkingBody())
		result["ground_only_prepare_error"] = errorText(e)
		result["ground_only_prepared"] = prepared
	}
	if s.terrainMgr != nil {
		h, w, area, e := s.terrainMgr.GetGridSampleContext(ctx, 533, cross.X, cross.Y)
		result["terrain_sample"] = map[string]any{"ground": h, "liquid": w, "area": area, "error": errorText(e)}
	}
	// Encode non-finite terrain levels as text, preserving unknowns.
	if v, ok := result["terrain_sample"].(map[string]any); ok {
		for _, k := range []string{"ground", "liquid"} {
			v[k] = fmt.Sprint(v[k])
		}
	}

	checks := []any{}
	for _, pt := range []Point3D{from, cross, to} {
		contacts, err := s.vmapMgr.wmoLiquidContacts(ctx, 533, pt)
		checks = append(checks, map[string]any{"position": pt, "contacts": contacts, "error": errorText(err)})
	}
	result["wmo_contacts"] = checks
	b, e := json.MarshalIndent(result, "", "  ")
	if e != nil {
		t.Fatal(e)
	}
	if e = os.WriteFile(out, b, 0600); e != nil {
		t.Fatal(e)
	}
	t.Logf("audit saved %s; crossing flags=%#x area=%d normal_points=%d", out, f, a, len(r.Points))
}

func formatRef(r detour.DtPolyRef) string { return fmt.Sprint(uint64(r)) }
func errorText(e error) string {
	if e == nil {
		return ""
	}
	return e.Error()
}

func TestInstalledSlimeRouteRefusesHarmfulWMO(t *testing.T) {
	dir := os.Getenv("SLIME_DATA")
	if dir == "" {
		t.Skip("set SLIME_DATA for the installed Naxxramas regression")
	}
	s := NewPathFindingServiceFromDataDir(dir)
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
	defer cancel()
	from, to := Point3D{3040, -3250, 293.9}, Point3D{3103.86, -3199.29, 294.063}
	r, err := s.FindPathContext(ctx, 533, from, to)
	if err != nil || !completePath(r) {
		t.Fatalf("raw mesh control changed: %+v %v", r, err)
	}
	p, err := s.PrepareWalkingContext(ctx, 533, r, WalkingBody())
	if err == nil || p == nil || p.Collision.Reason != "hazardous_liquid" || p.Collision.Liquid == nil || p.Collision.Liquid.Entry != 20 || p.Collision.Liquid.Kind != 3 {
		t.Fatalf("route through installed damaging liquid was certified or misclassified: error=%v prepared=%+v", err, p)
	}
	for _, at := range []Point3D{from, to} {
		c, e := s.harmfulLiquid(ctx, 533, at)
		if e != nil || c != nil {
			t.Fatalf("captured-height safe endpoint misclassified: %+v %v", c, e)
		}
	}
	c, e := s.harmfulLiquid(ctx, 533, Point3D{3050.3475, -3244.4171, 293.3652})
	if e != nil || c == nil || c.Liquid.Level <= c.Liquid.Ground {
		t.Fatalf("native crossing footprint not detected: %+v %v", c, e)
	}
	if out := os.Getenv("SLIME_AUDIT"); out != "" {
		b, e := json.MarshalIndent(map[string]any{"source": "offline installed geometry regression, not native acceptance", "from": from, "to": to, "raw_mesh_complete": true, "blocked": p.Collision, "observed_crossing": c, "verified_dry_detour": false}, "", "  ")
		if e != nil {
			t.Fatal(e)
		}
		if e = os.WriteFile(out, b, 0600); e != nil {
			t.Fatal(e)
		}
	}
}

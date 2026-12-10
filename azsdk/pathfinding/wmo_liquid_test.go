package pathfinding

import (
	"bytes"
	"context"
	"encoding/binary"
	"math"
	"os"
	"path/filepath"
	"testing"
)

func liquidBytes(w, h, entry uint32, heights []float32, flags []byte) []byte {
	var b bytes.Buffer
	binary.Write(&b, binary.LittleEndian, []uint32{w, h})
	binary.Write(&b, binary.LittleEndian, [3]float32{})
	binary.Write(&b, binary.LittleEndian, entry)
	binary.Write(&b, binary.LittleEndian, heights)
	b.Write(flags)
	return b.Bytes()
}

func TestWMOLiquidLayoutAndNativeInterpolation(t *testing.T) {
	b := liquidBytes(1, 1, 20, []float32{0, 2, 4, 8}, []byte{0})
	l, err := readWMOLiquid(bytes.NewReader(b), uint32(len(b)))
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct{ x, y, want float32 }{{.75, .25, 3}, {.25, .75, 4}, {0, 0, 0}} {
		level, ok := l.level(Vector3{X: tc.x * liquidTileSize, Y: tc.y * liquidTileSize})
		if !ok || math.Abs(float64(level-tc.want)) > .00001 {
			t.Fatalf("triangle %v: level=%v known=%v", tc, level, ok)
		}
	}
	for _, p := range []Vector3{{X: -.001}, {Y: -.001}, {X: liquidTileSize}, {Y: liquidTileSize}} {
		if _, ok := l.level(p); ok {
			t.Fatal("outside tile accepted", p)
		}
	}
	l.flags[0] = 0x2f
	if _, ok := l.level(Vector3{}); ok {
		t.Fatal("disabled tile accepted")
	}
	l.flags[0] = 8
	if _, ok := l.level(Vector3{}); !ok {
		t.Fatal("enabled native tile flag 8 rejected")
	}
	b = liquidBytes(0, 0, 1, []float32{7}, nil)
	l, err = readWMOLiquid(bytes.NewReader(b), uint32(len(b)))
	if level, ok := l.level(Vector3{X: 50}); err != nil || !ok || level != 7 {
		t.Fatalf("constant native liquid: %v %v %v", level, ok, err)
	}
}

func TestWMOLiquidMalformedInputIsExplicit(t *testing.T) {
	valid := liquidBytes(1, 1, 20, []float32{1, 1, 1, 1}, []byte{0})
	for _, tc := range []struct {
		name string
		body []byte
		size uint32
	}{
		{"short chunk", valid, 20}, {"truncated", valid[:len(valid)-1], uint32(len(valid))},
		{"wrong dimensions", liquidBytes(math.MaxUint32, math.MaxUint32, 20, []float32{1}, nil), 28},
		{"NaN height", liquidBytes(0, 0, 20, []float32{float32(math.NaN())}, nil), 28},
		{"extra bytes", append(valid, 0), uint32(len(valid) + 1)},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := readWMOLiquid(bytes.NewReader(tc.body), tc.size); err == nil {
				t.Fatal("bad LIQU accepted")
			}
		})
	}
}

func liquidFixture(t *testing.T, platform bool) (*PathFindingService, *StaticMapTree) {
	vs := []Vector3{{-20, -20, 0}, {20, -20, 0}, {20, 20, 0}, {-20, 20, 0}}
	tris := []MeshTriangle{{0, 1, 2}, {0, 2, 3}}
	if platform {
		vs = append(vs, Vector3{-20, -20, 3}, Vector3{20, -20, 3}, Vector3{20, 20, 3}, Vector3{-20, 20, 3})
		tris = append(tris, MeshTriangle{4, 5, 6}, MeshTriangle{4, 6, 7})
	}
	vm, tree := collisionFixture(t, vs, tris)
	l := &wmoLiquid{w: 10, h: 10, corner: Vector3{-20, -20, 0}, entry: 20, heights: make([]float32, 121), flags: make([]byte, 100)}
	for i := range l.heights {
		l.heights[i] = 1.5
	}
	tree.modelCache["fixture"].model.groupModels[0].liquid = l
	tree.modelCache["fixture"].model.groupModels[0].bounds = tree.modelCache["fixture"].model.groupModels[0].vbounds
	s := &PathFindingService{vmapMgr: vm, liquidTypes: map[uint32]liquidType{20: {kind: 3}}}
	s.liquidOnce.Do(func() {})
	return s, tree
}

func TestWMOLiquidContactPreservesDryPlatformsAndBenignWater(t *testing.T) {
	s, tree := liquidFixture(t, true)
	if c, err := s.harmfulLiquid(context.Background(), 0, Point3D{Z: 3.02}); err != nil || c != nil {
		t.Fatalf("liquid below platform blocked it: %+v %v", c, err)
	}
	c, err := s.harmfulLiquid(context.Background(), 0, Point3D{Z: .02})
	if err != nil || c == nil || c.Reason != "hazardous_liquid" || c.Liquid.Entry != 20 || c.Liquid.Kind != 3 {
		t.Fatalf("shallow slime missed: %+v %v", c, err)
	}
	for _, tc := range []struct {
		name        string
		kind, spell uint32
		blocked     bool
	}{{"water", 0, 0, false}, {"ocean", 1, 0, false}, {"magma", 2, 0, true}, {"slime", 3, 0, true}, {"spell-bearing water", 0, 37025, true}} {
		t.Run(tc.name, func(t *testing.T) {
			s.liquidTypes[20] = liquidType{tc.kind, tc.spell}
			c, err := s.harmfulLiquid(context.Background(), 0, Point3D{Z: .02})
			if err != nil || (c != nil) != tc.blocked {
				t.Fatalf("kind classification: %+v %v", c, err)
			}
		})
	}
	s.liquidTypes = map[uint32]liquidType{}
	if _, err := s.harmfulLiquid(context.Background(), 0, Point3D{Z: .02}); err == nil {
		t.Fatal("unknown liquid type treated as harmless")
	}
	delete(tree.modelCache, "fixture")
	if _, err := s.harmfulLiquid(context.Background(), 0, Point3D{Z: .02}); err == nil {
		t.Fatal("missing model treated as dry")
	}
}

func TestWMOLiquidModelTransformAndCancellation(t *testing.T) {
	s, tree := liquidFixture(t, false)
	mi := tree.treeValues[0]
	mi.spawn.iPos = Vector3{100, 200, 5}
	mi.spawn.iScale = 2
	mi.spawn.iRot = Vector3{Y: 90}
	mi.initTransform()
	p := modelWorldPoint(mi, Vector3{X: 1, Y: 2, Z: .01})
	c, err := s.harmfulLiquid(context.Background(), 0, point(p))
	if err != nil || c == nil || math.Abs(float64(c.Liquid.Level-8)) > .001 || math.Abs(float64(c.Liquid.Ground-5)) > .001 {
		mp := modelPoint(mi, p)
		g := tree.modelCache["fixture"].model.groupModels[0]
		level, known := g.liquid.level(mp)
		t.Fatalf("rotated/scaled liquid: %+v %v world=%+v model=%+v liquid=%v/%v bounds=%+v", c, err, p, mp, level, known, g.bounds)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := s.harmfulLiquid(ctx, 0, point(p)); err == nil {
		t.Fatal("cancelled coverage treated as known")
	}
}

func TestLiquidDBCUsesRawKindAndSpellAndRejectsBadLayout(t *testing.T) {
	var b bytes.Buffer
	b.WriteString("WDBC")
	binary.Write(&b, binary.LittleEndian, []uint32{1, 45, 180, 1})
	row := make([]uint32, 45)
	row[0], row[3], row[5] = 21, 3, 28801
	binary.Write(&b, binary.LittleEndian, row)
	b.WriteByte(0)
	f := filepath.Join(t.TempDir(), "LiquidType.dbc")
	os.WriteFile(f, b.Bytes(), 0600)
	entries, err := readLiquidTypes(f)
	if err != nil || entries[21] != (liquidType{3, 28801}) {
		t.Fatalf("DBC mapping: %+v %v", entries, err)
	}
	os.WriteFile(f, b.Bytes()[:b.Len()-1], 0600)
	if _, err := readLiquidTypes(f); err == nil {
		t.Fatal("truncated DBC accepted")
	}
	data := append([]byte(nil), b.Bytes()...)
	copy(data[:4], "ABCD")
	os.WriteFile(f, data, 0600)
	if _, err := readLiquidTypes(f); err == nil {
		t.Fatal("wrong DBC magic accepted")
	}
}

func TestWMOLiquidPathChecksBetweenDryEndpoints(t *testing.T) {
	s, tree := liquidFixture(t, false)
	l := &wmoLiquid{w: 3, h: 1, corner: Vector3{-1.5 * liquidTileSize, -.5 * liquidTileSize, 0}, entry: 20, heights: make([]float32, 8), flags: []byte{15, 0, 15}}
	for i := range l.heights {
		l.heights[i] = 1.5
	}
	tree.modelCache["fixture"].model.groupModels[0].liquid = l
	points := []Point3D{{X: -10, Z: .02}, {X: 10, Z: .02}}
	for _, p := range points {
		if c, e := s.harmfulLiquid(context.Background(), 0, p); e != nil || c != nil {
			t.Fatalf("dry endpoint: %+v %v", c, e)
		}
	}
	c := s.harmfulLiquidPath(context.Background(), 0, points)
	if c == nil || c.State != "blocked" || c.Liquid == nil || c.Segment != 1 || math.Abs(float64(c.Position.X)) > float64(liquidTileSize) {
		t.Fatalf("unsampled intervening pool: %+v", c)
	}
	s.liquidTypes = map[uint32]liquidType{}
	c = s.harmfulLiquidPath(context.Background(), 0, points)
	if c == nil || c.State != "unknown" {
		t.Fatalf("unknown metadata authorized route: %+v", c)
	}
}

func TestWMOLiquidNativeShallowContact(t *testing.T) {
	s, tree := liquidFixture(t, false)
	g := &tree.modelCache["fixture"].model.groupModels[0]
	for i := range g.liquid.heights {
		g.liquid.heights[i] = .01
	}
	for _, tc := range []struct {
		name string
		z    float32
		wet  bool
	}{{"centimeter pool", .02, true}, {"above contact", .12, false}, {"below floor tolerance", -.08, false}} {
		t.Run(tc.name, func(t *testing.T) {
			c, e := s.harmfulLiquid(context.Background(), 0, Point3D{Z: tc.z})
			if e != nil || (c != nil) != tc.wet {
				t.Fatalf("native shallow-contact threshold: z=%v collision=%+v error=%v", tc.z, c, e)
			}
		})
	}
	g.Mesh = nil // height lookup scans triangle geometry directly
	if _, e := s.harmfulLiquid(context.Background(), 0, Point3D{Z: .02}); e == nil {
		t.Fatal("missing harmful-liquid support was published as finite evidence")
	}
}

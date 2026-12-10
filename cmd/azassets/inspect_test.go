package main

import (
	"encoding/binary"
	"os"
	"strings"
	"testing"

	"github.com/pthm/leeroy/azsdk/clientdata"
)

type inspectionSource map[string][]byte

func (s inspectionSource) Read(name string) ([]byte, error) {
	b, ok := s[strings.ToLower(strings.ReplaceAll(name, `\`, "/"))]
	if !ok {
		return nil, os.ErrNotExist
	}
	return b, nil
}

func TestMissingMinimapIsNotCountedAsExtracted(t *testing.T) {
	src := inspectionSource{"textures/minimap/md5translate.trs": []byte("Azeroth\\map31_49.blp\tabsent.blp\n")}
	n, err := clientdata.ExtractMinimap(src, 0, t.TempDir(), [][2]int{{49, 31}})
	if err != nil || n != 0 {
		t.Fatalf("a listed but missing minimap was counted: %d, %v", n, err)
	}
}

func inspectionChunk(tag string, b []byte) []byte {
	out := make([]byte, 8+len(b))
	for i := range 4 {
		out[i] = tag[3-i]
	}
	binary.LittleEndian.PutUint32(out[4:], uint32(len(b)))
	copy(out[8:], b)
	return out
}

func TestInspectionReportsMissingWMOGroupAndBadTexture(t *testing.T) {
	modf := make([]byte, 64)
	adt := inspectionChunk("MTEX", []byte("tileset/ground.blp\x00"))
	adt = append(adt, inspectionChunk("MWMO", []byte("world/building.wmo\x00"))...)
	adt = append(adt, inspectionChunk("MWID", make([]byte, 4))...)
	adt = append(adt, inspectionChunk("MODF", modf)...)
	mohd := make([]byte, 64)
	binary.LittleEndian.PutUint32(mohd[4:], 1)
	src := inspectionSource{
		"world/maps/azeroth/azeroth.wdt":       make([]byte, 24),
		"world/maps/azeroth/azeroth_31_49.adt": adt,
		"world/building.wmo":                   inspectionChunk("MOHD", mohd),
		"tileset/ground.blp":                   []byte("broken texture"),
	}
	r := inspectTerrain(src, 0, [][2]int{{49, 31}})
	if r.TerrainTiles != 1 || r.WMOPlacements != 1 || len(r.Problems) != 2 {
		t.Fatalf("missing dependencies were ignored: %+v", r)
	}
	if r.Problems["world/building_000.wmo"] == "" || r.Problems["tileset/ground.blp"] == "" {
		t.Fatalf("missing group and invalid texture must be reported: %v", r.Problems)
	}
}

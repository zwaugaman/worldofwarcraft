package main

import (
	"fmt"
	"strings"

	"github.com/pthm/leeroy/azsdk/clientdata"
)

// Inspect the staged dependency tree, not just successful HTTP responses. Model
// loaders tolerate absent groups and textures, which would otherwise leave holes
// in the rendered map without making an import fail.
type terrainInspection struct {
	TerrainTiles   int               `json:"terrain_tiles"`
	M2Placements   int               `json:"m2_placements"`
	WMOPlacements  int               `json:"wmo_placements"`
	Models         int               `json:"models"`
	ModelTriangles int               `json:"model_triangles"`
	Textures       int               `json:"textures"`
	ShadowChunks   int               `json:"baked_shadow_chunks"`
	WMOLiquidTiles int               `json:"wmo_liquid_tiles"`
	Problems       map[string]string `json:"problems"`
}

type checkedSource struct {
	clientdata.Source
	problems map[string]string
}

func inspectionKey(name string) string {
	return strings.ToLower(strings.ReplaceAll(name, `\`, "/"))
}

func (s checkedSource) Read(name string) ([]byte, error) {
	b, err := s.Source.Read(name)
	if err != nil {
		s.problems[inspectionKey(name)] = err.Error()
	}
	return b, err
}

func inspectTerrain(src clientdata.Source, mapID int, squares [][2]int) *terrainInspection {
	r := &terrainInspection{Problems: map[string]string{}}
	s := checkedSource{src, r.Problems}
	dir := clientdata.Maps[mapID]
	wdt, _ := s.Read(fmt.Sprintf(`World\Maps\%s\%s.wdt`, dir, dir))
	big := len(wdt) >= 24 && (uint32(wdt[20])|uint32(wdt[21])<<8)&0x84 != 0
	seen := map[string]bool{}
	texture := func(name string) {
		key := inspectionKey(name)
		if name == "" || seen[key] {
			return
		}
		seen[key] = true
		if b, err := s.Read(name); err == nil {
			if _, err = clientdata.DecodeBLP(b); err != nil {
				r.Problems[key] = err.Error()
			} else {
				r.Textures++
			}
		}
	}
	var model func(string, bool)
	model = func(name string, wmo bool) {
		key := inspectionKey(name)
		if !wmo {
			for _, ext := range []string{".mdx", ".mdl"} {
				key = strings.TrimSuffix(key, ext)
			}
			if !strings.HasSuffix(key, ".m2") {
				key += ".m2"
			}
		}
		if seen[key] {
			return
		}
		seen[key] = true
		var m *clientdata.Model
		var err error
		if wmo {
			m, err = clientdata.LoadWMO(s, name)
		} else {
			m, err = clientdata.LoadM2(s, name)
		}
		if err != nil {
			r.Problems[key] = err.Error()
			return
		}
		r.Models++
		r.ModelTriangles += len(m.Tris)
		for _, mt := range m.Materials {
			texture(mt.Texture)
		}
		for _, d := range m.Doodads {
			model(d.Name, false)
		}
		for _, l := range m.Liquids {
			for _, ty := range l.Tiles {
				if ty >= 0 {
					r.WMOLiquidTiles++
				}
			}
		}
	}
	placements := map[[2]uint32]bool{}
	for _, square := range squares {
		name := fmt.Sprintf(`World\Maps\%s\%s_%d_%d.adt`, dir, dir, square[1], square[0])
		b, err := s.Read(name)
		if err != nil {
			continue
		}
		a, err := clientdata.ParseADT(b, big)
		if err != nil {
			r.Problems[inspectionKey(name)] = err.Error()
			continue
		}
		r.TerrainTiles++
		for _, ch := range a.Chunks {
			if len(ch.Shadow) == 512 {
				r.ShadowChunks++
			}
		}
		for _, name := range a.Textures {
			texture(name)
		}
		for kind, list := range [2][]clientdata.Placement{a.Models, a.WMOs} {
			for _, p := range list {
				key := [2]uint32{uint32(kind), p.UniqueID}
				if placements[key] {
					continue
				}
				placements[key] = true
				if kind == 0 {
					r.M2Placements++
				} else {
					r.WMOPlacements++
				}
				model(p.Name, kind == 1)
			}
		}
	}
	return r
}

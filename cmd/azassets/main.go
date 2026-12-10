// azassets imports only map data from a pinned, extracted 3.3.5a asset mirror.
// The index maps lowercase client paths to their original case-sensitive paths.
// No game executable, installer, script or library is downloaded or executed.
package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/pthm/leeroy/azsdk/clientdata"
	"github.com/pthm/leeroy/azsdk/textfile"
)

type download struct {
	Path   string `json:"path"`
	Bytes  int    `json:"bytes"`
	SHA256 string `json:"sha256"`
}

type remoteSource struct {
	base, cache string
	paths       map[string]string
	client      *http.Client
	mu          sync.Mutex
	locks       map[string]*sync.Mutex
	files       map[string]download
	failures    map[string]string
	requests    int
}

func assetKey(name string) (string, error) {
	key := strings.ToLower(strings.ReplaceAll(name, `\`, "/"))
	if key == "" || strings.ContainsAny(key, ":\x00") || strings.HasPrefix(key, "/") {
		return "", errors.New("invalid asset path")
	}
	for _, part := range strings.Split(key, "/") {
		if part == ".." || part == "." || part == "" {
			return "", errors.New("invalid asset path")
		}
	}
	if !slices.Contains([]string{".adt", ".wdt", ".blp", ".wmo", ".m2", ".mdx", ".skin", ".trs"}, filepath.Ext(key)) {
		return "", errors.New("not a map asset")
	}
	return key, nil
}

func (s *remoteSource) Read(name string) ([]byte, error) {
	key, err := assetKey(name)
	if err != nil {
		return nil, err
	}
	path, ok := s.paths[key]
	if !ok {
		return nil, os.ErrNotExist
	}
	if checked, err := assetKey(path); err != nil || checked != key {
		return nil, errors.New("invalid index path")
	}
	s.mu.Lock()
	lock := s.locks[key]
	if lock == nil {
		lock = &sync.Mutex{}
		s.locks[key] = lock
	}
	s.mu.Unlock()
	lock.Lock()
	defer lock.Unlock()
	file := filepath.Join(s.cache, filepath.FromSlash(key))
	if b, err := os.ReadFile(file); err == nil {
		s.note(key, b)
		return b, nil
	}
	s.mu.Lock()
	failed, was := s.failures[key]
	s.mu.Unlock()
	if was {
		return nil, errors.New(failed)
	}
	parts := strings.Split(path, "/")
	for i := range parts {
		parts[i] = url.PathEscape(parts[i])
	}
	address := s.base + "/" + strings.Join(parts, "/")
	var b []byte
	for attempt := 0; attempt < 3; attempt++ {
		b, err = s.fetch(address)
		if err == nil {
			break
		}
		if errors.Is(err, os.ErrNotExist) {
			break
		}
		time.Sleep(time.Duration(attempt+1) * 500 * time.Millisecond)
	}
	if err != nil {
		s.mu.Lock()
		s.failures[key] = err.Error()
		s.mu.Unlock()
		return nil, err
	}
	if err = os.MkdirAll(filepath.Dir(file), 0o755); err != nil {
		return nil, err
	}
	f, err := os.CreateTemp(filepath.Dir(file), ".asset-*")
	if err != nil {
		return nil, err
	}
	tmp := f.Name()
	defer os.Remove(tmp)
	_, err = f.Write(b)
	closeErr := f.Close()
	if err != nil {
		return nil, err
	}
	if closeErr != nil {
		return nil, closeErr
	}
	if err = os.Rename(tmp, file); err != nil {
		return nil, err
	}
	s.note(key, b)
	return b, nil
}

func (s *remoteSource) fetch(address string) ([]byte, error) {
	r, err := s.client.Get(address)
	if err != nil {
		return nil, err
	}
	defer r.Body.Close()
	if r.StatusCode == 404 {
		return nil, os.ErrNotExist
	}
	if r.StatusCode != 200 {
		return nil, fmt.Errorf("asset HTTP %d", r.StatusCode)
	}
	const maxBytes = 32 << 20
	b, err := io.ReadAll(io.LimitReader(r.Body, maxBytes+1))
	if err != nil {
		return nil, err
	}
	if len(b) > maxBytes || len(b) == 0 {
		return nil, errors.New("invalid asset size")
	}
	if strings.HasPrefix(string(b[:min(len(b), 80)]), "version https://git-lfs.github.com/spec") {
		return nil, errors.New("asset is an unresolved Git LFS pointer")
	}
	return b, nil
}

func (s *remoteSource) note(key string, b []byte) {
	sum := sha256.Sum256(b)
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, seen := s.files[key]; !seen {
		s.files[key] = download{key, len(b), hex.EncodeToString(sum[:])}
		s.requests++
		if s.requests%50 == 0 {
			log.Printf("cached map assets: %d (latest %s)", s.requests, key)
		}
	}
}

func region(value string) ([][2]int, error) {
	parts := strings.Split(value, ",")
	if len(parts) != 2 {
		return nil, errors.New("-region expects gx0:gx1,gy0:gy1")
	}
	var bounds [4]int
	for i, part := range parts {
		limits := strings.Split(part, ":")
		if len(limits) != 2 {
			return nil, errors.New("invalid region")
		}
		for j, v := range limits {
			n, err := strconv.Atoi(v)
			if err != nil || n < 0 || n > 63 {
				return nil, errors.New("region grids must be 0..63")
			}
			bounds[i*2+j] = n
		}
	}
	if bounds[0] > bounds[1] || bounds[2] > bounds[3] {
		return nil, errors.New("reversed region")
	}
	var out [][2]int
	for x := bounds[0]; x <= bounds[1]; x++ {
		for y := bounds[2]; y <= bounds[3]; y++ {
			out = append(out, [2]int{x, y})
		}
	}
	return out, nil
}

func main() {
	base := flag.String("source", "", "immutable HTTPS asset mirror root, including its commit ID")
	index := flag.String("index", "", "JSON lowercase client path -> original relative path")
	cache := flag.String("cache", "var/local/map-assets/client", "download cache")
	out := flag.String("out", "var/local/map-assets/prepared", "staging data directory")
	mapID := flag.Int("map", 0, "continent map ID")
	box := flag.String("region", "47:50,30:33", "server grid range gx0:gx1,gy0:gy1")
	miniOnly := flag.Bool("minimap-only", false, "only prepare minimap images")
	flag.Parse()
	u, err := url.Parse(*base)
	if err != nil || u.Scheme != "https" || u.Host == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		log.Fatal("-source must be an HTTPS mirror root")
	}
	if _, ok := clientdata.Maps[*mapID]; !ok {
		log.Fatal("unsupported map")
	}
	squares, err := region(*box)
	if err != nil {
		log.Fatal(err)
	}
	s := &remoteSource{base: strings.TrimRight(*base, "/"), cache: *cache, client: &http.Client{Timeout: 40 * time.Second}, locks: map[string]*sync.Mutex{}, files: map[string]download{}, failures: map[string]string{}}
	if err = textfile.ReadJSON(*index, &s.paths); err != nil {
		log.Fatal(err)
	}
	started := time.Now()
	n, err := clientdata.ExtractMinimap(s, *mapID, filepath.Join(*out, "minimap"), squares)
	if err != nil {
		log.Fatal(err)
	}
	log.Printf("prepared %d minimap tiles for %d grids", n, len(squares))
	if n == 0 {
		log.Fatal("no minimap images found in the requested region")
	}
	var files int
	var size int64
	var inspection *terrainInspection
	if !*miniOnly {
		files, size, err = clientdata.ExtractTerrain(s, *mapID, filepath.Join(*out, "client"), squares)
		if err != nil {
			log.Fatal(err)
		}
		log.Printf("prepared %d terrain/model/texture files (%d MB)", files, size>>20)
		roads, err := clientdata.Roads(clientdata.Dir(filepath.Join(*out, "client")), *mapID, filepath.Join(*out, "roads"))
		if err != nil {
			log.Fatal(err)
		}
		log.Printf("prepared road rasters for %d grids", roads)
		// Only indexed ADTs are expected: ocean/outside-map squares can have no terrain.
		var expected [][2]int
		dir := strings.ToLower(clientdata.Maps[*mapID])
		for _, square := range squares {
			key := fmt.Sprintf("world/maps/%s/%s_%d_%d.adt", dir, dir, square[1], square[0])
			if _, ok := s.paths[key]; ok {
				expected = append(expected, square)
			}
		}
		log.Printf("validating %d staged terrain tiles and their model/texture dependencies", len(expected))
		inspection = inspectTerrain(clientdata.Dir(filepath.Join(*out, "client")), *mapID, expected)
		log.Printf("validated %d terrain tiles, %d models, %d textures; %d problems", inspection.TerrainTiles, inspection.Models, inspection.Textures, len(inspection.Problems))
	}
	report := map[string]any{"source": s.base, "map": *mapID, "region": *box, "minimap_tiles": n, "terrain_files": files, "terrain_bytes": size, "inspection": inspection, "assets": s.files, "failures": s.failures, "elapsed_seconds": time.Since(started).Seconds()}
	b, _ := json.MarshalIndent(report, "", "  ")
	if err = os.WriteFile(filepath.Join(*out, "asset-manifest.json"), b, 0o644); err != nil {
		log.Fatal(err)
	}
	log.Printf("complete in %s; asset provenance and SHA-256 hashes in %s", time.Since(started).Round(time.Second), filepath.Join(*out, "asset-manifest.json"))
	if len(s.failures) > 0 {
		log.Fatalf("%d indexed assets could not be fetched; see the manifest", len(s.failures))
	}
	if inspection != nil && len(inspection.Problems) > 0 {
		log.Fatal("staged map assets are incomplete or invalid; see inspection.problems in the manifest")
	}
}

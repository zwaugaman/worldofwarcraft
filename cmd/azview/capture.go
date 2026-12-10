package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"image/png"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"
)

const capturePrefix = "leeroy-headless-"
const captureSource = "leeroy-headless-map-v1"
const autoCaptureLimit = 24

type captureMetadata struct {
	Source      string       `json:"source"`
	Name        string       `json:"name"`
	URL         string       `json:"url"`
	MetadataURL string       `json:"metadata_url"`
	Created     int64        `json:"created"`
	Automatic   bool         `json:"automatic"`
	Width       int          `json:"width"`
	Height      int          `json:"height"`
	Foliage     float64      `json:"foliage"`
	Scene       captureScene `json:"scene"`
}

type captureAuto struct {
	Enabled  bool        `json:"enabled"`
	Interval int         `json:"interval"`
	Settings captureSpec `json:"settings"`
	Revision *int        `json:"revision,omitempty"`
	Session  string      `json:"session,omitempty"`
}

type captureService struct {
	c                *commandCenter
	gate             chan struct{}
	mu               sync.Mutex
	auto             captureAuto
	cancel           context.CancelFunc
	generation       int
	latest           *captureMetadata
	lastError        string
	active           *captureJob
	cancelActive     context.CancelFunc
	nextJob          uint64
	waitingForChange bool
	skippedUnchanged uint64
	lastChecked      int64
	session          string
	version          uint64
	// Tests can supply a deterministic producer without loading world data.
	produce func(context.Context, captureSpec, bool) (*captureMetadata, error)
}

func newCaptureService(c *commandCenter) *captureService {
	x := &captureService{c: c, gate: make(chan struct{}, 1), auto: captureAuto{Interval: 30}, session: rand.Text()}
	x.produce = x.capture
	c.v.HandleFunc("GET /api/captures", x.status)
	c.v.HandleFunc("POST /api/captures", x.create)
	c.v.HandleFunc("POST /api/captures/auto", x.configure)
	c.v.HandleFunc("POST /api/captures/stop", x.stop)
	c.v.HandleFunc("GET /api/captures/latest.png", x.latestImage)
	c.v.HandleFunc("GET /api/captures/metadata/{name}", x.metadata)
	return x
}

var errCaptureBusy = errors.New("another map snapshot is rendering; try again when it finishes")

func (x *captureService) capture(ctx context.Context, in captureSpec, automatic bool) (*captureMetadata, error) {
	ctx, id, finish, err := x.beginCapture(ctx)
	if err != nil {
		return nil, err
	}
	defer finish()
	if x.c.shotsDir == "" {
		return nil, errors.New("configure --screenshots <folder> to save headless map snapshots")
	}
	if err := in.validate(); err != nil {
		return nil, err
	}
	scene, err := x.c.captureScene(in)
	if err != nil {
		return nil, err
	}
	img, err := x.c.renderCapture(ctx, in, &scene, func(done, total int) { x.captureProgress(ctx, id, "rendering", done, total) })
	if err != nil {
		return nil, err
	}
	var b bytes.Buffer
	x.captureProgress(ctx, id, "encoding", 0, -1)
	encoder := png.Encoder{CompressionLevel: png.BestSpeed}
	if err = encoder.Encode(&b, img); err != nil {
		return nil, err
	}
	if err = ctx.Err(); err != nil {
		return nil, err
	}
	stamp := time.Now().UTC()
	name := capturePrefix + stamp.Format("20060102-150405.000") + "-" + rand.Text()[:8] + ".png"
	m := &captureMetadata{Source: captureSource, Name: name, URL: "/api/screenshots/file/" + name, MetadataURL: "/api/captures/metadata/" + name, Created: stamp.UnixMilli(), Automatic: automatic, Width: in.Width, Height: in.Height, Foliage: *in.Foliage, Scene: scene}
	meta, err := json.MarshalIndent(m, "", "  ")
	if err != nil {
		return nil, err
	}
	if err = os.MkdirAll(x.c.shotsDir, 0o755); err != nil {
		return nil, err
	}
	// Publish the image last, so polling never observes a partially written PNG.
	path := filepath.Join(x.c.shotsDir, name)
	x.captureProgress(ctx, id, "saving", 0, -1)
	metaTemp, err := prepareCaptureFile(path+".json", meta)
	if err != nil {
		return nil, err
	}
	defer os.Remove(metaTemp)
	imageTemp, err := prepareCaptureFile(path, b.Bytes())
	if err != nil {
		return nil, err
	}
	defer os.Remove(imageTemp)
	// Stop and publication share this short commit lock. Once Stop replies,
	// an older job cannot publish a new image or replace the latest pointer.
	err = x.commitCapture(ctx, m, path, imageTemp, metaTemp)
	if err != nil {
		return nil, err
	}
	if automatic {
		x.pruneAuto()
	}
	return m, nil
}

func (x *captureService) commitCapture(ctx context.Context, m *captureMetadata, path, imageTemp, metaTemp string) error {
	x.mu.Lock()
	defer x.mu.Unlock()
	if err := ctx.Err(); err != nil {
		return err
	}
	if err := os.Rename(metaTemp, path+".json"); err != nil {
		return err
	}
	if err := os.Rename(imageTemp, path); err != nil {
		_ = os.Remove(path + ".json")
		return err
	}
	x.latest = m
	x.lastError = ""
	x.version++
	return nil
}

func prepareCaptureFile(path string, b []byte) (string, error) {
	f, err := os.CreateTemp(filepath.Dir(path), ".capture-*")
	if err != nil {
		return "", err
	}
	tmp := f.Name()
	_, err = f.Write(b)
	closeErr := f.Close()
	if err != nil {
		_ = os.Remove(tmp)
		return "", err
	}
	if closeErr != nil {
		_ = os.Remove(tmp)
		return "", closeErr
	}
	return tmp, nil
}

func readCaptureMetadata(root, name string) *captureMetadata {
	if !strings.HasPrefix(name, capturePrefix) || !strings.HasSuffix(name, ".png") || filepath.Base(name) != name || strings.ContainsAny(name, `/\:`) {
		return nil
	}
	path := filepath.Join(root, name+".json")
	st, err := os.Lstat(path)
	if err != nil || !st.Mode().IsRegular() || st.Size() > 128<<10 {
		return nil
	}
	f, err := os.Open(path)
	if err != nil {
		return nil
	}
	defer f.Close()
	var m captureMetadata
	if json.NewDecoder(io.LimitReader(f, 128<<10)).Decode(&m) != nil || m.Source != captureSource || m.Name != name {
		return nil
	}
	// Links are derived locally rather than trusted from an editable sidecar.
	m.URL = "/api/screenshots/file/" + name
	m.MetadataURL = "/api/captures/metadata/" + name
	return &m
}

func (x *captureService) existingCaptures() []captureMetadata {
	var out []captureMetadata
	if x.c.shotsDir == "" {
		return out
	}
	files, _ := filepath.Glob(filepath.Join(x.c.shotsDir, capturePrefix+"*.png.json"))
	for _, p := range files {
		name := strings.TrimSuffix(filepath.Base(p), ".json")
		if m := readCaptureMetadata(x.c.shotsDir, name); m != nil {
			if st, err := os.Lstat(filepath.Join(x.c.shotsDir, name)); err == nil && st.Mode().IsRegular() {
				out = append(out, *m)
			}
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Created > out[j].Created })
	return out
}

func (x *captureService) pruneAuto() {
	n := 0
	for _, m := range x.existingCaptures() {
		if !m.Automatic {
			continue
		}
		n++
		if n <= autoCaptureLimit {
			continue
		}
		// Only our own published automatic snapshots are disposable. Manual map
		// captures and every external/native-client image are preserved.
		p := filepath.Join(x.c.shotsDir, m.Name)
		if os.Remove(p) == nil {
			_ = os.Remove(p + ".json")
		}
	}
}

func (x *captureService) restoreLatest() {
	x.mu.Lock()
	have := x.latest != nil
	x.mu.Unlock()
	if have {
		return
	}
	files := x.existingCaptures()
	if len(files) == 0 {
		return
	}
	x.mu.Lock()
	if x.latest == nil {
		x.latest = &files[0]
		x.version++
	}
	x.mu.Unlock()
}

func (x *captureService) status(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	x.restoreLatest()
	x.mu.Lock()
	var active *captureJob
	if x.active != nil {
		copy := *x.active
		active = &copy
	}
	data := map[string]any{"enabled": x.c.shotsDir != "", "busy": len(x.gate) > 0, "auto": x.auto, "latest": x.latest, "error": x.lastError, "active": active, "revision": x.generation, "version": x.version, "session": x.session, "waiting_for_change": x.waitingForChange, "skipped_unchanged": x.skippedUnchanged, "last_checked": x.lastChecked}
	x.mu.Unlock()
	writeJSON(w, data)
}

func decodeCaptureRequest(w http.ResponseWriter, r *http.Request, out any) bool {
	if !commandRequestAllowed(r) {
		http.Error(w, "local same-origin JSON capture required", 403)
		return false
	}
	d := json.NewDecoder(http.MaxBytesReader(w, r.Body, 16<<10))
	d.DisallowUnknownFields()
	if err := d.Decode(out); err != nil {
		http.Error(w, "invalid capture settings: "+err.Error(), 400)
		return false
	}
	if d.Decode(new(any)) != io.EOF {
		http.Error(w, "expected one capture request", 400)
		return false
	}
	return true
}

func (x *captureService) create(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	var in captureSpec
	if !decodeCaptureRequest(w, r, &in) {
		return
	}
	if err := in.validate(); err != nil {
		http.Error(w, err.Error(), 400)
		return
	}
	if _, err := x.c.captureScene(in); err != nil {
		http.Error(w, err.Error(), 400)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 90*time.Second)
	defer cancel()
	m, err := x.produce(ctx, in, false)
	if err != nil {
		code := 500
		if errors.Is(err, errCaptureBusy) {
			code = 409
		}
		if errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) {
			code = 408
		}
		http.Error(w, err.Error(), code)
		return
	}
	writeJSON(w, m)
}

func (x *captureService) configure(w http.ResponseWriter, r *http.Request) {
	var in captureAuto
	if !decodeCaptureRequest(w, r, &in) {
		return
	}
	if in.Interval == 0 {
		in.Interval = 30
	}
	if in.Enabled {
		if x.c.shotsDir == "" {
			http.Error(w, "no screenshot folder configured", 400)
			return
		}
		if in.Interval < 15 || in.Interval > 300 {
			http.Error(w, "automatic capture interval must be 15–300 seconds", 400)
			return
		}
		if err := in.Settings.validate(); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		in.Settings.T = 0 // always the newest recorded state, even while the UI replays
		if _, err := x.c.captureScene(in.Settings); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
	}
	if err := x.setAuto(in); err != nil {
		http.Error(w, err.Error(), http.StatusConflict)
		return
	}
	x.status(w, r)
}

func (x *captureService) setAuto(in captureAuto) error {
	x.mu.Lock()
	if in.Revision != nil && *in.Revision != x.generation || in.Session != "" && in.Session != x.session {
		x.mu.Unlock()
		return errCaptureSettingsChanged
	}
	in.Revision = nil
	in.Session = ""
	if x.cancel != nil {
		x.cancel()
		x.cancel = nil
	}
	x.generation++
	x.version++
	generation := x.generation
	x.auto = in
	x.lastError = ""
	x.waitingForChange = false
	x.skippedUnchanged = 0
	x.lastChecked = 0
	if !in.Enabled {
		x.mu.Unlock()
		return nil
	}
	ctx, cancel := context.WithCancel(context.Background())
	x.cancel = cancel
	x.mu.Unlock()
	go func() {
		var previous autoCaptureFingerprint
		for {
			if ctx.Err() != nil {
				return
			}
			job, done := context.WithTimeout(ctx, 90*time.Second)
			created, err := x.captureIfChanged(job, in.Settings, &previous)
			done()
			if ctx.Err() != nil {
				return
			}
			x.mu.Lock()
			if generation == x.generation {
				x.version++
				x.lastChecked = time.Now().UnixMilli()
				x.waitingForChange = err == nil && !created
				if x.waitingForChange {
					x.skippedUnchanged++
				}
				if err != nil && !errors.Is(err, errCaptureBusy) {
					x.lastError = err.Error()
				}
				if err == nil {
					x.lastError = ""
				}
			}
			x.mu.Unlock()
			timer := time.NewTimer(time.Duration(in.Interval) * time.Second)
			select {
			case <-ctx.Done():
				timer.Stop()
				return
			case <-timer.C:
			}
		}
	}()
	return nil
}

func (x *captureService) close() {
	x.stopCaptures()
}

func (x *captureService) latestImage(w http.ResponseWriter, r *http.Request) {
	x.restoreLatest()
	x.mu.Lock()
	m := x.latest
	x.mu.Unlock()
	if m == nil {
		http.Error(w, "no headless map snapshot has been saved", 404)
		return
	}
	r.SetPathValue("name", m.Name)
	x.c.screenshot(w, r)
}

func (x *captureService) metadata(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("name")
	if _, err := x.c.screenshotPath(name); err != nil {
		http.NotFound(w, r)
		return
	}
	m := readCaptureMetadata(x.c.shotsDir, name)
	if m == nil {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Disposition", fmt.Sprintf("attachment; filename=%q", name+".json"))
	writeJSON(w, m)
}

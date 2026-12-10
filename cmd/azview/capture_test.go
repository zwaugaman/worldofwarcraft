package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"image"
	"image/color"
	"image/png"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func captureTestServer(t *testing.T) (*server, *commandCenter) {
	t.Helper()
	s := storeOf(t, `{"char":"Testmage","t":1000,"type":"login","data":{"class":"mage"}}
{"char":"Testmage","t":1000,"type":"state","data":{"map":9999,"x":0,"y":0,"alive":true,"health":{"current":50,"max":100}}}`)
	v, c := commandTestServer(t, s)
	c.shotsDir = t.TempDir()
	t.Cleanup(c.captures.close)
	v.tiles = map[string][]byte{}
	for _, tile := range []struct {
		gx, gy int
		ink    color.RGBA
	}{{31, 31, color.RGBA{180, 40, 40, 255}}, {31, 32, color.RGBA{40, 180, 40, 255}}, {32, 31, color.RGBA{40, 40, 180, 255}}, {32, 32, color.RGBA{180, 180, 40, 255}}} {
		img := image.NewRGBA(image.Rect(0, 0, 16, 16))
		for y := 0; y < 16; y++ {
			for x := 0; x < 16; x++ {
				img.SetRGBA(x, y, tile.ink)
			}
		}
		var b bytes.Buffer
		if err := png.Encode(&b, img); err != nil {
			t.Fatal(err)
		}
		v.tiles[fmt.Sprintf("9999/%d/%d", tile.gx, tile.gy)] = b.Bytes()
	}
	return v, c
}

func capturePOST(v *server, path, body string) *httptest.ResponseRecorder {
	r := httptest.NewRequest("POST", "http://127.0.0.1:8800"+path, strings.NewReader(body))
	r.RemoteAddr = "127.0.0.1:12345"
	r.Header.Set("Origin", "http://127.0.0.1:8800")
	r.Header.Set("Content-Type", "application/json")
	r.Header.Set("X-Leeroy-Command", "1")
	w := httptest.NewRecorder()
	v.ServeHTTP(w, r)
	return w
}

func TestHeadlessCapturePublishesImageMetadataAndThumbnail(t *testing.T) {
	v, c := captureTestServer(t)
	c.viewerURL = "http://127.0.0.1:8801"
	w := capturePOST(v, "/api/captures", `{"width":640,"height":360,"view":{"map":9999,"x":0,"y":0,"span":200},"foliage":0}`)
	if w.Code != 200 {
		t.Fatalf("capture failed: %d %s", w.Code, w.Body.String())
	}
	var meta captureMetadata
	if err := json.Unmarshal(w.Body.Bytes(), &meta); err != nil {
		t.Fatal(err)
	}
	if meta.Source != captureSource || meta.Automatic || meta.Scene.T != 1000 || len(meta.Scene.Players) != 1 {
		t.Fatalf("wrong provenance: %+v", meta)
	}
	if meta.Scene.Origin.Viewer != c.viewerURL {
		t.Fatal("capture lost its viewer identity")
	}
	f, err := os.Open(filepath.Join(c.shotsDir, meta.Name))
	if err != nil {
		t.Fatal(err)
	}
	img, err := png.Decode(f)
	f.Close()
	if err != nil {
		t.Fatal(err)
	}
	if img.Bounds() != image.Rect(0, 0, 640, 360) {
		t.Fatal(img.Bounds())
	}
	// North remains up and west left across both grid boundaries. This catches
	// swapped axes, transform offsets and clipping errors in offscreen stitching.
	for _, p := range []struct {
		x, y int
		rgb  color.RGBA
	}{{100, 70, color.RGBA{180, 40, 40, 255}}, {540, 70, color.RGBA{40, 180, 40, 255}}, {100, 270, color.RGBA{40, 40, 180, 255}}, {540, 270, color.RGBA{180, 180, 40, 255}}} {
		if got := color.RGBAModel.Convert(img.At(p.x, p.y)).(color.RGBA); got != p.rgb {
			t.Fatalf("wrong map quadrant %d,%d: %v", p.x, p.y, got)
		}
	}
	for _, path := range []string{"/api/captures/latest.png", meta.MetadataURL, "/api/screenshots/thumb/" + meta.Name, "/api/screenshots"} {
		r := httptest.NewRecorder()
		v.ServeHTTP(r, httptest.NewRequest("GET", path, nil))
		if r.Code != 200 {
			t.Fatalf("%s: %d %s", path, r.Code, r.Body.String())
		}
		if path == "/api/screenshots" && (!strings.Contains(r.Body.String(), `"kind":"headless-map"`) || !strings.Contains(r.Body.String(), `"recorded_t":1000`)) {
			t.Fatal("capture missing from gallery", r.Body.String())
		}
		if strings.Contains(path, "/thumb/") {
			cfg, _, err := image.DecodeConfig(bytes.NewReader(r.Body.Bytes()))
			if err != nil || cfg.Width != 240 || cfg.Height != 135 {
				t.Fatalf("thumbnail: %+v %v", cfg, err)
			}
		}
	}
}

func TestCaptureIdentityIsScopedToItsSourceScene(t *testing.T) {
	_, a := captureTestServer(t)
	_, b := captureTestServer(t)
	a.viewerURL = "http://127.0.0.1:19081"
	a.rpcURL = "http://127.0.0.1:19080/rpc"
	b.viewerURL = "http://127.0.0.1:19085"
	b.rpcURL = "http://127.0.0.1:19084/rpc"
	in := captureSpec{Width: 640, Height: 360}
	first, err := a.captureScene(in)
	if err != nil {
		t.Fatal(err)
	}
	second, err := b.captureScene(in)
	if err != nil {
		t.Fatal(err)
	}
	if first.Players[0].Name != second.Players[0].Name || first.Origin.Viewer == second.Origin.Viewer || first.Origin.SDK == second.Origin.SDK {
		t.Fatal("independent scenes lost source identity")
	}
}

func TestCaptureRejectsUnsafeRequestsAndExcessiveWork(t *testing.T) {
	v, c := captureTestServer(t)
	for _, body := range []string{`{"width":10000}`, `{"width":640,"height":360,"foliage":2}`, `{"view":{"map":0,"x":999999,"span":200}}`, `{"view":{"span":0}}`, `{"characters":["Unknown"]}`, `{"t":9000000}`, `{"width":640} {}`} {
		if w := capturePOST(v, "/api/captures", body); w.Code != 400 {
			t.Fatalf("accepted %s: %d %s", body, w.Code, w.Body.String())
		}
	}
	r := httptest.NewRequest("POST", "http://127.0.0.1:8800/api/captures", strings.NewReader(`{}`))
	r.RemoteAddr = "127.0.0.1:12345"
	r.Header.Set("Origin", "https://other.example")
	w := httptest.NewRecorder()
	v.ServeHTTP(w, r)
	if w.Code != 403 {
		t.Fatal("cross-origin capture accepted")
	}
	c.captures.gate <- struct{}{}
	if w := capturePOST(v, "/api/captures", `{"width":640,"height":360}`); w.Code != 409 {
		t.Fatalf("overlapping capture admitted: %d %s", w.Code, w.Body.String())
	}
	<-c.captures.gate
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := c.captures.capture(ctx, captureSpec{Width: 640, Height: 360}, false); !errors.Is(err, context.Canceled) {
		t.Fatalf("cancelled capture: %v", err)
	}
	files, _ := os.ReadDir(c.shotsDir)
	if len(files) != 0 {
		t.Fatal("failed capture left published images", files)
	}
}

func TestCaptureAutoRunsWithoutBrowserAndStops(t *testing.T) {
	_, c := captureTestServer(t)
	calls := make(chan bool, 2)
	c.captures.produce = func(ctx context.Context, in captureSpec, automatic bool) (*captureMetadata, error) {
		calls <- automatic
		return &captureMetadata{}, nil
	}
	c.captures.setAuto(captureAuto{Enabled: true, Interval: 15, Settings: captureSpec{Width: 640, Height: 360}})
	select {
	case automatic := <-calls:
		if !automatic {
			t.Fatal("manual producer used")
		}
	case <-time.After(time.Second):
		t.Fatal("automatic capture needs a browser request")
	}
	c.captures.setAuto(captureAuto{Enabled: false, Interval: 15})
	c.captures.mu.Lock()
	on := c.captures.auto.Enabled
	c.captures.mu.Unlock()
	if on {
		t.Fatal("auto remained enabled")
	}
}

func TestAutoRetentionPreservesManualAndExternalImages(t *testing.T) {
	_, c := captureTestServer(t)
	for i := 0; i < autoCaptureLimit+3; i++ {
		name := fmt.Sprintf("%stest-%03d.png", capturePrefix, i)
		meta := captureMetadata{Source: captureSource, Name: name, Created: int64(i), Automatic: true}
		b, _ := json.Marshal(meta)
		if err := os.WriteFile(filepath.Join(c.shotsDir, name+".json"), b, 0o600); err != nil {
			t.Fatal(err)
		}
		os.WriteFile(filepath.Join(c.shotsDir, name), []byte("owned frame"), 0o600)
	}
	manual := capturePrefix + "manual.png"
	meta, _ := json.Marshal(captureMetadata{Source: captureSource, Name: manual, Automatic: false})
	os.WriteFile(filepath.Join(c.shotsDir, manual+".json"), meta, 0o600)
	os.WriteFile(filepath.Join(c.shotsDir, manual), []byte("manual"), 0o600)
	os.WriteFile(filepath.Join(c.shotsDir, "native-client.png"), []byte("external"), 0o600)
	c.captures.pruneAuto()
	files := c.captures.existingCaptures()
	if len(files) != autoCaptureLimit+1 {
		t.Fatalf("retained %d captures", len(files))
	}
	for _, name := range []string{manual, "native-client.png"} {
		if _, err := os.Stat(filepath.Join(c.shotsDir, name)); err != nil {
			t.Fatal("unowned/manual frame was removed", name)
		}
	}
}

func TestStoppingAutoCancelsInFlightCapture(t *testing.T) {
	_, c := captureTestServer(t)
	started, stopped := make(chan struct{}), make(chan struct{})
	c.captures.produce = func(ctx context.Context, _ captureSpec, _ bool) (*captureMetadata, error) {
		close(started)
		<-ctx.Done()
		close(stopped)
		return nil, ctx.Err()
	}
	c.captures.setAuto(captureAuto{Enabled: true, Interval: 15})
	select {
	case <-started:
	case <-time.After(time.Second):
		t.Fatal("capture did not start")
	}
	c.captures.setAuto(captureAuto{Enabled: false, Interval: 15})
	select {
	case <-stopped:
	case <-time.After(time.Second):
		t.Fatal("capture was not cancelled")
	}
}

func TestGalleryDoesNotPublishIncompleteImage(t *testing.T) {
	v, c := captureTestServer(t)
	var b bytes.Buffer
	png.Encode(&b, image.NewRGBA(image.Rect(0, 0, 2, 2)))
	os.WriteFile(filepath.Join(c.shotsDir, "writing.png"), b.Bytes()[:b.Len()-5], 0o600)
	w := httptest.NewRecorder()
	v.ServeHTTP(w, httptest.NewRequest("GET", "/api/screenshots", nil))
	if strings.Contains(w.Body.String(), "writing.png") {
		t.Fatal("partly written screenshot listed")
	}
}

package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
)

func TestCommandPageLoadsCaptureControlsBeforeBindings(t *testing.T) {
	v, _ := captureTestServer(t)
	w := httptest.NewRecorder()
	v.ServeHTTP(w, httptest.NewRequest("GET", "/command", nil))
	body := w.Body.String()
	controller, bindings := strings.Index(body, "/static/capture-controls.js"), strings.Index(body, "/static/command.js")
	if w.Code != 200 || controller < 0 || bindings <= controller || !strings.Contains(body, `id="stop-captures"`) {
		t.Fatal("capture controls are not wired into the command page")
	}
}

func TestStopCaptureCancelsManualJobAndReportsProgress(t *testing.T) {
	v, c := captureTestServer(t)
	x := c.captures
	ctx, id, finish, err := x.beginCapture(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	defer finish()
	x.captureProgress(ctx, id, "rendering", 3, 8)
	w := httptest.NewRecorder()
	v.ServeHTTP(w, httptest.NewRequest("GET", "/api/captures", nil))
	var state struct {
		Active   *captureJob
		Busy     bool
		Revision int
		Session  string
		Auto     captureAuto
	}
	if err = json.Unmarshal(w.Body.Bytes(), &state); err != nil {
		t.Fatal(err)
	}
	if !state.Busy || state.Active == nil || state.Active.Completed != 3 || state.Active.Total != 8 || state.Session == "" {
		t.Fatalf("missing progress: %s", w.Body.String())
	}
	w = capturePOST(v, "/api/captures/stop", `{}`)
	if w.Code != 200 {
		t.Fatalf("stop: %d %s", w.Code, w.Body.String())
	}
	if err = ctx.Err(); !errors.Is(err, context.Canceled) {
		t.Fatal("manual job was not cancelled", err)
	}
	x.captureProgress(ctx, id, "saving", 8, 8) // a late tile must not replace "stopping"
	x.mu.Lock()
	stage := x.active.Stage
	on := x.auto.Enabled
	x.mu.Unlock()
	if stage != "stopping" || on {
		t.Fatalf("stop state: %s, auto %v", stage, on)
	}
	files, _ := os.ReadDir(c.shotsDir)
	if len(files) != 0 {
		t.Fatal("stop created a frame")
	}
}

func TestStoppedCaptureCannotPublishPreparedFiles(t *testing.T) {
	_, c := captureTestServer(t)
	x := c.captures
	ctx, _, finish, err := x.beginCapture(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	defer finish()
	path := filepath.Join(c.shotsDir, capturePrefix+"cancelled.png")
	metaTemp, err := prepareCaptureFile(path+".json", []byte("prepared metadata"))
	if err != nil {
		t.Fatal(err)
	}
	defer os.Remove(metaTemp)
	imageTemp, err := prepareCaptureFile(path, []byte("prepared fixture bytes"))
	if err != nil {
		t.Fatal(err)
	}
	defer os.Remove(imageTemp)
	x.stopCaptures()
	if err = x.commitCapture(ctx, &captureMetadata{Name: filepath.Base(path)}, path, imageTemp, metaTemp); !errors.Is(err, context.Canceled) {
		t.Fatal("cancelled job committed", err)
	}
	for _, file := range []string{path, path + ".json"} {
		if _, err = os.Stat(file); !os.IsNotExist(err) {
			t.Fatal("stopped job published a file", file, err)
		}
	}
	if x.latest != nil {
		t.Fatal("stopped job changed the latest frame")
	}
}

func TestStaleAutoRequestCannotUndoStopOrRestart(t *testing.T) {
	v, c := captureTestServer(t)
	x := c.captures
	x.produce = func(context.Context, captureSpec, bool) (*captureMetadata, error) {
		t.Error("stale request started a producer")
		return nil, nil
	}
	oldRevision := x.generation
	if w := capturePOST(v, "/api/captures/stop", `{}`); w.Code != 200 {
		t.Fatal(w.Body.String())
	}
	body := fmt.Sprintf(`{"enabled":true,"interval":30,"revision":%d,"session":%q,"settings":{"width":640,"height":360}}`, oldRevision, x.session)
	if w := capturePOST(v, "/api/captures/auto", body); w.Code != 409 {
		t.Fatalf("stale enable accepted: %d %s", w.Code, w.Body.String())
	}
	body = fmt.Sprintf(`{"enabled":true,"interval":30,"revision":%d,"session":"previous-viewer-process","settings":{"width":640,"height":360}}`, x.generation)
	if w := capturePOST(v, "/api/captures/auto", body); w.Code != 409 {
		t.Fatalf("previous process accepted: %d %s", w.Code, w.Body.String())
	}
	if x.auto.Enabled {
		t.Fatal("capture was restarted")
	}
	_, other := captureTestServer(t)
	if other.captures.session == x.session || other.captures.auto.Enabled {
		t.Fatal("new viewer reused capture state")
	}
}

func TestCaptureProgressSnapshotIsIndependent(t *testing.T) {
	v, c := captureTestServer(t)
	x := c.captures
	ctx, id, finish, err := x.beginCapture(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	defer finish()
	var wg sync.WaitGroup
	wg.Go(func() {
		for n := 0; n < 100; n++ {
			x.captureProgress(ctx, id, "rendering", n, 100)
		}
	})
	for n := 0; n < 100; n++ {
		w := httptest.NewRecorder()
		v.ServeHTTP(w, httptest.NewRequest("GET", "/api/captures", nil))
		var status struct{ Active *captureJob }
		if err := json.Unmarshal(w.Body.Bytes(), &status); err != nil || status.Active == nil || status.Active.Completed > status.Active.Total {
			t.Fatalf("inconsistent status: %s %v", w.Body.String(), err)
		}
	}
	wg.Wait()
}

package main

import (
	"context"
	"errors"
	"net/http"
	"time"
)

var errCaptureSettingsChanged = errors.New("capture settings changed elsewhere; the current settings were kept")

type captureJob struct {
	ID        uint64 `json:"id"`
	Started   int64  `json:"started"`
	Stage     string `json:"stage"`
	Completed int    `json:"completed_tiles"`
	Total     int    `json:"total_tiles"`
}

func (x *captureService) beginCapture(parent context.Context) (context.Context, uint64, func(), error) {
	x.mu.Lock()
	defer x.mu.Unlock()
	if err := parent.Err(); err != nil {
		return nil, 0, nil, err
	}
	select {
	case x.gate <- struct{}{}:
	default:
		return nil, 0, nil, errCaptureBusy
	}
	ctx, cancel := context.WithCancel(parent)
	x.nextJob++
	id := x.nextJob
	x.active = &captureJob{ID: id, Started: time.Now().UnixMilli(), Stage: "preparing"}
	x.version++
	x.cancelActive = cancel
	finish := func() {
		cancel()
		x.mu.Lock()
		if x.active != nil && x.active.ID == id {
			x.active, x.cancelActive = nil, nil
			x.version++
		}
		<-x.gate
		x.mu.Unlock()
	}
	return ctx, id, finish, nil
}

func (x *captureService) captureProgress(ctx context.Context, id uint64, stage string, completed, total int) {
	x.mu.Lock()
	defer x.mu.Unlock()
	if ctx.Err() != nil || x.active == nil || x.active.ID != id {
		return
	}
	x.active.Stage = stage
	x.version++
	if total >= 0 {
		x.active.Completed, x.active.Total = completed, total
	}
}

func (x *captureService) stopCaptures() {
	x.mu.Lock()
	defer x.mu.Unlock()
	x.generation++ // Invalidate settings requests that were issued before Stop.
	x.version++
	x.auto.Enabled, x.waitingForChange = false, false
	x.lastError = ""
	if x.cancel != nil {
		x.cancel()
		x.cancel = nil
	}
	if x.cancelActive != nil {
		x.cancelActive()
		x.active.Stage = "stopping"
	}
}

func (x *captureService) stop(w http.ResponseWriter, r *http.Request) {
	var in struct{}
	if !decodeCaptureRequest(w, r, &in) {
		return
	}
	x.stopCaptures()
	x.status(w, r)
}

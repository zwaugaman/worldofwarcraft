package raidphase

import (
	"context"
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const readyTrace = `{"version":1,"owner":"phase-owner","phase":"rest","game_budget_s":20,"characters":["A"],"complete":true,"omitted_frames":0,"expected":{"outcome":"completed","rpc_calls":{"start":1,"sample":1,"stop":1}},"frames":[{"character":"A","operation":"start","response":{"task_id":1,"started_ms":0,"simulation_speed":1}},{"character":"A","operation":"sample","response":{"owned":true,"task_id":1,"now_ms":1000,"simulation_speed":1,"state":{"owner":"phase-owner","done":true},"tasks":[]}},{"character":"A","operation":"stop","response":{"owner":"phase-owner","stopped":true,"task_ids":[1]}}]}`

func TestReplayCompleteReceiptAndStandaloneTrace(t *testing.T) {
	for _, text := range []string{readyTrace, `{"outcome":"completed","replay":` + readyTrace + `}`} {
		trace, err := ReadTrace(strings.NewReader(text))
		if err != nil {
			t.Fatal(err)
		}
		result, err := Replay(context.Background(), trace)
		if err != nil || !result.Matched {
			t.Fatalf("replay mismatch: %v %#v", err, result)
		}
	}
}

func TestProductionPythonCapturedTrace(t *testing.T) {
	paths := []string{"testdata/python-progress.json"}
	if directory := os.Getenv("LEEROY_PHASE_TRANSCRIPTS"); directory != "" {
		extra, err := filepath.Glob(filepath.Join(directory, "*", "parity-cleanup.json"))
		if err != nil {
			t.Fatal(err)
		}
		if len(extra) != 8 {
			t.Fatalf("expected eight generated parity receipts, got %d", len(extra))
		}
		paths = append(paths, extra...)
	}
	for _, path := range paths {
		t.Run(filepath.Base(filepath.Dir(path)), func(t *testing.T) {
			file, err := os.Open(path)
			if err != nil {
				t.Fatal(err)
			}
			defer file.Close()
			trace, err := ReadTrace(file)
			if err != nil {
				t.Fatal(err)
			}
			result, err := Replay(context.Background(), trace)
			if err != nil || !result.Matched {
				t.Fatalf("captured Python trace differs: %v %#v", err, result)
			}
		})
	}
}

func TestReplayRejectsProgrammaticInvalidInputsAndWallHistory(t *testing.T) {
	trace, err := ReadTrace(strings.NewReader(readyTrace))
	if err != nil {
		t.Fatal(err)
	}
	for _, mutate := range []func(*Trace){
		func(t *Trace) { t.Complete = false }, func(t *Trace) { t.Budget = math.NaN() }, func(t *Trace) { t.Owner = "" },
		func(t *Trace) { t.Actors = []string{"A", "A"} }, func(t *Trace) { t.Expected.Failure = &RecordedError{Message: "wall watchdog expired"} },
	} {
		copy := trace
		mutate(&copy)
		if _, err := Replay(context.Background(), copy); err == nil {
			t.Fatal("unsupported trace was replayed")
		}
	}
}

func TestReplayPreservesFailedPhaseAndFailedCleanup(t *testing.T) {
	trace, err := ReadTrace(strings.NewReader(readyTrace))
	if err != nil {
		t.Fatal(err)
	}
	trace.Expected.Outcome = "failed"
	trace.Frames[1].Response = nil
	trace.Frames[1].Error = &RecordedError{Type: "TimeoutError", Message: "sample reply lost"}
	trace.Frames[2].Response = nil
	trace.Frames[2].Error = &RecordedError{Type: "TimeoutError", Message: "stop reply lost"}
	result, err := Replay(context.Background(), trace)
	if err != nil || !result.Matched || len(result.Execution.PhaseErrors) != 1 || len(result.Execution.CleanupErrors) != 1 {
		t.Fatalf("failure became success: %v %#v", err, result)
	}
}

func TestReplayNeverInfersMissingEvidence(t *testing.T) {
	for _, text := range []string{`{"outcome":"completed"}`, strings.Replace(readyTrace, `"complete":true`, `"complete":false`, 1), strings.Replace(readyTrace, `"omitted_frames":0`, `"omitted_frames":1`, 1), readyTrace + ` {}`} {
		if _, err := ReadTrace(strings.NewReader(text)); err == nil {
			t.Fatal("incomplete or ambiguous trace accepted")
		}
	}
}

func TestReplayReportsChangedProtocolAndUnusedFrames(t *testing.T) {
	trace, err := ReadTrace(strings.NewReader(readyTrace))
	if err != nil {
		t.Fatal(err)
	}
	trace.Frames[1].Operation = "stop"
	result, err := Replay(context.Background(), trace)
	if err != nil || result.Matched || len(result.Mismatches) == 0 {
		t.Fatal("changed protocol accepted", err)
	}
	data, _ := json.Marshal(result)
	if strings.Contains(string(data), `"matched":true`) {
		t.Fatal("mismatch lost from output")
	}
}

package raidphase

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"strings"
	"sync"
	"time"
)

type RecordedError struct {
	Type    string `json:"type"`
	Message string `json:"message"`
}

func (e RecordedError) Error() string {
	if e.Message != "" {
		return e.Type + ": " + e.Message
	}
	return e.Type
}

type Frame struct {
	Actor     string          `json:"character"`
	Operation string          `json:"operation"`
	Response  json.RawMessage `json:"response,omitempty"`
	Error     *RecordedError  `json:"error,omitempty"`
}

type Trace struct {
	Version      int      `json:"version"`
	Owner        string   `json:"owner"`
	Phase        string   `json:"phase"`
	Budget       float64  `json:"game_budget_s"`
	Actors       []string `json:"characters"`
	Frames       []Frame  `json:"frames"`
	Complete     bool     `json:"complete"`
	Omitted      int      `json:"omitted_frames"`
	Unreplayable bool     `json:"unreplayable"`
	Expected     struct {
		Outcome string         `json:"outcome"`
		Calls   map[string]int `json:"rpc_calls"`
		Failure *RecordedError `json:"phase_failure,omitempty"`
	} `json:"expected"`
}

type ReplayResult struct {
	Matched       bool     `json:"matched"`
	Phase         string   `json:"phase"`
	Expected      string   `json:"expected_outcome"`
	Mismatches    []string `json:"mismatches"`
	Execution     Result   `json:"execution"`
	Qualification string   `json:"qualification"`
}

type replayBackend struct {
	mu         sync.Mutex
	frames     map[string][]Frame
	positions  map[string]int
	mismatches []string
}

func (b *replayBackend) next(actor, operation string, into any) error {
	b.mu.Lock()
	defer b.mu.Unlock()
	position := b.positions[actor]
	frames := b.frames[actor]
	if position >= len(frames) || frames[position].Operation != operation {
		actual := "end of trace"
		if position < len(frames) {
			actual = frames[position].Operation
		}
		message := fmt.Sprintf("%s: executor requested %s, trace has %s", actor, operation, actual)
		b.mismatches = append(b.mismatches, message)
		return errors.New(message)
	}
	frame := frames[position]
	b.positions[actor]++
	if frame.Error != nil {
		return *frame.Error
	}
	return json.Unmarshal(frame.Response, into)
}
func (b *replayBackend) Start(_ context.Context, actor, _ string) (Start, error) {
	var value Start
	err := b.next(actor, "start", &value)
	return value, err
}
func (b *replayBackend) Sample(_ context.Context, actor, _ string) (Sample, error) {
	var value Sample
	err := b.next(actor, "sample", &value)
	return value, err
}
func (b *replayBackend) Stop(_ context.Context, actor, _ string) (Stop, error) {
	var value Stop
	err := b.next(actor, "stop", &value)
	return value, err
}

// ReadTrace accepts a standalone trace or its enclosing Python cleanup receipt.
// Historical receipts without frames remain unknown, never assumed successful.
func ReadTrace(reader io.Reader) (Trace, error) {
	data, err := io.ReadAll(io.LimitReader(reader, (32<<20)+1))
	if err != nil {
		return Trace{}, err
	}
	if len(data) > 32<<20 {
		return Trace{}, errors.New("trace exceeds the 32 MiB input limit")
	}
	var envelope json.RawMessage
	decoder := json.NewDecoder(bytes.NewReader(data))
	if err := decoder.Decode(&envelope); err != nil {
		return Trace{}, err
	}
	var extra any
	if err := decoder.Decode(&extra); err != io.EOF {
		return Trace{}, errors.New("expected one complete trace document")
	}
	var wrapped struct {
		Replay json.RawMessage `json:"replay"`
	}
	if err := json.Unmarshal(envelope, &wrapped); err != nil {
		return Trace{}, err
	}
	if len(wrapped.Replay) > 0 && string(wrapped.Replay) != "null" {
		envelope = wrapped.Replay
	}
	var trace Trace
	if err := json.Unmarshal(envelope, &trace); err != nil {
		return trace, err
	}
	return trace, validateTrace(trace)
}

func validateTrace(trace Trace) error {
	if trace.Version != 1 || !trace.Complete || trace.Omitted != 0 || trace.Unreplayable {
		return errors.New("a complete, untruncated version-one phase trace is required")
	}
	if trace.Owner == "" || trace.Phase == "" || math.IsNaN(trace.Budget) || math.IsInf(trace.Budget, 0) || trace.Budget < .001 || trace.Budget >= float64((time.Duration(1<<63-1)).Seconds()) {
		return errors.New("trace owner, phase and representable positive game budget required")
	}
	actors := map[string]bool{}
	for _, name := range trace.Actors {
		if name == "" || actors[name] {
			return errors.New("trace actor names must be nonempty and unique")
		}
		actors[name] = true
	}
	if trace.Expected.Outcome != "completed" && trace.Expected.Outcome != "failed" {
		return errors.New("trace outcome is unknown")
	}
	for _, operation := range []string{"start", "sample", "stop"} {
		count, ok := trace.Expected.Calls[operation]
		if !ok || count < 0 {
			return errors.New("trace RPC counts are missing or invalid")
		}
	}
	if failure := trace.Expected.Failure; failure != nil && strings.Contains(strings.ToLower(failure.Message), "wall watchdog") {
		return errors.New("wall watchdog stalls require their recorded wall timeline; polling replay cannot establish them")
	}
	return nil
}

// Replay runs the real executor through recorded replies without network calls,
// processes or gameplay. Polling delays are omitted; no native pacing is measured.
func Replay(ctx context.Context, trace Trace) (ReplayResult, error) {
	result := ReplayResult{Phase: trace.Phase, Expected: trace.Expected.Outcome, Mismatches: []string{}, Qualification: "Recorded response-order replay with polling delays omitted; not native gameplay or wall-time equivalence."}
	if err := validateTrace(trace); err != nil {
		return result, err
	}
	backend := &replayBackend{frames: map[string][]Frame{}, positions: map[string]int{}}
	actors := map[string]bool{}
	for _, name := range trace.Actors {
		actors[name] = true
	}
	for _, frame := range trace.Frames {
		if !actors[frame.Actor] || (frame.Operation != "start" && frame.Operation != "sample" && frame.Operation != "stop") ||
			(frame.Error == nil) == (len(frame.Response) == 0) {
			return result, errors.New("invalid phase frame")
		}
		backend.frames[frame.Actor] = append(backend.frames[frame.Actor], frame)
	}
	result.Execution, _ = Run(ctx, backend, Plan{Owner: trace.Owner, Actors: trace.Actors, GameBudget: time.Duration(trace.Budget * float64(time.Second)),
		Wait: func(ctx context.Context, _ time.Duration) error { return context.Cause(ctx) }})
	result.Mismatches = append(result.Mismatches, backend.mismatches...)
	for _, actor := range trace.Actors {
		if left := len(backend.frames[actor]) - backend.positions[actor]; left != 0 {
			result.Mismatches = append(result.Mismatches, fmt.Sprintf("%s: %d unconsumed frames", actor, left))
		}
	}
	if result.Execution.Outcome != trace.Expected.Outcome {
		result.Mismatches = append(result.Mismatches, "phase outcome differs")
	}
	for _, operation := range []string{"start", "sample", "stop"} {
		if result.Execution.Scheduling.Calls[operation] != trace.Expected.Calls[operation] {
			result.Mismatches = append(result.Mismatches, operation+" RPC count differs")
		}
	}
	result.Matched = len(result.Mismatches) == 0
	return result, nil
}

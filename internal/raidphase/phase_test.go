package raidphase

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"reflect"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"testing/synctest"
	"time"
)

type functions struct {
	start  func(context.Context, string, string) (Start, error)
	sample func(context.Context, string, string) (Sample, error)
	stop   func(context.Context, string, string) (Stop, error)
}

func (f functions) Start(ctx context.Context, a, o string) (Start, error) { return f.start(ctx, a, o) }
func (f functions) Sample(ctx context.Context, a, o string) (Sample, error) {
	return f.sample(ctx, a, o)
}
func (f functions) Stop(ctx context.Context, a, o string) (Stop, error) { return f.stop(ctx, a, o) }
func game(value int64) *GameMS                                          { v := GameMS(value); return &v }
func started() Start                                                    { return Start{TaskID: 1, At: game(0), Speed: 1} }
func sample(owner string, done bool, at int64) Sample {
	return Sample{Owned: true, State: State{Owner: owner, Done: done}, TaskID: 1, At: game(at), Speed: 1}
}
func stopped(owner string) Stop                         { return Stop{Owner: owner, Stopped: true, TaskIDs: []TaskID{1}} }
func noWait(ctx context.Context, _ time.Duration) error { return context.Cause(ctx) }
func plan(names ...string) Plan {
	return Plan{Owner: "phase-owner", Actors: names, GameBudget: 20 * time.Second, Wait: noWait}
}
func readyBackend() functions {
	return functions{
		start:  func(context.Context, string, string) (Start, error) { return started(), nil },
		sample: func(_ context.Context, _ string, owner string) (Sample, error) { return sample(owner, true, 1000), nil },
		stop:   func(_ context.Context, _ string, owner string) (Stop, error) { return stopped(owner), nil },
	}
}

type parityCase struct {
	Name     string
	Actors   int
	Slow     int     `json:"slow_after"`
	Budget   float64 `json:"budget_s"`
	Fault    string
	Expected struct {
		Outcome             string
		Start, Sample, Stop int
	}
}

func parityBackend(row parityCase) functions {
	var mu sync.Mutex
	counts := map[string]int{}
	f := readyBackend()
	f.start = func(_ context.Context, actor, _ string) (Start, error) {
		if row.Fault == "start" && actor == "Actor00" {
			return Start{}, errors.New("start response lost")
		}
		return started(), nil
	}
	f.sample = func(_ context.Context, actor, owner string) (Sample, error) {
		mu.Lock()
		counts[actor]++
		count := counts[actor]
		mu.Unlock()
		done := actor != fmt.Sprintf("Actor%02d", row.Actors-1) || count >= row.Slow
		value := sample(owner, done, int64(count)*1000)
		if actor == "Actor00" && count > 1 {
			if row.Fault == "owner" {
				value.Owned = false
			}
			if row.Fault == "completion" {
				value.State.Done = false
			}
		}
		return value, nil
	}
	f.stop = func(_ context.Context, actor, owner string) (Stop, error) {
		if row.Fault == "stop" && actor == "Actor00" {
			return Stop{}, errors.New("stop response lost")
		}
		return stopped(owner), nil
	}
	return f
}

func TestPythonParityProfiles(t *testing.T) {
	raw, err := os.ReadFile("testdata/parity.json")
	if err != nil {
		t.Fatal(err)
	}
	var rows []parityCase
	if err := json.Unmarshal(raw, &rows); err != nil {
		t.Fatal(err)
	}
	for _, row := range rows {
		t.Run(row.Name, func(t *testing.T) {
			p := plan()
			p.GameBudget = time.Duration(row.Budget * float64(time.Second))
			for i := range row.Actors {
				p.Actors = append(p.Actors, fmt.Sprintf("Actor%02d", i))
			}
			result, err := Run(context.Background(), parityBackend(row), p)
			if result.Outcome != row.Expected.Outcome || (err == nil) != (row.Expected.Outcome == "completed") {
				t.Fatalf("outcome %s: %v", result.Outcome, err)
			}
			want := map[string]int{"start": row.Expected.Start, "sample": row.Expected.Sample, "stop": row.Expected.Stop}
			if !reflect.DeepEqual(result.Scheduling.Calls, want) {
				t.Fatalf("calls %v, expected %v", result.Scheduling.Calls, want)
			}
			if result.Scheduling.Workers != min(10, row.Actors) || len(result.Attempted) != row.Actors {
				t.Fatal("unbounded workers or incomplete cleanup")
			}
		})
	}
}

func TestFailedStartDrainsBeforeCleanupAndPreservesBothFailures(t *testing.T) {
	primary, cleanup := errors.New("lost start"), errors.New("lost stop")
	entered := make(chan struct{})
	finished := make(chan struct{})
	f := readyBackend()
	f.start = func(_ context.Context, actor, _ string) (Start, error) {
		if actor == "A" {
			<-entered
			return Start{}, primary
		}
		close(entered)
		close(finished)
		return started(), nil
	}
	f.stop = func(_ context.Context, actor, owner string) (Stop, error) {
		select {
		case <-finished:
		default:
			t.Error("cleanup raced a start")
		}
		if actor == "A" {
			return Stop{}, cleanup
		}
		return stopped(owner), nil
	}
	result, err := Run(context.Background(), f, plan("A", "B"))
	if !errors.Is(err, primary) || !errors.Is(err, cleanup) || len(result.PhaseErrors) != 1 || len(result.CleanupErrors) != 1 || len(result.Attempted) != 2 || len(result.Acknowledged) != 1 {
		t.Fatalf("lost primary or cleanup error: %#v %v", result, err)
	}
	if _, ok := result.TaskIDs["A"]; ok {
		t.Fatal("fabricated start acknowledgement")
	}
}

func TestCancellationRetiresAllDispatchedActors(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		ctx, cancel := context.WithCancel(context.Background())
		var entered, stops atomic.Int32
		f := readyBackend()
		f.start = func(ctx context.Context, _, _ string) (Start, error) {
			if entered.Add(1) == 2 {
				cancel()
			}
			<-ctx.Done()
			return Start{}, ctx.Err()
		}
		f.stop = func(ctx context.Context, _, owner string) (Stop, error) {
			if ctx.Err() != nil {
				t.Error("cleanup inherited cancellation")
			}
			stops.Add(1)
			return stopped(owner), nil
		}
		result, err := Run(ctx, f, plan("A", "B"))
		if !errors.Is(err, context.Canceled) || stops.Load() != 2 || len(result.Attempted) != 2 {
			t.Fatalf("canceled ownership lost: %v %#v", err, result)
		}
	})
}

func TestWallWatchdogAndIndependentCleanupTimeout(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		f := readyBackend()
		f.sample = func(ctx context.Context, _, _ string) (Sample, error) {
			<-ctx.Done()
			return Sample{}, context.Cause(ctx)
		}
		f.stop = func(ctx context.Context, actor, owner string) (Stop, error) {
			if actor == "A" {
				<-ctx.Done()
				return Stop{}, ctx.Err()
			}
			return stopped(owner), nil
		}
		p := plan("A", "B")
		p.GameBudget = time.Second
		p.RPCTimeout = time.Hour
		p.CleanupTimeout = 3 * time.Second
		begin := time.Now()
		result, err := Run(context.Background(), f, p)
		if err == nil || len(result.CleanupErrors) != 1 || len(result.Acknowledged) != 1 || time.Since(begin) != 20*time.Second {
			t.Fatalf("watchdog/cleanup budgets: %v %v %#v", time.Since(begin), err, result)
		}
	})
}

func TestCallerCancellationWhilePolling(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		ctx, cancel := context.WithCancel(context.Background())
		defer cancel()
		f := readyBackend()
		f.sample = func(_ context.Context, _ string, owner string) (Sample, error) {
			return sample(owner, false, 1000), nil
		}
		p := plan("A")
		p.Wait = nil
		time.AfterFunc(100*time.Millisecond, cancel)
		result, err := Run(ctx, f, p)
		if !errors.Is(err, context.Canceled) || result.Scheduling.Calls["stop"] != 1 {
			t.Fatalf("poll cancellation not retired: %v", err)
		}
	})
}

func TestStartOrderCannotMoveGameDeadlineForward(t *testing.T) {
	f := readyBackend()
	late := make(chan struct{})
	f.start = func(_ context.Context, actor, _ string) (Start, error) {
		if actor == "late" {
			close(late)
			return Start{TaskID: 1, At: game(9000), Speed: 1}, nil
		}
		<-late
		return started(), nil
	}
	f.sample = func(_ context.Context, _ string, owner string) (Sample, error) {
		return sample(owner, true, 11000), nil
	}
	p := plan("late", "early")
	p.GameBudget = 10 * time.Second
	result, err := Run(context.Background(), f, p)
	if err == nil || !strings.Contains(err.Error(), "game budget") || len(result.Attempted) != 2 {
		t.Fatalf("late reply shifted deadline: %v", err)
	}
}

func TestInvalidObservationsCannotSatisfyCompletion(t *testing.T) {
	for _, name := range []string{"owner", "task", "speed", "clock", "task_failed", "action_error"} {
		t.Run(name, func(t *testing.T) {
			f := readyBackend()
			f.sample = func(_ context.Context, _ string, owner string) (Sample, error) {
				value := sample(owner, true, 1000)
				switch name {
				case "owner":
					value.State.Owner = "other"
				case "task":
					value.TaskID = 2
				case "speed":
					value.Speed = 2
				case "clock":
					value.At = nil
				case "task_failed":
					value.Tasks = []Task{{ID: 1, State: "failed"}}
				case "action_error":
					value.State.Error = json.RawMessage(`"native refusal"`)
				}
				return value, nil
			}
			result, err := Run(context.Background(), f, plan("A"))
			if err == nil || result.Outcome != "failed" || result.Scheduling.Calls["stop"] != 1 {
				t.Fatal("invalid completion accepted")
			}
		})
	}
}

func TestPanicAndLostStopAreNotRetried(t *testing.T) {
	f := readyBackend()
	var stops atomic.Int32
	f.start = func(context.Context, string, string) (Start, error) { panic("failed after remote dispatch") }
	f.stop = func(context.Context, string, string) (Stop, error) {
		stops.Add(1)
		return Stop{}, errors.New("stop acknowledgement lost")
	}
	result, err := Run(context.Background(), f, plan("A"))
	if err == nil || stops.Load() != 1 || len(result.PhaseErrors) != 1 || len(result.CleanupErrors) != 1 {
		t.Fatal("panic lost cleanup or mutation was replayed")
	}
}

func TestEmptyAndInvalidPlansDoNotDispatch(t *testing.T) {
	f := readyBackend()
	f.start = func(context.Context, string, string) (Start, error) {
		t.Error("unexpected dispatch")
		return started(), nil
	}
	result, err := Run(context.Background(), f, plan())
	if err != nil || result.Outcome != "completed" || result.Scheduling.Workers != 0 {
		t.Fatal("empty phase failed")
	}
	for _, p := range []Plan{plan("A", "A"), plan("")} {
		if _, err := Run(context.Background(), f, p); err == nil {
			t.Fatal("invalid actor plan accepted")
		}
	}
}

func TestBoundedPoolDrainsEveryCallback(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		var active, peak atomic.Int32
		enter := func() {
			current := active.Add(1)
			for old := peak.Load(); current > old; old = peak.Load() {
				if peak.CompareAndSwap(old, current) {
					break
				}
			}
			time.Sleep(time.Millisecond)
			active.Add(-1)
		}
		f := readyBackend()
		f.start = func(context.Context, string, string) (Start, error) { enter(); return started(), nil }
		f.sample = func(_ context.Context, _ string, owner string) (Sample, error) {
			enter()
			return sample(owner, true, 1000), nil
		}
		f.stop = func(_ context.Context, _ string, owner string) (Stop, error) { enter(); return stopped(owner), nil }
		p := plan()
		for i := range 40 {
			p.Actors = append(p.Actors, fmt.Sprint(i))
		}
		result, err := Run(context.Background(), f, p)
		if err != nil || peak.Load() != 10 || active.Load() != 0 || result.Scheduling.Calls["stop"] != 40 {
			t.Fatalf("worker bounds/draining: %d %d %v", peak.Load(), active.Load(), err)
		}
	})
}

func TestIndividualClockRollbackCannotHideBehindAnotherActor(t *testing.T) {
	var mu sync.Mutex
	counts := map[string]int{}
	f := readyBackend()
	f.sample = func(_ context.Context, actor, owner string) (Sample, error) {
		mu.Lock()
		counts[actor]++
		count := counts[actor]
		mu.Unlock()
		if actor == "Fast" {
			if count == 1 {
				return sample(owner, true, 1000), nil
			}
			return sample(owner, true, 500), nil
		}
		return sample(owner, count == 2, 10000), nil
	}
	result, err := Run(context.Background(), f, plan("Fast", "Slow"))
	if err == nil || !strings.Contains(err.Error(), "moved backwards") || result.Scheduling.Calls["stop"] != 2 {
		t.Fatal("per-actor rollback was hidden", err)
	}
}

func TestCleanupRetainsContextValuesButNotItsCanceledDeadline(t *testing.T) {
	type key struct{}
	ctx, cancel := context.WithCancel(context.WithValue(context.Background(), key{}, "owned"))
	f := readyBackend()
	f.sample = func(context.Context, string, string) (Sample, error) { cancel(); return Sample{}, context.Canceled }
	f.stop = func(ctx context.Context, _ string, owner string) (Stop, error) {
		if ctx.Value(key{}) != "owned" || ctx.Err() != nil {
			t.Error("cleanup context lost owner or inherited cancellation")
		}
		return stopped(owner), nil
	}
	_, err := Run(ctx, f, plan("A"))
	if !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
}

func TestEmptyLuaTaskIDsAndFalseStopAcknowledgement(t *testing.T) {
	for _, value := range []string{`{}`, `{ }`, `[]`} {
		var stop Stop
		if err := json.Unmarshal([]byte(`{"owner":"phase-owner","stopped":true,"task_ids":`+value+`}`), &stop); err != nil || len(stop.TaskIDs) != 0 {
			t.Fatal(value, err)
		}
	}
	var stop Stop
	if err := json.Unmarshal([]byte(`{"task_ids":{"unexpected":1}}`), &stop); err == nil {
		t.Fatal("object became fabricated task IDs")
	}
	f := readyBackend()
	f.stop = func(context.Context, string, string) (Stop, error) { return Stop{Owner: "other", Stopped: true}, nil }
	result, err := Run(context.Background(), f, plan("A"))
	if err == nil || len(result.CleanupErrors) != 1 || len(result.Acknowledged) != 0 {
		t.Fatal("wrong-owner cleanup accepted")
	}
}

// Package raidphase coordinates token-owned preparation tasks. A Backend owns
// transport routing and process verification; this package never selects a realm.
package raidphase

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"sync"
	"time"
)

type GameMS int64
type TaskID uint64

// Lua encodes some empty array tables as {}. Accept that exact empty shape,
// without accepting arbitrary objects or inventing remote task identities.
type TaskIDs []TaskID

func (ids *TaskIDs) UnmarshalJSON(data []byte) error {
	var object map[string]json.RawMessage
	if json.Unmarshal(data, &object) == nil && object != nil && len(object) == 0 {
		*ids = TaskIDs{}
		return nil
	}
	type plain TaskIDs
	return json.Unmarshal(data, (*plain)(ids))
}

type Start struct {
	TaskID TaskID  `json:"task_id"`
	At     *GameMS `json:"started_ms"`
	Speed  float64 `json:"simulation_speed"`
}

type State struct {
	Owner string          `json:"owner"`
	Done  bool            `json:"done"`
	Error json.RawMessage `json:"error,omitempty"`
}

type Task struct {
	ID    TaskID `json:"id"`
	State string `json:"state"`
}

type Sample struct {
	Owned  bool    `json:"owned"`
	State  State   `json:"state"`
	Tasks  []Task  `json:"tasks"`
	TaskID TaskID  `json:"task_id"`
	At     *GameMS `json:"now_ms"`
	Speed  float64 `json:"simulation_speed"`
	// Raw retains the complete driver reply when supplied by a live backend.
	// Replay traces intentionally contain only the control projection above.
	Raw json.RawMessage `json:"raw,omitempty"`
}

type Stop struct {
	Owner   string  `json:"owner"`
	Stopped bool    `json:"stopped"`
	TaskIDs TaskIDs `json:"task_ids"`
}

// Implementations must honor contexts and retain native refusals as errors.
// Mutating calls are dispatched once. In particular, a lost Start reply still
// requires Stop with the same token, even without an acknowledged task ID.
type Backend interface {
	Start(context.Context, string, string) (Start, error)
	Sample(context.Context, string, string) (Sample, error)
	Stop(context.Context, string, string) (Stop, error)
}

type Plan struct {
	Owner          string
	Actors         []string
	GameBudget     time.Duration
	Parallelism    int
	RPCTimeout     time.Duration
	CleanupTimeout time.Duration
	// Wait defaults to a cancelable timer. Offline replay can omit polling delays;
	// doing so cannot establish native pacing or reproduce a wall watchdog stall.
	Wait func(context.Context, time.Duration) error
}

type Failure struct {
	Actor   string `json:"character,omitempty"`
	Stage   string `json:"stage"`
	Message string `json:"error"`
	Err     error  `json:"-"`
}

func (f Failure) Error() string { return fmt.Sprintf("%s %s: %s", f.Stage, f.Actor, f.Message) }
func (f Failure) Unwrap() error { return f.Err }

type Scheduling struct {
	Calls         map[string]int     `json:"rpc_calls"`
	Wall          map[string]float64 `json:"rpc_wall_seconds"`
	PollRounds    int                `json:"poll_rounds"`
	Skipped       int                `json:"completed_actor_poll_skips"`
	FinalRechecks int                `json:"final_rechecks"`
	Started       map[string]GameMS  `json:"actor_start_game_ms"`
	Done          map[string]GameMS  `json:"task_done_observed_game_ms"`
	Workers       int                `json:"workers"`
	CleanupWall   float64            `json:"cleanup_wall_seconds"`
	TotalWall     float64            `json:"total_wall_seconds"`
}

type Result struct {
	Outcome       string              `json:"outcome"`
	Owner         string              `json:"owner"`
	States        map[string]Sample   `json:"states"`
	TaskIDs       map[string]TaskID   `json:"task_ids"`
	Attempted     []string            `json:"attempted"`
	Acknowledged  []string            `json:"acknowledged"`
	RemoteTaskIDs map[string][]TaskID `json:"remote_task_ids"`
	PhaseErrors   []Failure           `json:"phase_errors"`
	CleanupErrors []Failure           `json:"errors"`
	Scheduling    Scheduling          `json:"scheduling"`
}

type job struct{ run func() }
type pool struct {
	jobs    chan job
	workers sync.WaitGroup
}

func newPool(n int) *pool {
	p := &pool{jobs: make(chan job)}
	for range n {
		p.workers.Add(1)
		go func() {
			defer p.workers.Done()
			for j := range p.jobs {
				j.run()
			}
		}()
	}
	return p
}

func wait(ctx context.Context, duration time.Duration) error {
	timer := time.NewTimer(duration)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return context.Cause(ctx)
	case <-timer.C:
		return nil
	}
}

func validSpeed(speed float64) bool {
	return !math.IsNaN(speed) && !math.IsInf(speed, 0) && speed >= .1 && speed <= 10
}

func truthy(raw json.RawMessage) bool {
	var value any
	if len(raw) == 0 || json.Unmarshal(raw, &value) != nil {
		return len(raw) > 0
	}
	switch v := value.(type) {
	case nil:
		return false
	case bool:
		return v
	case string:
		return v != ""
	case float64:
		return v != 0
	case []any:
		return len(v) > 0
	case map[string]any:
		return len(v) > 0
	}
	return true
}

// Run drains each batch before proceeding and joins every worker before returning.
// Cleanup has fresh, bounded contexts even after caller cancellation. Backend
// errors remain unwrap-able and cleanup errors never replace the phase failure.
func Run(ctx context.Context, backend Backend, plan Plan) (result Result, err error) {
	result = Result{Outcome: "failed", Owner: plan.Owner, States: map[string]Sample{}, TaskIDs: map[string]TaskID{},
		RemoteTaskIDs: map[string][]TaskID{}, Attempted: []string{}, Acknowledged: []string{}, PhaseErrors: []Failure{}, CleanupErrors: []Failure{},
		Scheduling: Scheduling{Calls: map[string]int{"start": 0, "sample": 0, "stop": 0}, Wall: map[string]float64{"start": 0, "sample": 0, "stop": 0}, Started: map[string]GameMS{}, Done: map[string]GameMS{}}}
	if ctx == nil || backend == nil || plan.Owner == "" || plan.GameBudget < time.Millisecond {
		return result, errors.New("backend, owner and positive millisecond game budget required")
	}
	names := append([]string(nil), plan.Actors...)
	seen := map[string]bool{}
	for _, name := range names {
		if name == "" || seen[name] {
			return result, errors.New("actor names must be nonempty and unique")
		}
		seen[name] = true
	}
	if plan.Parallelism == 0 {
		plan.Parallelism = 10
	}
	if plan.Parallelism < 1 {
		return result, errors.New("positive parallelism required")
	}
	if plan.RPCTimeout == 0 {
		plan.RPCTimeout = 15 * time.Second
	}
	if plan.CleanupTimeout == 0 {
		plan.CleanupTimeout = 12 * time.Second
	}
	if plan.RPCTimeout < 0 || plan.CleanupTimeout < 0 {
		return result, errors.New("RPC and cleanup timeouts must be positive")
	}
	if plan.Wait == nil {
		plan.Wait = wait
	}
	if len(names) == 0 {
		result.Outcome = "completed"
		return result, nil
	}
	workers := min(plan.Parallelism, len(names))
	result.Scheduling.Workers = workers
	p := newPool(workers)
	defer func() { close(p.jobs); p.workers.Wait() }()
	phaseCtx, cancel := context.WithCancelCause(ctx)
	defer cancel(nil)
	wallStart := time.Now()
	var mu sync.Mutex
	var speed float64
	var earliest GameMS
	var wallTimer *time.Timer
	defer func() {
		if wallTimer != nil {
			wallTimer.Stop()
		}
	}()
	attempted := map[string]bool{}
	last := map[string]GameMS{}
	batch := func(selected []string, stage string, parent context.Context, timeout time.Duration, call func(context.Context, string) error) []Failure {
		failures := make([]*Failure, len(selected))
		var finished sync.WaitGroup
		for i, name := range selected {
			finished.Add(1)
			p.jobs <- job{run: func() {
				defer finished.Done()
				var failure error
				defer func() {
					if recovered := recover(); recovered != nil {
						failure = fmt.Errorf("backend panic: %v", recovered)
					}
					if failure != nil {
						failures[i] = &Failure{Actor: name, Stage: stage, Message: failure.Error(), Err: failure}
					}
				}()
				if failure = context.Cause(parent); failure != nil {
					return
				}
				rpcCtx, done := context.WithTimeout(parent, timeout)
				defer done()
				begin := time.Now()
				mu.Lock()
				result.Scheduling.Calls[stage]++
				if stage == "start" {
					attempted[name] = true
				}
				mu.Unlock()
				defer func() { mu.Lock(); result.Scheduling.Wall[stage] += time.Since(begin).Seconds(); mu.Unlock() }()
				failure = call(rpcCtx, name)
			}}
		}
		finished.Wait()
		out := []Failure{}
		for _, failure := range failures {
			if failure != nil {
				out = append(out, *failure)
			}
		}
		return out
	}
	defer func() {
		cleanupBegin := time.Now()
		for _, name := range names {
			if attempted[name] {
				result.Attempted = append(result.Attempted, name)
			}
		}
		// Batch failure/cancellation has already drained Start/Sample callbacks.
		// Do not inherit a canceled phase context into retirement of its token.
		result.CleanupErrors = batch(result.Attempted, "stop", context.WithoutCancel(ctx), plan.CleanupTimeout, func(callCtx context.Context, name string) error {
			stopped, stopErr := backend.Stop(callCtx, name, plan.Owner)
			if stopErr != nil {
				return stopErr
			}
			if stopped.Owner != plan.Owner || !stopped.Stopped {
				return errors.New("owned task stop was not acknowledged")
			}
			mu.Lock()
			result.RemoteTaskIDs[name] = stopped.TaskIDs
			mu.Unlock()
			return nil
		})
		for _, name := range result.Attempted {
			if _, ok := result.RemoteTaskIDs[name]; ok {
				result.Acknowledged = append(result.Acknowledged, name)
			}
		}
		cleanupErrs := []error{}
		for _, failure := range result.CleanupErrors {
			cleanupErrs = append(cleanupErrs, failure)
		}
		if err != nil || len(cleanupErrs) > 0 {
			result.Outcome = "failed"
			err = errors.Join(append([]error{err}, cleanupErrs...)...)
		} else {
			result.Outcome = "completed"
		}
		result.Scheduling.CleanupWall = time.Since(cleanupBegin).Seconds()
		result.Scheduling.TotalWall = time.Since(wallStart).Seconds()
	}()
	result.PhaseErrors = batch(names, "start", phaseCtx, plan.RPCTimeout, func(callCtx context.Context, name string) error {
		started, startErr := backend.Start(callCtx, name, plan.Owner)
		if startErr != nil {
			return startErr
		}
		mu.Lock()
		defer mu.Unlock()
		if started.TaskID > 0 {
			result.TaskIDs[name] = started.TaskID
		}
		if started.TaskID == 0 || started.At == nil || *started.At < 0 || !validSpeed(started.Speed) {
			return errors.New("invalid preparation start acknowledgement")
		}
		if speed == 0 {
			speed = started.Speed
			earliest = *started.At
			wallSeconds := 2*plan.GameBudget.Seconds()/speed + 15
			wallBudget := time.Duration(1<<63 - 1)
			if wallSeconds < float64(wallBudget/time.Second) {
				wallBudget = time.Duration(wallSeconds * float64(time.Second))
			}
			wallBudget = max(10*time.Second, wallBudget)
			wallTimer = time.AfterFunc(wallBudget, func() { cancel(errors.New("preparation wall watchdog expired")) })
		} else if speed != started.Speed {
			return errors.New("simulation speed changed during preparation start")
		}
		earliest = min(earliest, *started.At)
		result.Scheduling.Started[name] = *started.At
		last[name] = *started.At
		return nil
	})
	joinPhase := func() error {
		values := []error{}
		for _, failure := range result.PhaseErrors {
			values = append(values, failure)
		}
		return errors.Join(values...)
	}
	if len(result.PhaseErrors) > 0 {
		return result, joinPhase()
	}
	observe := func(selected []string) error {
		failures := batch(selected, "sample", phaseCtx, plan.RPCTimeout, func(callCtx context.Context, name string) error {
			value, sampleErr := backend.Sample(callCtx, name, plan.Owner)
			if sampleErr != nil {
				return sampleErr
			}
			mu.Lock()
			result.States[name] = value
			mu.Unlock()
			return nil
		})
		result.PhaseErrors = append(result.PhaseErrors, failures...)
		if len(failures) > 0 {
			return joinPhase()
		}
		for _, name := range selected {
			value := result.States[name]
			var invalid error
			switch {
			case !value.Owned || value.State.Owner != plan.Owner:
				invalid = errors.New("preparation ownership changed")
			case value.TaskID != result.TaskIDs[name]:
				invalid = errors.New("preparation task identity changed")
			case truthy(value.State.Error):
				invalid = errors.New("preparation action failed")
			case !validSpeed(value.Speed) || value.Speed != speed:
				invalid = errors.New("simulation speed changed during preparation")
			case value.At == nil || *value.At < last[name]:
				invalid = errors.New("preparation game clock missing or moved backwards")
			}
			for _, task := range value.Tasks {
				if task.ID == result.TaskIDs[name] && task.State == "failed" {
					invalid = errors.New("Lua preparation task failed")
				}
			}
			if invalid != nil {
				result.PhaseErrors = append(result.PhaseErrors, Failure{Actor: name, Stage: "sample", Message: invalid.Error(), Err: invalid})
				return joinPhase()
			}
			last[name] = *value.At
			if *value.At-earliest >= GameMS(plan.GameBudget.Milliseconds()) {
				invalid = errors.New("preparation game budget exceeded")
				result.PhaseErrors = append(result.PhaseErrors, Failure{Actor: name, Stage: "sample", Message: invalid.Error(), Err: invalid})
				return joinPhase()
			}
		}
		return context.Cause(phaseCtx)
	}
	pending := names
	for {
		completed := []string{}
		pendingSet := map[string]bool{}
		for _, name := range pending {
			pendingSet[name] = true
		}
		for _, name := range names {
			if !pendingSet[name] {
				completed = append(completed, name)
			}
		}
		result.Scheduling.PollRounds++
		result.Scheduling.Skipped += len(completed)
		if err = observe(pending); err != nil {
			return result, err
		}
		pending = nil
		for _, name := range names {
			value := result.States[name]
			if value.State.Done {
				if _, ok := result.Scheduling.Done[name]; !ok {
					result.Scheduling.Done[name] = *value.At
				}
			} else {
				pending = append(pending, name)
			}
		}
		if len(pending) == 0 {
			if len(completed) > 0 {
				result.Scheduling.FinalRechecks += len(completed)
				if err = observe(completed); err != nil {
					return result, err
				}
				for _, name := range names {
					if !result.States[name].State.Done {
						err = errors.New("preparation completion changed")
						result.PhaseErrors = append(result.PhaseErrors, Failure{Actor: name, Stage: "sample", Message: err.Error(), Err: err})
						return result, err
					}
				}
			}
			return result, nil
		}
		if err = plan.Wait(phaseCtx, min(time.Second, time.Duration(float64(500*time.Millisecond)/speed))); err != nil {
			result.PhaseErrors = append(result.PhaseErrors, Failure{Stage: "wait", Message: err.Error(), Err: err})
			return result, err
		}
	}
}

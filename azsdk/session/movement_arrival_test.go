package session

import (
	"context"
	"math"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/movement"
	"github.com/pthm/leeroy/azsdk/navigation"
	"github.com/pthm/leeroy/azsdk/types"
)

func TestMovementArrivalWaitsForPreparedController(t *testing.T) {
	for _, tc := range []struct {
		name string
		path []navigation.Point3D
		to   types.Position
	}{
		{"four yard walk", []navigation.Point3D{{}, {X: 4}}, types.Position{X: 4}},
		// The destination is close to the start, but the checked route goes round
		// an obstacle. Proximity must not discard the rest of those waypoints.
		{"curved route near destination", []navigation.Point3D{{}, {X: 4}, {X: 4, Y: 4}, {Y: 4}, {Y: 1}}, types.Position{Y: 1}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := newMovementFixture(t, false)
			b := testBot()
			t.Cleanup(b.lua.Close)
			controller := movement.NewMovementController(movement.NewWorldMovementSender(b.world), 1, nil, movement.DefaultMovementConfig())
			origin := time.Unix(0, f.clock.Load())
			stops := 0
			f.control.backend.prepare = func(_ context.Context, _ types.Position, valid func() bool) error {
				f.mu.Lock()
				defer f.mu.Unlock()
				if valid() {
					controller.SetPreparedPath(tc.path, origin, 0, 0)
				}
				return nil
			}
			f.control.backend.position = func() types.Position {
				f.mu.Lock()
				defer f.mu.Unlock()
				x, y, z, _ := controller.CurrentPosition()
				return types.Position{X: float64(x), Y: float64(y), Z: float64(z)}
			}
			f.control.backend.moving = func() bool {
				f.mu.Lock()
				defer f.mu.Unlock()
				return controller.IsMoving()
			}
			f.control.backend.stop = func() {
				f.mu.Lock()
				defer f.mu.Unlock()
				stops++
				controller.Stop(time.Unix(0, f.clock.Load()))
			}
			id := f.control.start(1, "arrival", "test", tc.to)["id"].(int)
			f.walking(t, id)
			advance := func(elapsed time.Duration) {
				at := origin.Add(elapsed)
				f.clock.Store(at.UnixNano())
				f.mu.Lock()
				controller.Update(at)
				f.mu.Unlock()
				f.control.poll()
			}
			advance(600 * time.Millisecond)
			if result := f.control.reqs.Result(id); result["pending"] != true {
				t.Fatalf("prepared route ended after only 0.6 yard: %v", result)
			}
			f.mu.Lock()
			moving, stopped := controller.IsMoving(), stops
			f.mu.Unlock()
			owner, _ := f.control.snapshot()
			if !moving || stopped != 0 || owner == nil || owner.RequestID != id {
				t.Fatalf("active route was stopped or released: moving=%v stops=%d owner=%+v", moving, stopped, owner)
			}
			advance(20 * time.Second)
			result := f.control.reqs.Result(id)
			if result["ok"] != true || result["data"].(types.MoveDone).Distance != 0 {
				t.Fatalf("completed prepared route did not arrive: %v", result)
			}
			if owner, _ := f.control.snapshot(); owner != nil {
				t.Fatalf("completed route retained ownership: %+v", owner)
			}
		})
	}
}

func TestMovementArrivalEndpointBoundsAndResidual(t *testing.T) {
	for _, tc := range []struct {
		name     string
		x, y, z  float64
		ok       bool
		residual float64
	}{
		{"exact endpoint", 100, 0, 0, true, 0},
		{"projected endpoint", 97, 0, 3, true, 4.2},
		{"inside horizontal allowance", 96.51, 0, 0, true, 3.5},
		{"horizontal boundary excluded", 96.5, 0, 0, false, 3.5},
		{"vertical boundary included", 100, 0, 3, true, 3},
		{"different floor", 100, 0, 3.01, false, 3},
		{"horizontal outside", 96, 0, 0, false, 4},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := newMovementFixture(t, false)
			id := f.start(1, 100)
			f.walking(t, id)
			f.mu.Lock()
			f.position = types.Position{X: tc.x, Y: tc.y, Z: tc.z}
			f.moving = false // the prepared controller has finished its path
			f.mu.Unlock()
			f.clock.Add(int64(2 * time.Second))
			f.control.poll()
			result := f.control.reqs.Result(id)
			if result["ok"] != tc.ok {
				t.Fatalf("arrival outcome: %v; want ok=%v", result, tc.ok)
			}
			if !tc.ok {
				f.resultCode(t, id, "stuck")
			}
			if got := result["data"].(types.MoveDone).Distance; math.Abs(got-tc.residual) > 0.001 {
				t.Fatalf("residual=%v, want %v", got, tc.residual)
			}
		})
	}
}

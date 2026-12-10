package client

import (
	"context"
	"math"
	"testing"
	"time"
)

// planeFallSweep models an already body-expanded plane. Real capsule/mesh
// coverage is exercised separately through pathfinding and the session adapter.
func planeFallSweep(axis int, limit, side float32) FallSweepFunc {
	return func(_ context.Context, _ uint32, a, b [3]float32) FallSweepResult {
		da, db := (a[axis]-limit)*side, (b[axis]-limit)*side
		if da >= -0.001 && db >= 0 {
			return FallSweepResult{State: "clear"}
		}
		fraction := float32(0)
		if da > 0 {
			fraction = da / (da - db)
		}
		normal := [3]float32{}
		normal[axis] = side
		return FallSweepResult{State: "blocked", Fraction: fraction, Normal: normal}
	}
}

func collisionKnockback(w *WorldClient, cos, sin, xy, vz float32) time.Time {
	w.handleMoveKnockBack(append(packGUIDForTest(7), le(uint32(19), cos, sin, xy, vz)...))
	return w.fall.start
}

func TestFallCollisionWallStopsOvershootAndPreservesPackets(t *testing.T) {
	w, sent := moveTestClient()
	w.SetFallSweepFunc(planeFallSweep(0, 13, -1))
	w.SetGroundFunc(func(uint32, float32, float32, float32) (float32, bool) { return 90, true })
	start := collisionKnockback(w, 1, 0, 5, -10)
	counter, ack, _ := readSent(t, (*sent)[0], true)
	if counter != 19 || ack.jump != [4]float32{-10, 0, 1, 5} || ack.fallTime != 0 {
		t.Fatalf("original knockback ACK changed: %d %+v", counter, ack)
	}
	for _, ms := range []int{1000, 1200, 1400} {
		if !w.stepFall(start.Add(time.Duration(ms)*time.Millisecond)) || w.posX > 13 || w.posX < 12.95 {
			t.Fatalf("wall penetration at %d: %v %v %v", ms, w.posX, w.posZ, w.fall)
		}
		if w.fall.start != start || w.fall.elapsed != time.Duration(ms)*time.Millisecond {
			t.Fatal("contact restarted the fall clock")
		}
	}
	lastTime := uint32(0)
	for _, packet := range (*sent)[1:] {
		_, mi, _ := readSent(t, packet, false)
		if mi.pos[0] > 13 || mi.fallTime < lastTime || mi.flags&MoveFlagFalling == 0 {
			t.Fatalf("unchecked/backdated heartbeat: %+v", mi)
		}
		lastTime = mi.fallTime
	}
	if w.stepFall(start.Add(3*time.Second)) || w.posZ != 90 || w.posX > 13 {
		t.Fatalf("did not land at clipped XY: %v %v", w.posX, w.posZ)
	}
	w.stepFall(start.Add(4 * time.Second))
	lands := 0
	for _, packet := range *sent {
		if packet.op == MsgMoveFallLand {
			lands++
		}
	}
	if lands != 1 {
		t.Fatalf("land packets=%d", lands)
	}
}

func TestFallCollisionSlidesAndHandlesNegativeKnockback(t *testing.T) {
	for _, tc := range []struct {
		name                             string
		cos, sin, xy, limit, side, wantY float32
	}{
		{"diagonal", .6, .8, 10, 13, -1, 28},
		{"negative horizontal speed", 1, 0, -10, 7, 1, 20},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w, _ := moveTestClient()
			w.SetFallSweepFunc(planeFallSweep(0, tc.limit, tc.side))
			start := collisionKnockback(w, tc.cos, tc.sin, tc.xy, -10)
			w.stepFall(start.Add(time.Second))
			if math.Abs(float64(w.posX-(tc.limit+tc.side*fallSkin))) > .002 || math.Abs(float64(w.posY-tc.wantY)) > .002 {
				t.Fatalf("wall/tangent response: x=%v y=%v", w.posX, w.posY)
			}
		})
	}
}

func TestFallCollisionSweepsApexAndContinuesGravityAfterCeiling(t *testing.T) {
	w, sent := moveTestClient()
	w.SetFallSweepFunc(planeFallSweep(2, 102, -1))
	start := collisionKnockback(w, 1, 0, 5, -10)
	// The unconstrained endpoint is below launch height: a single chord misses
	// the ceiling hit on the intervening ascent.
	w.stepFall(start.Add(1200 * time.Millisecond))
	if w.posZ >= 100 || w.posX < 15.99 || !w.Falling() {
		t.Fatalf("ceiling missed or gravity stopped: %v %v falling=%v", w.posX, w.posZ, w.Falling())
	}
	for _, p := range *sent {
		if p.op == MsgMoveFallLand {
			t.Fatal("invented landing under ceiling")
		}
	}
}

func TestFallCollisionFreeFlightAndLateProvider(t *testing.T) {
	for _, late := range []bool{false, true} {
		t.Run(map[bool]string{false: "initial", true: "attached mid-flight"}[late], func(t *testing.T) {
			w, _ := moveTestClient()
			clear := FallSweepFunc(func(context.Context, uint32, [3]float32, [3]float32) FallSweepResult {
				return FallSweepResult{State: "clear"}
			})
			if !late {
				w.SetFallSweepFunc(clear)
			}
			start := collisionKnockback(w, 1, 0, 5, -10)
			if late {
				w.stepFall(start.Add(300 * time.Millisecond))
				w.SetFallSweepFunc(clear)
			}
			w.stepFall(start.Add(1250 * time.Millisecond))
			wantZ := float32(100) - fallDrop(-10, 1.25, terminalSpeed)
			if math.Abs(float64(w.posX-16.25)) > .001 || math.Abs(float64(w.posZ-wantZ)) > .001 {
				t.Fatalf("free flight changed: x=%v z=%v wantZ=%v", w.posX, w.posZ, wantZ)
			}
		})
	}
}

func TestFallCollisionUnknownNeverAuthorizesMotionOrLanding(t *testing.T) {
	for _, tc := range []struct {
		name   string
		result FallSweepResult
	}{
		{"missing", FallSweepResult{State: "unknown", Reason: "missing tile"}},
		{"bad fraction", FallSweepResult{State: "blocked", Fraction: 2, Normal: [3]float32{1, 0, 0}}},
		{"bad normal", FallSweepResult{State: "blocked", Fraction: .5}},
		{"NaN", FallSweepResult{State: "blocked", Fraction: float32(math.NaN()), Normal: [3]float32{1, 0, 0}}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w, sent := moveTestClient()
			w.SetFallSweepFunc(func(context.Context, uint32, [3]float32, [3]float32) FallSweepResult { return tc.result })
			w.SetGroundFunc(func(uint32, float32, float32, float32) (float32, bool) {
				t.Fatal("ground query authorized unknown segment")
				return 100, true
			})
			start := collisionKnockback(w, 1, 0, 5, -10)
			w.stepFall(start.Add(3 * time.Second))
			if w.posX != 10 || w.posZ != 100 || !w.Falling() || w.fall.elapsed != 3*time.Second {
				t.Fatal("unknown became motion/landing")
			}
			for _, p := range *sent {
				if p.op == MsgMoveFallLand {
					t.Fatal("unknown became FALL_LAND")
				}
			}
			w.SetGroundFunc(nil)
			w.SetFallSweepFunc(planeFallSweep(0, 13, -1))
			w.stepFall(start.Add(3100 * time.Millisecond))
			if w.posX > 13 || w.posX < 12.95 || w.fall.motion.checked < 3*time.Second {
				t.Fatalf("pending interval not swept: %+v", w.fall.motion)
			}
			w.SetFallSweepFunc(nil)
			x, z := w.posX, w.posZ
			w.stepFall(start.Add(4 * time.Second))
			if w.posX != x || w.posZ != z || !w.Falling() {
				t.Fatal("provider removal authorized unchecked motion")
			}
		})
	}
}

func TestFallCollisionDeadlineAndStaleResult(t *testing.T) {
	t.Run("deadline", func(t *testing.T) {
		w, _ := moveTestClient()
		w.SetFallSweepFunc(func(ctx context.Context, _ uint32, _, _ [3]float32) FallSweepResult {
			deadline, ok := ctx.Deadline()
			if !ok || time.Until(deadline) > fallSweepBudget+time.Millisecond {
				t.Fatal("missing real-time bound")
			}
			<-ctx.Done()
			return FallSweepResult{State: "clear"} // late clear must remain unknown
		})
		start := collisionKnockback(w, 1, 0, 5, -10)
		w.stepFall(start.Add(time.Second))
		if w.posX != 10 || w.posZ != 100 || !w.Falling() {
			t.Fatal("expired query committed movement")
		}
	})
	for _, what := range []string{"relocation", "new fall", "new provider", "new map"} {
		t.Run(what, func(t *testing.T) {
			w, _ := moveTestClient()
			called := false
			w.SetFallSweepFunc(func(context.Context, uint32, [3]float32, [3]float32) FallSweepResult {
				if !called {
					called = true
					w.moveMu.Lock()
					switch what {
					case "relocation":
						w.posX = 99
					case "new fall":
						replacement := *w.fall
						w.fall = &replacement
						w.posX = 99
					case "new provider":
						w.fallSweepVersion++
					case "new map":
						w.mapID = 99
					}
					w.moveMu.Unlock()
				}
				return FallSweepResult{State: "clear"}
			})
			start := collisionKnockback(w, 1, 0, 5, -10)
			w.stepFall(start.Add(time.Second))
			want := float32(10)
			if what == "relocation" || what == "new fall" {
				want = 99
			}
			if w.posX != want || w.fall.elapsed != 0 {
				t.Fatalf("stale result committed: x=%v elapsed=%v", w.posX, w.fall.elapsed)
			}
		})
	}
}

func TestFallCollisionSupportAndBoundedOverlap(t *testing.T) {
	t.Run("mesh support without height provider", func(t *testing.T) {
		w, _ := moveTestClient()
		w.SetFallSweepFunc(planeFallSweep(2, 90, 1))
		start := collisionKnockback(w, 1, 0, 0, -10)
		w.stepFall(start.Add(3 * time.Second))
		if w.Falling() || math.Abs(float64(w.posZ-90)) > .025 {
			t.Fatalf("support ignored: z=%v", w.posZ)
		}
	})
	t.Run("unresolved overlap stays bounded", func(t *testing.T) {
		w, _ := moveTestClient()
		calls := 0
		w.SetFallSweepFunc(func(context.Context, uint32, [3]float32, [3]float32) FallSweepResult {
			calls++
			return FallSweepResult{State: "blocked", Normal: [3]float32{-1, 0, 0}}
		})
		start := collisionKnockback(w, 1, 0, 5, -10)
		w.stepFall(start.Add(time.Second))
		if calls != fallContacts || !w.Falling() || w.posX < 9.8 {
			t.Fatalf("overlap unbounded: calls=%d x=%v", calls, w.posX)
		}
	})
}

func TestFallCollisionDelayedTickHasBoundedCatchupAndOneGroundQuery(t *testing.T) {
	w, _ := moveTestClient()
	calls, grounds := 0, 0
	w.SetFallSweepFunc(func(context.Context, uint32, [3]float32, [3]float32) FallSweepResult {
		calls++
		return FallSweepResult{State: "clear"}
	})
	w.SetGroundFunc(func(uint32, float32, float32, float32) (float32, bool) {
		grounds++
		return 0, false
	})
	start := collisionKnockback(w, 1, 0, 5, -10)
	w.stepFall(start.Add(20 * time.Second))
	if calls != fallArcSteps || grounds != 1 || w.fall.motion.unknown != "ballistic step limit" || w.posX >= 110 {
		t.Fatalf("delayed tick skipped unchecked arc: calls=%d ground=%d x=%v motion=%+v", calls, grounds, w.posX, w.fall.motion)
	}
	w.stepFall(start.Add(20100 * time.Millisecond))
	if grounds != 2 || w.fall.motion.unknown != "" || math.Abs(float64(w.posX-110.5)) > .001 {
		t.Fatalf("fresh tick did not sweep remaining interval: x=%v motion=%+v", w.posX, w.fall.motion)
	}
}

package session

import (
	"context"
	"fmt"
	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/navigation"
	"github.com/pthm/leeroy/azsdk/pathfinding"
	"github.com/pthm/leeroy/azsdk/script"
	"github.com/pthm/leeroy/azsdk/types"
	"math"
	"sync"
	"testing"
	"time"
)

type controlledFixture struct {
	mu        sync.Mutex
	p         client.ControlledPose
	sent      []uint16
	positions [][4]float32
	prepare   func(context.Context, uint32, navigation.Point3D, navigation.Point3D) (*navigation.PathResult, error)
	sendErr   bool
}

func (f *controlledFixture) pose() (client.ControlledPose, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.p, nil
}
func (f *controlledFixture) ready(s client.PetControl) bool {
	f.mu.Lock()
	defer f.mu.Unlock()
	return samePetControl(s, f.p.Control)
}
func (f *controlledFixture) send(s client.PetControl, op uint16, p [4]float32, _ time.Time, valid func() bool) error {
	if valid != nil && !valid() {
		return client.ErrControlledLost
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	if !samePetControl(s, f.p.Control) {
		return client.ErrControlledLost
	}
	if f.sendErr {
		return fmt.Errorf("fixture send failed")
	}
	f.p.Position = p
	f.p.Source = "client_movement_sent"
	f.sent = append(f.sent, op)
	f.positions = append(f.positions, p)
	return nil
}
func newControlledFixture(t *testing.T) (*controlledWalks, *controlledFixture) {
	t.Helper()
	f := &controlledFixture{p: client.ControlledPose{Control: client.PetControl{GUID: 99, Kind: "possessed", Generation: 3, Granted: true}, Position: [4]float32{10, 10, 1, 0}, Map: 533, Speed: 4}}
	f.prepare = func(ctx context.Context, m uint32, a, b navigation.Point3D) (*navigation.PathResult, error) {
		return &navigation.PathResult{Found: true, Points: []navigation.Point3D{a, b}, Collision: &pathfinding.CollisionCheck{State: "clear"}}, ctx.Err()
	}
	c := &controlledWalks{reqs: script.NewRequests(script.NewBus("")), backend: controlledWalkBackend{pose: f.pose, ready: f.ready, send: f.send, prepare: func(ctx context.Context, m uint32, a, b navigation.Point3D) (*navigation.PathResult, error) {
		return f.prepare(ctx, m, a, b)
	}}}
	t.Cleanup(c.close)
	return c, f
}
func controlledResult(t *testing.T, c *controlledWalks, id int) map[string]any {
	t.Helper()
	until := time.Now().Add(3 * time.Second)
	for time.Now().Before(until) {
		r := c.reqs.Result(id)
		if r != nil && r["pending"] != true {
			return r
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatal("controlled request never settled")
	return nil
}
func TestControlledWalkWaitsForFullRouteAndFinalStop(t *testing.T) {
	c, f := newControlledFixture(t)
	h := c.start(1, navigation.Point3D{X: 14, Y: 10, Z: 1})
	time.Sleep(60 * time.Millisecond)
	if r := c.reqs.Result(h["id"].(int)); r["pending"] != true {
		t.Fatal("short walk completed early", r)
	}
	r := controlledResult(t, c, h["id"].(int))
	if r["ok"] != true {
		t.Fatal(r)
	}
	d := r["data"].(types.ControlledMoveDone)
	if d.Position.X != 14 || d.Distance > 0.1 || d.Source != "client_movement_sent" {
		t.Fatal(d)
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.sent[0] != client.MsgMoveStartForward || f.sent[len(f.sent)-1] != client.MsgMoveStop {
		t.Fatal(f.sent)
	}
}
func TestControlledWalkRejectsUnsupportedAndUncheckedRoutes(t *testing.T) {
	for _, mode := range []string{"partial", "unknown", "jump", "swim", "projection", "origin", "long", "nan"} {
		t.Run(mode, func(t *testing.T) {
			c, f := newControlledFixture(t)
			f.prepare = func(ctx context.Context, m uint32, a, b navigation.Point3D) (*navigation.PathResult, error) {
				r := &navigation.PathResult{Found: true, Points: []navigation.Point3D{a, b}, Collision: &pathfinding.CollisionCheck{State: "clear"}}
				switch mode {
				case "partial":
					r.Partial = true
				case "unknown":
					r.Collision = nil
				case "jump":
					r.Jumps = []navigation.Jump{{}}
				case "swim":
					r.Swimming = []bool{true}
				case "projection":
					r.Points[1].X += 1
				case "origin":
					r.Points[0].X += 1
				case "long":
					r.Points = append([]navigation.Point3D{a, {X: 300, Y: 10, Z: 1}}, b)
				case "nan":
					r.Points[1].X = float32(math.NaN())
				}
				return r, nil
			}
			h := c.start(1, navigation.Point3D{X: 11, Y: 10, Z: 1})
			r := controlledResult(t, c, h["id"].(int))
			if r["ok"] != false {
				t.Fatal(r)
			}
			f.mu.Lock()
			defer f.mu.Unlock()
			if len(f.sent) != 0 {
				t.Fatal("unchecked route dispatched", f.sent)
			}
		})
	}
}
func TestControlledWalkPlanningCancellationAndForeignOwner(t *testing.T) {
	c, f := newControlledFixture(t)
	entered := make(chan struct{})
	f.prepare = func(ctx context.Context, _ uint32, _, _ navigation.Point3D) (*navigation.PathResult, error) {
		close(entered)
		<-ctx.Done()
		return nil, ctx.Err()
	}
	h := c.start(3, navigation.Point3D{X: 11, Y: 10, Z: 1})
	<-entered
	if o := c.stop(4); o.OK || o.Code != "movement_busy" {
		t.Fatal(o)
	}
	if o := c.stop(3); !o.OK {
		t.Fatal(o)
	}
	r := controlledResult(t, c, h["id"].(int))
	if r["error"].(map[string]any)["code"] != "cancelled" {
		t.Fatal(r)
	}
	if len(f.sent) != 0 {
		t.Fatal("cancelled planner published movement")
	}
}
func TestControlledWalkGrantLossCannotStopReplacement(t *testing.T) {
	c, f := newControlledFixture(t)
	h := c.start(3, navigation.Point3D{X: 30, Y: 10, Z: 1})
	time.Sleep(80 * time.Millisecond)
	f.mu.Lock()
	before := len(f.sent)
	f.p.Control.Generation++
	f.mu.Unlock()
	r := controlledResult(t, c, h["id"].(int))
	if r["error"].(map[string]any)["code"] != "control_lost" {
		t.Fatal(r)
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	if len(f.sent) != before {
		t.Fatal("old owner sent to replacement grant", f.sent)
	}
}

func TestControlledWalkCancellationStopsAtCurrentCheckedPose(t *testing.T) {
	c, f := newControlledFixture(t)
	h := c.start(5, navigation.Point3D{X: 30, Y: 10, Z: 1})
	time.Sleep(80 * time.Millisecond)
	c.cancelTask(5, "task_stopped")
	r := controlledResult(t, c, h["id"].(int))
	if r["error"].(map[string]any)["code"] != "task_stopped" {
		t.Fatal(r)
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	last := len(f.sent) - 1
	if last < 1 || f.sent[last] != client.MsgMoveStop || f.positions[last][0] <= 10.05 || f.positions[last][0] > 14 {
		t.Fatal("cancellation rewound to the old heartbeat instead of stopping on route", f.positions, f.sent)
	}
}

func TestControlledWalkLateOriginAndGrantCannotPublish(t *testing.T) {
	for _, mode := range []string{"origin", "generation", "map"} {
		t.Run(mode, func(t *testing.T) {
			c, f := newControlledFixture(t)
			f.prepare = func(_ context.Context, _ uint32, a, b navigation.Point3D) (*navigation.PathResult, error) {
				f.mu.Lock()
				switch mode {
				case "origin":
					f.p.Position[0]++
				case "generation":
					f.p.Control.Generation++
				case "map":
					f.p.Map++
				}
				f.mu.Unlock()
				return &navigation.PathResult{Found: true, Points: []navigation.Point3D{a, b}, Collision: &pathfinding.CollisionCheck{State: "clear"}}, nil
			}
			h := c.start(1, navigation.Point3D{X: 11, Y: 10, Z: 1})
			r := controlledResult(t, c, h["id"].(int))
			if r["ok"] != false {
				t.Fatal(r)
			}
			f.mu.Lock()
			defer f.mu.Unlock()
			if len(f.sent) != 0 {
				t.Fatal("stale planner dispatched", f.sent)
			}
		})
	}
}

func TestControlledWalkPreservesPreparedCorner(t *testing.T) {
	c, f := newControlledFixture(t)
	f.prepare = func(_ context.Context, _ uint32, a, b navigation.Point3D) (*navigation.PathResult, error) {
		return &navigation.PathResult{Found: true, Points: []navigation.Point3D{a, {X: b.X, Y: a.Y, Z: a.Z}, b}, Collision: &pathfinding.CollisionCheck{State: "clear"}}, nil
	}
	h := c.start(1, navigation.Point3D{X: 10.5, Y: 10.5, Z: 1})
	r := controlledResult(t, c, h["id"].(int))
	if r["ok"] != true {
		t.Fatal(r)
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	corner := false
	for _, p := range f.positions {
		if p[0] == 10.5 && p[1] == 10 {
			corner = true
		}
		if p[0] < 10.499 && p[1] > 10.001 {
			t.Fatal("cut a checked corner", p)
		}
	}
	if !corner {
		t.Fatal("checked corner never transmitted", f.positions)
	}
}
func TestControlledWalkActualLuaTaskAndInactiveCleanup(t *testing.T) {
	b := controlledSpellFixture(t)
	c, f := newControlledFixture(t)
	b.setupControlledWalking()
	actual := b.controlledWalks
	actual.backend = c.backend
	if _, e := b.lua.Eval(`done=false;task.spawn("walk",function() outcome=await(pet.move_to(10.4,10,1),3);done=true end)`); e != nil {
		t.Fatal(e)
	}
	until := time.Now().Add(3 * time.Second)
	for time.Now().Before(until) {
		b.lua.CallTick()
		v, e := b.lua.Eval(`return done`)
		if e != nil {
			t.Fatal(e)
		}
		if v == true {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	if _, e := b.lua.Eval(`assert(done and outcome.ok, json.encode(outcome));assert(outcome.data.unit=="99" and outcome.data.position.x>10.39)`); e != nil {
		t.Fatal(e)
	}
	if _, e := b.lua.Eval(`task.spawn("cancel_walk",function() h=pet.move_to(25,10,1);wait(20) end)`); e != nil {
		t.Fatal(e)
	}
	b.lua.CallTick()
	if _, e := b.lua.Eval(`task.stop(2)`); e != nil {
		t.Fatal(e)
	}
	until = time.Now().Add(time.Second)
	for time.Now().Before(until) {
		actual.mu.Lock()
		empty := actual.active == nil
		actual.mu.Unlock()
		if empty {
			break
		}
		time.Sleep(5 * time.Millisecond)
	}
	actual.mu.Lock()
	pending := actual.active != nil
	actual.mu.Unlock()
	if pending {
		t.Fatal("task stop left a controlled walk active")
	}
	_ = f
}

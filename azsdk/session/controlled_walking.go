package session

import (
	"context"
	"errors"
	"fmt"
	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/movement"
	"github.com/pthm/leeroy/azsdk/navigation"
	"github.com/pthm/leeroy/azsdk/pathfinding"
	"github.com/pthm/leeroy/azsdk/script"
	"github.com/pthm/leeroy/azsdk/simtime"
	"github.com/pthm/leeroy/azsdk/types"
	"math"
	"sync"
	"time"
)

type controlledWalkBackend struct {
	pose    func() (client.ControlledPose, error)
	ready   func(client.PetControl) bool
	prepare func(context.Context, uint32, navigation.Point3D, navigation.Point3D) (*navigation.PathResult, error)
	send    func(client.PetControl, uint16, [4]float32, time.Time, func() bool) error
}
type controlledWalk struct {
	id, task int
	state    client.ControlledPose
	dest     navigation.Point3D
	ctx      context.Context
	cancel   context.CancelFunc
	reason   string
	done     chan struct{}
}
type controlledWalks struct {
	mu      sync.Mutex
	active  *controlledWalk
	closed  bool
	backend controlledWalkBackend
	reqs    *script.Requests
}

func (c *controlledWalks) start(task int, d navigation.Point3D) map[string]any {
	args := map[string]any{"x": d.X, "y": d.Y, "z": d.Z, "task_id": task}
	fail := func(code, msg string) map[string]any {
		return c.reqs.Now(script.Spec{Op: "pet.move_to", Args: args}, script.Fail(code, msg, nil))
	}
	if task == 0 {
		return fail("task_required", "controlled walking requires a running task")
	}
	for _, v := range []float32{d.X, d.Y, d.Z} {
		if math.IsNaN(float64(v)) || math.IsInf(float64(v), 0) {
			return c.reqs.Now(script.Spec{Op: "pet.move_to"}, script.Fail("invalid_arguments", "finite destination required", nil))
		}
	}
	p, err := c.backend.pose()
	if err != nil {
		return fail("not_available", err.Error())
	}
	if !c.backend.ready(p.Control) {
		return fail("control_lost", "matching control and bar required")
	}
	a := navigation.Point3D{X: p.Position[0], Y: p.Position[1], Z: p.Position[2]}
	if a.DistanceTo(d) > 120 {
		return fail("move_limit", "controlled walking is limited to 120 yards")
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.closed {
		return fail("session_closed", "session closed")
	}
	if c.active != nil {
		return fail("movement_busy", "a controlled walk is already owned")
	}
	args["unit"], args["control_generation"] = types.GUID(p.Control.GUID), p.Control.Generation
	h := c.reqs.Start(script.Spec{Op: "pet.move_to", Args: args, Timeout: time.Hour})
	ctx, cancel := context.WithCancel(context.Background())
	w := &controlledWalk{id: h["id"].(int), task: task, state: p, dest: d, ctx: ctx, cancel: cancel, done: make(chan struct{})}
	c.active = w
	go c.run(w, a)
	return h
}
func (c *controlledWalks) valid(w *controlledWalk) bool {
	if w.ctx.Err() != nil || !c.backend.ready(w.state.Control) {
		return false
	}
	p, err := c.backend.pose()
	return err == nil && p.Map == w.state.Map && samePetControl(p.Control, w.state.Control)
}
func (c *controlledWalks) reason(w *controlledWalk, fallback string) string {
	c.mu.Lock()
	defer c.mu.Unlock()
	if w.reason != "" {
		return w.reason
	}
	return fallback
}
func (c *controlledWalks) finish(w *controlledWalk, o *script.Outcome) {
	c.mu.Lock()
	if c.active == w {
		c.active = nil
	}
	c.mu.Unlock()
	w.cancel()
	c.reqs.Resolve(w.id, o)
	close(w.done)
}
func (c *controlledWalks) cancelTask(task int, reason string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if w := c.active; w != nil && w.task == task {
		w.reason = reason
		w.cancel()
	}
}
func (c *controlledWalks) stop(task int) *script.Outcome {
	c.mu.Lock()
	defer c.mu.Unlock()
	w := c.active
	if w == nil {
		return script.Ok(nil)
	}
	if w.task != task {
		return script.Fail("movement_busy", "another task owns this controlled walk", nil)
	}
	w.reason = "cancelled"
	w.cancel()
	return script.Ok(nil)
}
func (c *controlledWalks) close() {
	c.mu.Lock()
	c.closed = true
	var done chan struct{}
	if w := c.active; w != nil {
		w.reason = "session_closed"
		w.cancel()
		done = w.done
	}
	c.mu.Unlock()
	if done != nil {
		select {
		case <-done:
		case <-time.After(5 * time.Second):
		}
	}
}

func controlledRouteOK(r *navigation.PathResult, a, b navigation.Point3D) bool {
	if r == nil || !r.Found || r.Partial || len(r.Points) < 2 || r.Collision == nil || r.Collision.State != "clear" || len(r.Jumps) != 0 {
		return false
	}
	for _, v := range r.Swimming {
		if v {
			return false
		}
	}
	if a.DistanceTo(r.Points[0]) > 0.5 || b.DistanceTo(r.Points[len(r.Points)-1]) > 0.5 {
		return false
	}
	total := float32(0)
	for i, v := range r.Points {
		for _, n := range []float32{v.X, v.Y, v.Z} {
			if math.IsNaN(float64(n)) || math.IsInf(float64(n), 0) {
				return false
			}
		}
		if i > 0 {
			total += v.DistanceTo(r.Points[i-1])
		}
	}
	return total <= 256
}
func (c *controlledWalks) run(w *controlledWalk, a navigation.Point3D) {
	fail := func(code, msg string) { c.finish(w, script.Fail(c.reason(w, code), msg, nil)) }
	stopOwned := func(at *[4]float32) {
		if p, e := c.backend.pose(); e == nil && p.Map == w.state.Map && samePetControl(p.Control, w.state.Control) {
			if at != nil {
				p.Position = *at
			}
			_ = c.backend.send(w.state.Control, client.MsgMoveStop, p.Position, simtime.Now(), nil)
		}
	}
	ctx, cancel := context.WithTimeout(w.ctx, 5*time.Second)
	route, err := c.backend.prepare(ctx, w.state.Map, a, w.dest)
	cancel()
	if w.ctx.Err() != nil {
		fail("cancelled", "controlled walk cancelled during planning")
		return
	}
	if err != nil {
		code := "route_unavailable"
		var blocked *pathfinding.TraversalError
		if errors.Is(err, context.DeadlineExceeded) {
			code = "route_timeout"
		} else if errors.As(err, &blocked) {
			code = "route_blocked"
			if blocked.Check.State == "unknown" {
				code = "collision_unavailable"
			}
		}
		fail(code, err.Error())
		return
	}
	if !controlledRouteOK(route, a, w.dest) {
		fail("route_blocked", "a complete strict grounded route with <=0.5 yard projection is required")
		return
	}
	if !c.valid(w) {
		fail("control_lost", "grant/bar/map changed during planning")
		return
	}
	current, err := c.backend.pose()
	if err != nil || a.DistanceTo(navigation.Point3D{X: current.Position[0], Y: current.Position[1], Z: current.Position[2]}) > 0.25 {
		fail("route_stale", "controlled origin changed while preparing the route")
		return
	}
	sender := &controlledWalkSender{send: c.backend.send, state: w.state.Control, valid: func() bool { return w.ctx.Err() == nil && c.backend.ready(w.state.Control) }}
	controller := movement.NewMovementController(sender, w.state.Speed, nil, movement.DefaultMovementConfig())
	controller.SpeedFunc = func(bool) float32 {
		p, e := c.backend.pose()
		if e != nil {
			return 0
		}
		return p.Speed
	}
	start := simtime.Now()
	controller.SetPreparedRoute(route, start, w.state.Position[3], w.state.Map)
	deadline := start.Add(60 * time.Second)
	ticker := simtime.NewTicker(100 * time.Millisecond)
	defer ticker.Stop()
	for {
		now := simtime.Now()
		if !c.valid(w) || !now.Before(deadline) {
			// Never stop a replacement grant or another request's mover. On a task
			// cancellation, only the still-current exact unit may get its final stop.
			var stopAt *[4]float32
			if w.ctx.Err() != nil || !now.Before(deadline) {
				if p, e := c.backend.pose(); e == nil && (!sender.sent || navigationPoint(p.Position).DistanceTo(navigationPoint(sender.last)) <= 0.25) {
					// Compute this instant's checked path pose without sending
					// another forward frame after cancellation.
					sender.err = client.ErrControlledLost
					controller.Update(now)
					x, y, z, o := controller.CurrentPosition()
					q := [4]float32{x, y, z, o}
					stopAt = &q
				}
			}
			stopOwned(stopAt)
			code := "control_lost"
			if !now.Before(deadline) {
				code = "timeout"
			}
			fail(code, "controlled walk cancelled, expired or lost its grant")
			return
		}
		if sender.sent {
			p, e := c.backend.pose()
			if e != nil || navigationPoint(p.Position).DistanceTo(navigationPoint(sender.last)) > 0.25 {
				stopOwned(nil)
				fail("route_stale", "a fresh controlled pose invalidated the active route")
				return
			}
		}
		controller.Update(now)
		if sender.err != nil {
			x, y, z, o := controller.CurrentPosition()
			q := [4]float32{x, y, z, o}
			stopOwned(&q)
			fail("movement_failed", sender.err.Error())
			return
		}
		if !controller.IsMoving() {
			p, e := c.backend.pose()
			if e != nil {
				fail("control_lost", e.Error())
				return
			}
			endpoint := route.Points[len(route.Points)-1]
			final := navigation.Point3D{X: p.Position[0], Y: p.Position[1], Z: p.Position[2]}
			if final.DistanceTo(endpoint) > 0.1 {
				fail("stuck", "final controlled stop did not reach the prepared endpoint")
				return
			}
			c.finish(w, script.Ok(types.ControlledMoveDone{Unit: types.GUID(w.state.Control.GUID), ControlGeneration: w.state.Control.Generation, Position: walkPosition(p.Position, w.state.Map), Endpoint: types.Position{X: float64(endpoint.X), Y: float64(endpoint.Y), Z: float64(endpoint.Z), Map: w.state.Map}, Distance: float64(final.DistanceTo(w.dest)), Source: "client_movement_sent"}))
			return
		}
		select {
		case <-w.ctx.Done():
		case <-ticker.C:
		}
	}
}
func walkPosition(p [4]float32, m uint32) types.Position {
	o := float64(p[3])
	return types.Position{X: float64(p[0]), Y: float64(p[1]), Z: float64(p[2]), O: &o, Map: m}
}

type controlledWalkSender struct {
	send  func(client.PetControl, uint16, [4]float32, time.Time, func() bool) error
	state client.PetControl
	valid func() bool
	err   error
	last  [4]float32
	sent  bool
}

func (s *controlledWalkSender) packet(op uint16, t time.Time, x, y, z, o float32) {
	if s.err == nil {
		s.err = s.send(s.state, op, [4]float32{x, y, z, o}, t, s.valid)
		if s.err == nil {
			s.last = [4]float32{x, y, z, o}
			s.sent = true
		}
	}
}
func navigationPoint(p [4]float32) navigation.Point3D {
	return navigation.Point3D{X: p[0], Y: p[1], Z: p[2]}
}
func (s *controlledWalkSender) MoveStartForward(t time.Time, x, y, z, o float32) {
	s.packet(client.MsgMoveStartForward, t, x, y, z, o)
}
func (s *controlledWalkSender) MoveStop(t time.Time, x, y, z, o float32) {
	s.packet(client.MsgMoveStop, t, x, y, z, o)
}
func (s *controlledWalkSender) SetFacing(t time.Time, x, y, z, o float32) {
	s.packet(client.MsgMoveSetFacing, t, x, y, z, o)
}
func (s *controlledWalkSender) SetFacingMoving(t time.Time, x, y, z, o float32) {
	s.SetFacing(t, x, y, z, o)
}
func (s *controlledWalkSender) SendHeartbeat(t time.Time, x, y, z, o float32) {
	s.packet(client.MsgMoveHeartbeat, t, x, y, z, o)
}
func (s *controlledWalkSender) SendMovementHeartbeat(t time.Time, x, y, z, o float32) {
	s.SendHeartbeat(t, x, y, z, o)
}
func (s *controlledWalkSender) SendMovementHeartbeatWithJump(time.Time, float32, float32, float32, float32, uint32, float32, float32, float32, float32) {
	s.err = fmt.Errorf("controlled jumping unsupported")
}
func (s *controlledWalkSender) SendFallLand(time.Time, float32, float32, float32, float32) {
	s.err = fmt.Errorf("controlled falling unsupported")
}
func (s *controlledWalkSender) SendRouteJump(time.Time, float32, float32, float32, float32, float32, float32, float32) {
	s.err = fmt.Errorf("controlled jumping unsupported")
}

func (b *Bot) setupControlledWalking() {
	e := b.lua
	c := &controlledWalks{reqs: e.Reqs, backend: controlledWalkBackend{pose: b.world.ControlledPosition, ready: func(s client.PetControl) bool { return b.petActionCurrent(s) }, send: b.world.SendControlledMovement, prepare: func(ctx context.Context, m uint32, a, d navigation.Point3D) (*navigation.PathResult, error) {
		n, ok := b.nav.(interface {
			ControlledPathContext(context.Context, uint32, navigation.Point3D, navigation.Point3D) (*navigation.PathResult, error)
		})
		if !ok {
			return nil, fmt.Errorf("strict controlled navigation unavailable")
		}
		return n.ControlledPathContext(ctx, m, a, d)
	}}}
	b.controlledWalks = c
	inactive, closeSession := e.OnTaskInactive, e.OnClose
	e.OnTaskInactive = func(id int, reason string) {
		if inactive != nil {
			inactive(id, reason)
		}
		c.cancelTask(id, reason)
	}
	e.OnClose = func() {
		c.close()
		if closeSession != nil {
			closeSession()
		}
	}
	e.Func("pet.move_to", "(x, y, z) → Request<ControlledMoveDone>", "explicit task-owned possessed-creature walking only; strict grounded prepared route, no jumps/swimming/shortcuts. Completes after the full route and final stop transmission, not server acknowledgement. Refuses another active walk, changed grant/bar/map and >0.5yd projection. Planning <=5 real seconds; walking <=60 game seconds. Task inactivity cancels only its walk", func(x, y, z float32) map[string]any {
		id, _, _ := e.CurrentTaskIdentity()
		return c.start(id, navigation.Point3D{X: x, Y: y, Z: z})
	})
	e.Func("pet.move_stop", "() → Request", "cancel only this task's controlled walk; a cancellation stop is sent only while its exact grant remains current", func() map[string]any {
		id, _, _ := e.CurrentTaskIdentity()
		return e.Reqs.Now(script.Spec{Op: "pet.move_stop"}, c.stop(id))
	})
	e.Func("pet.position", "() → ControlledPosition?", "possessed NPC pose separate from your body; source distinguishes cached server observation from locally sent movement, neither confirms server arrival", func() *types.ControlledPosition {
		p, err := b.world.ControlledPosition()
		if err != nil {
			return nil
		}
		return &types.ControlledPosition{Unit: types.GUID(p.Control.GUID), ControlGeneration: p.Control.Generation, Position: walkPosition(p.Position, p.Map), Speed: float64(p.Speed), Moving: p.Flags&client.MoveFlagForward != 0, Source: p.Source}
	})
}

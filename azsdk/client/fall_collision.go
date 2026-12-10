package client

import (
	"context"
	"math"
	"time"
)

// FallSweepResult describes static body clearance. Fraction is the first contact
// on the supplied segment; Normal points from the surface toward the body.
// Unknown evidence never authorizes a new ballistic segment.
type FallSweepResult struct {
	State    string // clear, blocked, unknown
	Fraction float32
	Normal   [3]float32
	Reason   string
}

type FallSweepFunc func(context.Context, uint32, [3]float32, [3]float32) FallSweepResult

const (
	fallSweepBudget = 60 * time.Millisecond // real time, shared by every sweep in one tick
	fallArcStep     = 50 * time.Millisecond // game time; bounds parabola chord error to 0.007 yd
	fallArcSteps    = 256
	fallContacts    = 8
	fallSkin        = float32(0.02)
)

// SetFallSweepFunc connects static WMO/M2 body collision to client physics.
// A client without a provider retains its legacy ground-only behavior. Once a
// fall uses collision, removal/unavailability of its provider holds the last
// checked pose rather than treating missing geometry as clear.
func (w *WorldClient) SetFallSweepFunc(sweep FallSweepFunc) {
	w.moveMu.Lock()
	w.fallSweep, w.fallSweepVersion = sweep, w.fallSweepVersion+1
	w.moveMu.Unlock()
}

type fallMotion struct {
	origin, velocity [3]float32 // upward-positive Z velocity at the current leg's origin
	leg, checked     time.Duration
	unknown          string
}

func fallSpeed(vz, t, terminal float32) float32 {
	if vz >= terminal {
		return vz
	}
	return min(vz+float32(gravity)*t, terminal)
}

func (m fallMotion) at(elapsed time.Duration, terminal float32) ([3]float32, [3]float32) {
	t := float32((elapsed - m.leg).Seconds())
	p := [3]float32{m.origin[0] + m.velocity[0]*t, m.origin[1] + m.velocity[1]*t, m.origin[2] - fallDrop(-m.velocity[2], t, terminal)}
	v := [3]float32{m.velocity[0], m.velocity[1], -fallSpeed(-m.velocity[2], t, terminal)}
	return p, v
}

func finiteFall(v float32) bool { return !math.IsNaN(float64(v)) && !math.IsInf(float64(v), 0) }

type fallAdvance struct {
	motion           fallMotion
	position         [3]float32
	contact, support bool
	initialOverlap   bool
	unknown          string
}

// advanceFall sweeps consecutive short pieces of the arc, including a delayed
// tick's intervening apex. A hit clips velocity into its tangent plane; gravity
// continues after a wall or ceiling. No caller-supplied hit position is trusted.
func advanceFall(ctx context.Context, sweep FallSweepFunc, mapID uint32, motion fallMotion, position [3]float32, elapsed time.Duration, terminal float32) fallAdvance {
	out := fallAdvance{motion: motion, position: position}
	contacts := 0
	for steps := 0; out.motion.checked < elapsed && steps < fallArcSteps; steps++ {
		if ctx.Err() != nil || sweep == nil {
			out.unknown = "collision unavailable or deadline expired"
			break
		}
		end := min(elapsed, out.motion.checked+fallArcStep)
		p, _ := out.motion.at(end, terminal)
		valid := true
		for _, value := range p {
			valid = valid && finiteFall(value)
		}
		if !valid {
			out.unknown = "non-finite ballistic pose"
			break
		}
		hit := sweep(ctx, mapID, out.position, p)
		if ctx.Err() != nil {
			out.unknown = ctx.Err().Error()
			break
		}
		if hit.State == "clear" {
			out.position, out.motion.checked = p, end
			continue
		}
		if hit.State != "blocked" {
			out.unknown = "collision unavailable: " + hit.Reason
			break
		}
		n := hit.Normal
		length := float32(math.Sqrt(float64(n[0]*n[0] + n[1]*n[1] + n[2]*n[2])))
		if !finiteFall(hit.Fraction) || hit.Fraction < 0 || hit.Fraction > 1 || !finiteFall(length) || length < 0.5 {
			out.unknown = "invalid collision contact"
			break
		}
		for i := range n {
			n[i] /= length
		}
		at := out.motion.checked + time.Duration(float64(end-out.motion.checked)*float64(hit.Fraction))
		_, velocity := out.motion.at(at, terminal)
		for i := range p {
			p[i] = out.position[i] + (p[i]-out.position[i])*hit.Fraction + n[i]*fallSkin
		}
		out.position, out.contact = p, true
		out.motion.checked = at
		if n[2] >= 0.65 && velocity[2] <= 0 {
			out.support, out.initialOverlap = true, hit.Fraction < 0.00001
			break
		}
		into := velocity[0]*n[0] + velocity[1]*n[1] + velocity[2]*n[2]
		if into < 0 {
			for i := range velocity {
				velocity[i] -= into * n[i]
			}
		}
		out.motion.origin, out.motion.velocity, out.motion.leg = p, velocity, at
		contacts++
		if contacts >= fallContacts {
			out.unknown = "collision contact limit"
			break
		}
	}
	if out.motion.checked < elapsed && !out.support && out.unknown == "" {
		out.unknown = "ballistic step limit"
	}
	return out
}

func (w *WorldClient) stepFallWithCollision(now time.Time) bool {
	w.moveMu.Lock()
	f := w.fall
	if f == nil {
		w.moveMu.Unlock()
		return false
	}
	old := *f
	previous := [3]float32{w.posX, w.posY, w.posZ}
	mapID, state, ground, sweep, version := w.mapID, w.moveState, w.ground, w.fallSweep, w.fallSweepVersion
	terminal := float32(terminalSpeed)
	if state&moveFlagFallingSlow != 0 {
		terminal = safeFallSpeed
	}
	motion := fallMotion{origin: [3]float32{f.x, f.y, f.z}, velocity: [3]float32{f.cos * f.xy, f.sin * f.xy, -f.vz}}
	if f.motion != nil {
		motion = *f.motion
	} else if f.elapsed > 0 {
		// Attaching a navigator during an existing fall must not replay its
		// launch-to-current interval from the newer position.
		_, velocity := motion.at(f.elapsed, terminal)
		motion.origin, motion.velocity, motion.leg, motion.checked = previous, velocity, f.elapsed, f.elapsed
	}
	w.moveMu.Unlock()
	elapsed := max(old.elapsed, now.Sub(old.start))
	ctx, cancel := context.WithTimeout(context.Background(), fallSweepBudget)
	step := advanceFall(ctx, sweep, mapID, motion, previous, elapsed, terminal)
	cancel()
	_, velocity := step.motion.at(step.motion.checked, terminal)
	landed := step.support && !step.initialOverlap
	// Keep the existing floor provider, once per tick. Do not invent a floor at
	// take-off height in collision mode or snap up through an overhead floor.
	if ground != nil && (step.support || step.motion.checked > motion.checked || step.unknown == "") {
		floor, ok := ground(mapID, step.position[0], step.position[1], max(previous[2], step.position[2]))
		if ok && finiteFall(floor) {
			if step.support && math.Abs(float64(floor-step.position[2])) <= 0.35 {
				step.position[2], landed = floor, true
			} else if !step.support && velocity[2] < 0 && step.position[2] <= floor && floor <= max(previous[2], step.position[2])+0.05 {
				step.position[2], landed = floor, true
			}
		}
	}
	w.moveMu.Lock()
	defer w.moveMu.Unlock()
	if w.fall != f || w.mapID != mapID || w.fallSweepVersion != version || f.elapsed != old.elapsed ||
		w.posX != previous[0] || w.posY != previous[1] || w.posZ != previous[2] {
		return w.fall != nil // a server correction/new fall owns the newer pose
	}
	f.elapsed = elapsed
	if landed {
		w.fall = nil
		w.setPositionLocked(step.position[0], step.position[1], step.position[2], w.orientation)
		if err := w.sendMovementLockedAt(MsgMoveFallLand, f.held, getMSTime()); err != nil {
			w.logAt(LogDebug, "MSG_MOVE_FALL_LAND send: %v", err)
		}
		return false
	}
	changedUnknown := step.unknown != motion.unknown
	step.motion.unknown = step.unknown
	f.motion = &step.motion
	if step.contact {
		// Express the post-contact velocity on the original packet fall clock;
		// ACK counter, elapsed time and fall lifetime are never restarted.
		f.xy = float32(math.Hypot(float64(velocity[0]), float64(velocity[1])))
		if f.xy > 0 {
			f.cos, f.sin = velocity[0]/f.xy, velocity[1]/f.xy
		}
		down := -velocity[2]
		f.vz = down
		if down < terminal {
			f.vz -= float32(gravity) * float32(step.motion.checked.Seconds())
		}
	}
	w.setPositionLocked(step.position[0], step.position[1], step.position[2], w.orientation)
	if changedUnknown && step.unknown != "" {
		w.logAt(LogDebug, "fall collision: %s", step.unknown)
	}
	if step.contact || changedUnknown || now.Sub(f.lastSent) >= fallBeat {
		f.lastSent = now
		if err := w.sendMovementLockedAt(MsgMoveHeartbeat, f.held, getMSTime()); err != nil {
			w.logAt(LogDebug, "fall heartbeat send: %v", err)
		}
	}
	return true
}

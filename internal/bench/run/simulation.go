package run

import (
	"encoding/json"
	"fmt"
	"math"

	"github.com/pthm/leeroy/azsdk/types"
	"github.com/pthm/leeroy/runfiles"
)

// Record the speed reported by the running clients, including old 1x daemons.
// The benchmark's time limit and judge remain on real time, as do model calls.
func (r *Runner) recordSimulationSpeed(resume bool) error {
	speed := 0.0
	for _, p := range r.players {
		if p.state != types.JudgeReady {
			continue
		}
		raw, err := eval(r.ctx, p.port, `return type(simulation_speed) == "function" and simulation_speed() or 1`)
		var got float64
		if err != nil {
			return fmt.Errorf("%s: simulation speed: %w", p.a.Char, err)
		}
		if json.Unmarshal(raw, &got) != nil || math.IsNaN(got) || got < 0.1 || got > 10 {
			return fmt.Errorf("%s: invalid simulation speed %s", p.a.Char, raw)
		}
		if speed != 0 && speed != got {
			return fmt.Errorf("sessions have different simulation speeds: %gx and %gx", speed, got)
		}
		speed = got
	}
	if speed == 0 {
		speed = 1
	}
	if resume {
		m, err := r.f().ReadManifest()
		if err != nil {
			return err
		}
		previous := m.SimulationSpeed
		if previous == 0 {
			previous = 1
		}
		if previous != speed {
			return fmt.Errorf("run used %gx but server is at %gx; resume at the original speed or start a new run", previous, speed)
		}
	}
	r.manifest(func(m *runfiles.Manifest) { m.SimulationSpeed = speed })
	r.logf("simulation speed: %gx (benchmark clock: real time)", speed)
	return nil
}

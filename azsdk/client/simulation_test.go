package client

import (
	"encoding/binary"
	"fmt"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/simtime"
)

func TestScaledMovementAndCooldown(t *testing.T) {
	if os.Getenv("LEEROY_CLIENT_CLOCK_TEST") == "" {
		for _, speed := range []float64{0.1, 0.5, 1, 2, 10} {
			t.Run(fmt.Sprint(speed), func(t *testing.T) {
				file := filepath.Join(t.TempDir(), "clock.state")
				now := time.Now().UnixNano()
				if err := os.WriteFile(file, fmt.Appendf(nil, "LEEROY_SIM_CLOCK_V1 %g %d %d\n", speed, now, now), 0o600); err != nil {
					t.Fatal(err)
				}
				cmd := exec.Command(os.Args[0], "-test.run=^TestScaledMovementAndCooldown$")
				cmd.Env = append(os.Environ(), "LEEROY_CLIENT_CLOCK_TEST=1", "LEEROY_SIM_CLOCK="+file, fmt.Sprintf("LEEROY_SIM_SPEED=%g", speed))
				if output, err := cmd.CombinedOutput(); err != nil {
					t.Fatalf("scaled client: %v\n%s", err, output)
				}
			})
		}
		return
	}
	if err := simtime.ConfigureFromEnv(); err != nil {
		t.Fatal(err)
	}
	w := NewWorldClient("clock", nil, nil)
	w.charGUID = 7
	packet := make([]byte, 17)
	binary.LittleEndian.PutUint64(packet, 7)
	binary.LittleEndian.PutUint32(packet[9:], 133)
	binary.LittleEndian.PutUint32(packet[13:], 300)
	w.handleSpellCooldown(packet)
	start := simtime.Now()
	var spline selfSpline
	spline.set([][3]float32{{0, 0, 0}, {10, 0, 0}}, time.Second)
	object := &WorldObject{IsMoving: true, MoveStartTime: start, MoveDuration: time.Second, DestX: 10}
	simtime.Sleep(400 * time.Millisecond)
	if !simtime.Now().After(w.cooldowns[133].ExpiresAt) {
		t.Fatal("server cooldown did not expire in game time")
	}
	// Scheduler pauses between independent clock reads are valid elapsed time.
	// Bracket each position query and use one instant for both timestamp values.
	checkPosition := func(label string, began time.Time, read func() (float32, bool)) {
		t.Helper()
		before := simtime.Now()
		x, ok := read()
		after := simtime.Now()
		at := func(when time.Time) float64 { return math.Min(10, math.Max(0, when.Sub(began).Seconds()*10)) }
		low, high := at(before), at(after)
		if !ok || float64(x) < low-0.001 || float64(x) > high+0.001 {
			t.Fatalf("game-time %s position=%g, want within [%g,%g]", label, x, low, high)
		}
	}
	checkPosition("spline", spline.start, func() (float32, bool) {
		position, _, ok := spline.at()
		return position[0], ok
	})
	checkPosition("object", object.MoveStartTime, func() (float32, bool) {
		x, _, _ := object.InterpolatedPosition()
		return x, true
	})
	stampAt := simtime.Now()
	elapsedMS := stampAt.Sub(start).Seconds() * 1000
	if ms := float64(movementMSTime(stampAt) - movementMSTime(start)); math.Abs(ms-elapsedMS) > 2 {
		t.Fatalf("movement packet timestamp did not follow game time: %gms, want %gms", ms, elapsedMS)
	}
}

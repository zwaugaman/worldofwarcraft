package session

import (
	"fmt"
	"github.com/pthm/leeroy/azsdk/navigation"
	"github.com/pthm/leeroy/azsdk/simtime"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"testing"
	"time"
)

func TestControlledWalkGameClock(t *testing.T) {
	if os.Getenv("CONTROLLED_WALK_CLOCK_CHILD") == "" {
		for _, speed := range []float64{0.1, 1, 8} {
			t.Run(fmt.Sprint(speed), func(t *testing.T) {
				clock := filepath.Join(t.TempDir(), "clock.state")
				stamp := time.Now().UnixNano()
				if e := os.WriteFile(clock, fmt.Appendf(nil, "LEEROY_SIM_CLOCK_V1 %g %d %d\n", speed, stamp, stamp), 0600); e != nil {
					t.Fatal(e)
				}
				cmd := exec.Command(os.Args[0], "-test.run=^TestControlledWalkGameClock$", "-test.timeout=10s")
				cmd.Env = append(os.Environ(), "CONTROLLED_WALK_CLOCK_CHILD=1", "LEEROY_SIM_CLOCK="+clock, fmt.Sprintf("LEEROY_SIM_SPEED=%g", speed))
				if out, e := cmd.CombinedOutput(); e != nil {
					t.Fatalf("clock %g: %v\n%s", speed, e, out)
				}
			})
		}
		return
	}
	if e := simtime.ConfigureFromEnv(); e != nil {
		t.Fatal(e)
	}
	c, _ := newControlledFixture(t)
	began := time.Now()
	h := c.start(1, navigation.Point3D{X: 10.4, Y: 10, Z: 1})
	r := controlledResult(t, c, h["id"].(int))
	if r["ok"] != true {
		t.Fatal(r)
	}
	speed, _ := strconv.ParseFloat(os.Getenv("LEEROY_SIM_SPEED"), 64)
	if time.Since(began) < time.Duration(.06/speed*float64(time.Second)) {
		t.Fatal("completed before walking the route at native speed")
	}
}

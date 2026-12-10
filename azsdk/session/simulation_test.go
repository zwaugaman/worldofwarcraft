package session

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/navigation"
	"github.com/pthm/leeroy/azsdk/simtime"
)

type clockBudgetNavigator struct {
	navigation.Navigator
	remaining time.Duration
}

func (n *clockBudgetNavigator) InLineOfSight(uint32, navigation.Point3D, navigation.Point3D) (bool, bool) {
	return true, true
}

func (n *clockBudgetNavigator) FindPathContext(ctx context.Context, _ uint32, from, to navigation.Point3D) (*navigation.PathResult, error) {
	deadline, _ := ctx.Deadline()
	n.remaining = time.Until(deadline)
	return &navigation.PathResult{Found: true, Points: []navigation.Point3D{from, to}}, nil
}

func TestReachBudgetUsesRealTime(t *testing.T) {
	if os.Getenv("LEEROY_REACH_CLOCK_TEST") == "" {
		for _, speed := range []float64{0.1, 10} {
			t.Run(fmt.Sprint(speed), func(t *testing.T) {
				file := filepath.Join(t.TempDir(), "clock")
				now := time.Now()
				raw := fmt.Sprintf("LEEROY_SIM_CLOCK_V1 %g %d %d\n", speed, now.UnixNano(), now.Add(time.Hour).UnixNano())
				if err := os.WriteFile(file, []byte(raw), 0o600); err != nil {
					t.Fatal(err)
				}
				cmd := exec.Command(os.Args[0], "-test.run=^TestReachBudgetUsesRealTime$")
				cmd.Env = append(os.Environ(), "LEEROY_REACH_CLOCK_TEST=1", "LEEROY_SIM_CLOCK="+file, fmt.Sprintf("LEEROY_SIM_SPEED=%g", speed))
				if output, err := cmd.CombinedOutput(); err != nil {
					t.Fatalf("pathfinding budget: %v\n%s", err, output)
				}
			})
		}
		return
	}
	if err := simtime.ConfigureFromEnv(); err != nil {
		t.Fatal(err)
	}
	b := testBot()
	defer b.lua.Close()
	nav := &clockBudgetNavigator{}
	b.nav = nav
	b.newReach().of(42, 10, 0, 0, 1.5)
	if nav.remaining < 20*time.Millisecond || nav.remaining > 80*time.Millisecond {
		t.Fatalf("60ms CPU budget became %v at %gx", nav.remaining, simtime.Speed())
	}
}

package script

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/simtime"
)

func TestSimulationClock(t *testing.T) {
	if os.Getenv("LEEROY_CLOCK_TEST_CHILD") == "" {
		for _, speed := range []float64{0.1, 0.5, 1, 2, 10} {
			t.Run(fmt.Sprint(speed), func(t *testing.T) {
				file := filepath.Join(t.TempDir(), "clock.state")
				now := time.Now().UnixNano()
				data := fmt.Sprintf("LEEROY_SIM_CLOCK_V1 %g %d %d\n", speed, now, now+int64(time.Hour))
				if err := os.WriteFile(file, []byte(data), 0o600); err != nil {
					t.Fatal(err)
				}
				cmd := exec.Command(os.Args[0], "-test.run=^TestSimulationClock$")
				cmd.Env = append(os.Environ(), "LEEROY_CLOCK_TEST_CHILD=1", "LEEROY_SIM_CLOCK="+file, "LEEROY_SIM_SPEED="+strconv.FormatFloat(speed, 'g', -1, 64))
				if output, err := cmd.CombinedOutput(); err != nil {
					t.Fatalf("scaled script: %v\n%s", err, output)
				}
			})
		}
		return
	}
	if err := simtime.ConfigureFromEnv(); err != nil {
		t.Fatal(err)
	}
	e := NewEngine(nolog, nil)
	t.Cleanup(e.Close)
	if _, err := e.Eval(`task.spawn("clock", function()
        local start = now()
        wait(0.4)
        events.emit("clock", {elapsed = now() - start})
    end)`); err != nil {
		t.Fatal(err)
	}
	start := time.Now()
	for time.Since(start) < simtime.RealDuration(400*time.Millisecond)+2*time.Second {
		e.CallTick()
		if events := e.Bus.Query(Query{Types: []string{"script.clock"}}); len(events) > 0 {
			real := time.Since(start)
			want := time.Duration(float64(400*time.Millisecond) / simtime.Speed())
			if real < want-20*time.Millisecond || real > want+200*time.Millisecond {
				t.Fatalf("sleep took %v at %gx; expected %v", real, simtime.Speed(), want)
			}
			data := events[0].Data.(map[string]any)
			if ms := data["elapsed"].(float64); ms < 390 || ms > 800 {
				t.Fatalf("Lua now() did not follow game time: %gms", ms)
			}
			if dt := time.Now().UnixMilli() - events[0].T; dt < -50 || dt > 1000 {
				t.Fatal("recording timestamp did not remain real time")
			}
			age, err := e.Eval(`local ev=events.query{types={"script.clock"},last=1}[1]; return now()-ev.t`)
			if err != nil || age.(float64) < 0 || age.(float64) > 1000 {
				t.Fatalf("Lua event time did not use the game clock: %v, %v", age, err)
			}
			if simtime.Speed() == 0.1 || simtime.Speed() == 10 {
				cpuStart := time.Now()
				_, err := e.Eval(`while true do end`)
				if elapsed := time.Since(cpuStart); err == nil || elapsed < 2500*time.Millisecond || elapsed > 5*time.Second {
					t.Fatalf("execution budget changed with simulation speed: elapsed=%v, error=%v", elapsed, err)
				}
			}
			return
		}
		time.Sleep(time.Millisecond)
	}
	t.Fatal("scaled script never completed")
}

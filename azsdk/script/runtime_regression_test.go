package script

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/simtime"
	lua "github.com/yuin/gopher-lua"
)

func TestRecordedEventTimeSurvivesSpeedChange(t *testing.T) {
	mode := os.Getenv("LEEROY_EVENT_HISTORY_TEST")
	dir := os.Getenv("LEEROY_EVENT_HISTORY_DIR")
	if mode == "" {
		dir = t.TempDir()
		for _, phase := range []string{"write", "read"} {
			now := time.Now().UnixNano()
			speed, game := 10.0, now+int64(time.Hour)
			if phase == "read" {
				raw, err := os.ReadFile(filepath.Join(dir, "expected"))
				if err != nil {
					t.Fatal(err)
				}
				expected, err := strconv.ParseInt(string(raw), 10, 64)
				if err != nil {
					t.Fatal(err)
				}
				speed, game = 0.1, expected*int64(time.Millisecond)+int64(2*time.Second)
			}
			clock := filepath.Join(dir, "clock")
			if err := os.WriteFile(clock, fmt.Appendf(nil, "LEEROY_SIM_CLOCK_V1 %g %d %d\n", speed, now, game), 0600); err != nil {
				t.Fatal(err)
			}
			cmd := exec.Command(os.Args[0], "-test.run=^TestRecordedEventTimeSurvivesSpeedChange$")
			cmd.Env = append(os.Environ(), "LEEROY_EVENT_HISTORY_TEST="+phase, "LEEROY_EVENT_HISTORY_DIR="+dir,
				"LEEROY_SIM_CLOCK="+clock, fmt.Sprintf("LEEROY_SIM_SPEED=%g", speed))
			if output, err := cmd.CombinedOutput(); err != nil {
				t.Fatalf("%s: %v\n%s", phase, err, output)
			}
		}
		return
	}
	if err := simtime.ConfigureFromEnv(); err != nil {
		t.Fatal(err)
	}
	bus := NewBus(filepath.Join(dir, "events.jsonl"))
	defer bus.Close()
	L := lua.NewState()
	defer L.Close()
	var ev Event
	if mode == "write" {
		ev = bus.Emit("retained", map[string]any{"message": "keep this game time"})
	} else {
		events := bus.Query(Query{Types: []string{"retained"}})
		if len(events) != 1 {
			t.Fatalf("history: %v", events)
		}
		ev = events[0]
	}
	got := int64(eventToLua(L, ev).(*lua.LTable).RawGetString("t").(lua.LNumber))
	if mode == "write" {
		if err := os.WriteFile(filepath.Join(dir, "expected"), fmt.Appendf(nil, "%d", got), 0600); err != nil {
			t.Fatal(err)
		}
	} else {
		raw, _ := os.ReadFile(filepath.Join(dir, "expected"))
		expected, _ := strconv.ParseInt(string(raw), 10, 64)
		if got != expected {
			t.Fatalf("historical game timestamp moved by %dms after 10x -> 0.1x restart: got=%d want=%d", got-expected, got, expected)
		}
	}
	if delta := time.Now().UnixMilli() - ev.T; delta < 0 || delta > 5000 {
		t.Fatalf("recording envelope stopped using real time: %dms", delta)
	}
}

func TestLuaTimersRejectOverflowAndNonfiniteValues(t *testing.T) {
	for _, call := range []string{"wait(%s)", "await(123,%s)", "events.wait('never',%s)"} {
		for _, value := range []string{"math.huge", "-math.huge", "0/0", "1e20"} {
			t.Run(fmt.Sprintf(call, value), func(t *testing.T) {
				e := NewEngine(nolog, nil)
				defer e.Close()
				if _, err := e.Eval("task.spawn('invalid_timer',function() " + fmt.Sprintf(call, value) + "; resumed=true end)"); err != nil {
					t.Fatal(err)
				}
				e.CallTick()
				e.CallTick()
				tasks := e.TasksHeld()
				if len(tasks) != 1 || tasks[0].State != "failed" || !strings.Contains(tasks[0].Error, "duration") {
					t.Fatalf("invalid timer was not rejected: %+v", tasks)
				}
			})
		}
	}
}

func TestRequestsStartedAfterCloseResolveAsClosed(t *testing.T) {
	r := NewRequests(NewBus(""))
	r.close()
	h := r.Start(Spec{Op: "late_action"})
	result := r.Result(h["id"].(int))
	if result["pending"] == true || result["ok"] != false {
		t.Fatalf("closed session accepted a dangling request: %v", result)
	}
	if result["error"].(map[string]any)["code"] != "session_closed" {
		t.Fatalf("closed session result: %v", result)
	}
}

package session

import (
	"context"
	"encoding/binary"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/simtime"
)

func sdk011HeartbeatBot(t *testing.T) *Bot {
	t.Helper()
	b := testBot()
	b.stopCh = make(chan struct{})
	t.Cleanup(b.lua.Close)
	t.Cleanup(b.world.Close)
	return b
}

func sdk011Wait(t *testing.T, done <-chan struct{}, message string) {
	t.Helper()
	select {
	case <-done:
	case <-time.After(3 * time.Second):
		t.Fatal(message)
	}
}

func TestSDK011KeepaliveHonorsReadyStop(t *testing.T) {
	for _, reason := range []string{"local", "bot", "connection"} {
		t.Run(reason, func(t *testing.T) {
			for range 12 {
				b := sdk011HeartbeatBot(t)
				var attempts atomic.Int32
				b.world.OnPacketSend = func(uint16, []byte) { attempts.Add(1) }
				heartbeat, ping := make(chan time.Time, 1), make(chan time.Time, 1)
				heartbeat <- time.Now()
				ping <- time.Now()
				stop := make(chan struct{})
				switch reason {
				case "local":
					close(stop)
				case "bot":
					close(b.stopCh)
				case "connection":
					b.world.Close()
				}
				done := make(chan struct{})
				go func() { defer close(done); b.keepaliveLoop(stop, heartbeat, ping) }()
				sdk011Wait(t, done, "ready stop was not acknowledged")
				if attempts.Load() != 0 {
					t.Fatal("sent after a stop already existed")
				}
			}
		})
	}
}

func TestSDK011KeepaliveMovementAndPingSequence(t *testing.T) {
	b := sdk011HeartbeatBot(t)
	stop, done := make(chan struct{}), make(chan struct{})
	heartbeat, ping := make(chan time.Time), make(chan time.Time)
	heartbeats, sequences := make(chan struct{}, 2), make(chan uint32, 2)
	b.world.OnPacketSend = func(op uint16, data []byte) {
		switch op {
		case client.MsgMoveHeartbeat:
			heartbeats <- struct{}{}
		case client.CmsgPing:
			sequences <- binary.LittleEndian.Uint32(data)
		}
	}
	b.isMoving = true
	go func() { defer close(done); b.keepaliveLoop(stop, heartbeat, ping) }()
	defer func() { close(stop); sdk011Wait(t, done, "worker did not stop") }()
	heartbeat <- time.Now()
	ping <- time.Now()
	select {
	case seq := <-sequences:
		if seq != 1 {
			t.Fatalf("first ping %d", seq)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("moving prevented ping")
	}
	select {
	case <-heartbeats:
		t.Fatal("idle heartbeat competed with movement")
	default:
	}
	b.movementMu.Lock()
	b.isMoving = false
	b.movementMu.Unlock()
	heartbeat <- time.Now()
	select {
	case <-heartbeats:
	case <-time.After(3 * time.Second):
		t.Fatal("idle heartbeat missing")
	}
	ping <- time.Now()
	select {
	case seq := <-sequences:
		if seq != 2 {
			t.Fatalf("second ping %d", seq)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("second ping missing")
	}
}

func TestSDK011KeepaliveStopDuringMovementLockWait(t *testing.T) {
	b := sdk011HeartbeatBot(t)
	var attempts atomic.Int32
	b.world.OnPacketSend = func(uint16, []byte) { attempts.Add(1) }
	stop, done := make(chan struct{}), make(chan struct{})
	heartbeat := make(chan time.Time)
	b.movementMu.Lock()
	go func() { defer close(done); b.keepaliveLoop(stop, heartbeat, nil) }()
	heartbeat <- time.Now() // receipt is the barrier; the worker next needs movementMu
	close(stop)
	b.movementMu.Unlock()
	sdk011Wait(t, done, "stop did not survive the movement lock wait")
	if attempts.Load() != 0 {
		t.Fatal("sent after stop while waiting on movement")
	}
}

// These are transport-service attempts, captured by the existing client hook.
// Complete on-wire framing/deadlines are proved separately in the client tests;
// no server, live character, login or native receipt is involved here.
func TestSDK011KeepaliveBlockedAI(t *testing.T) {
	if os.Getenv("LEEROY_SDK011_HEARTBEAT_PROBE") == "" {
		for _, speed := range []float64{0.5, 1, 4} {
			t.Run(fmt.Sprint(speed), func(t *testing.T) {
				clock := filepath.Join(t.TempDir(), "clock")
				now := time.Now()
				if err := os.WriteFile(clock, []byte(fmt.Sprintf("LEEROY_SIM_CLOCK_V1 %g %d %d\n", speed, now.UnixNano(), now.Add(time.Hour).UnixNano())), 0600); err != nil {
					t.Fatal(err)
				}
				ctx, cancel := context.WithTimeout(context.Background(), 75*time.Second)
				defer cancel()
				cmd := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestSDK011KeepaliveBlockedAI$", "-test.v")
				cmd.Env = append(os.Environ(), "LEEROY_SDK011_HEARTBEAT_PROBE=1", "LEEROY_SIM_CLOCK="+clock, fmt.Sprintf("LEEROY_SIM_SPEED=%g", speed))
				out, err := cmd.CombinedOutput()
				if err != nil {
					t.Fatalf("blocked AI at %gx: %v\n%s", speed, err, out)
				}
				t.Logf("%gx: %s", speed, out)
			})
		}
		return
	}
	if err := simtime.ConfigureFromEnv(); err != nil {
		t.Fatal(err)
	}
	b := sdk011HeartbeatBot(t)
	b.config.AITickMs = 10
	entered, release := make(chan struct{}), make(chan struct{})
	var enteredOnce, releaseOnce sync.Once
	b.lua.Func("probe.block", "() → nil", "Controlled blocked-AI test callback", func() { enteredOnce.Do(func() { close(entered) }); <-release })
	if _, err := b.lua.Eval(`function on_tick() probe.block() end`); err != nil {
		t.Fatal(err)
	}
	type packet struct {
		op uint16
		at time.Time
	}
	packets := make(chan packet, 256)
	b.world.OnPacketSend = func(op uint16, _ []byte) {
		if op == client.MsgMoveHeartbeat || op == client.CmsgPing {
			packets <- packet{op, time.Now()}
		}
	}
	worldErrors, done := make(chan error, 1), make(chan struct{})
	started := time.Now()
	go func() { defer close(done); b.runAILoop(worldErrors) }()
	defer func() {
		worldErrors <- nil
		releaseOnce.Do(func() { close(release) })
		sdk011Wait(t, done, "AI loop or transport worker leaked after release/error")
	}()
	sdk011Wait(t, entered, "controlled AI observation did not block")
	firstHeartbeat, firstPing := time.Time{}, time.Time{}
	heartbeatBudget := time.NewTimer(simtime.RealDuration(10*time.Second) + 3*time.Second)
	defer heartbeatBudget.Stop()
	pingBudget := time.NewTimer(45 * time.Second)
	defer pingBudget.Stop()
	for firstHeartbeat.IsZero() || firstPing.IsZero() {
		select {
		case p := <-packets:
			if p.op == client.MsgMoveHeartbeat && firstHeartbeat.IsZero() {
				firstHeartbeat = p.at
				heartbeatBudget.Stop()
			}
			if p.op == client.CmsgPing && firstPing.IsZero() {
				firstPing = p.at
			}
		case <-heartbeatBudget.C:
			t.Fatal("blocked AI starved idle heartbeat")
		case <-pingBudget.C:
			t.Fatal("blocked AI starved wall-time ping")
		}
	}
	wantHeartbeat := simtime.RealDuration(5 * time.Second)
	hbElapsed, pingElapsed := firstHeartbeat.Sub(started), firstPing.Sub(started)
	if hbElapsed < wantHeartbeat*3/4 || hbElapsed > wantHeartbeat*2+2*time.Second {
		t.Fatalf("heartbeat clock: got %v, expected game interval %v at %gx", hbElapsed, wantHeartbeat, simtime.Speed())
	}
	if pingElapsed < 25*time.Second || pingElapsed > 45*time.Second {
		t.Fatalf("ping scaled with game time: %v at %gx", pingElapsed, simtime.Speed())
	}
	select {
	case <-release:
		t.Fatal("AI progressed during observation")
	default:
	}
	t.Logf("AI remained blocked: heartbeat=%v, ping=%v, speed=%gx", hbElapsed, pingElapsed, simtime.Speed())
}

func TestSDK011KeepaliveMainLogoutStopsWorker(t *testing.T) {
	b := sdk011HeartbeatBot(t)
	b.lua = nil // the cleanup callback retains the original engine
	b.config.AITickMs = 10
	var logout, afterLogout atomic.Int32
	b.world.OnPacketSend = func(op uint16, _ []byte) {
		if op == client.CmsgLogoutRequest {
			logout.Add(1)
		}
		if (op == client.MsgMoveHeartbeat || op == client.CmsgPing) && logout.Load() != 0 {
			afterLogout.Add(1)
		}
	}
	done := make(chan struct{})
	go func() { defer close(done); b.runAILoop(make(chan error)) }()
	close(b.stopCh)
	select {
	case <-done:
	case <-time.After(6 * time.Second):
		t.Fatal("logout cleanup exceeded its fixture budget")
	}
	if logout.Load() != 1 || afterLogout.Load() != 0 {
		t.Fatalf("logout=%d, transport after logout=%d", logout.Load(), afterLogout.Load())
	}
}

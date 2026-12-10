package client

import (
	"bytes"
	"context"
	"crypto/rc4"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/simtime"
)

type sdk011Addr string

func (a sdk011Addr) Network() string { return "proof" }
func (a sdk011Addr) String() string  { return string(a) }

type sdk011Conn struct {
	mu                              sync.Mutex
	bytes                           bytes.Buffer
	deadlines                       []time.Time
	deadlineAt                      []time.Time
	chunk                           int
	zero, closed                    bool
	writeErr, deadlineErr, clearErr error
}

func (c *sdk011Conn) Read([]byte) (int, error) { return 0, io.EOF }
func (c *sdk011Conn) Write(p []byte) (int, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.closed {
		return 0, net.ErrClosed
	}
	if c.zero {
		return 0, nil
	}
	n := len(p)
	if c.chunk > 0 && n > c.chunk {
		n = c.chunk
	}
	c.bytes.Write(p[:n])
	return n, c.writeErr
}
func (c *sdk011Conn) Close() error                    { c.mu.Lock(); defer c.mu.Unlock(); c.closed = true; return nil }
func (c *sdk011Conn) LocalAddr() net.Addr             { return sdk011Addr("local") }
func (c *sdk011Conn) RemoteAddr() net.Addr            { return sdk011Addr("remote") }
func (c *sdk011Conn) SetDeadline(time.Time) error     { return nil }
func (c *sdk011Conn) SetReadDeadline(time.Time) error { return nil }
func (c *sdk011Conn) SetWriteDeadline(at time.Time) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.deadlines = append(c.deadlines, at)
	c.deadlineAt = append(c.deadlineAt, time.Now())
	if at.IsZero() {
		return c.clearErr
	}
	return c.deadlineErr
}

func sdk011World(c net.Conn) *WorldClient {
	w := NewWorldClient("proof", nil, nil)
	w.conn = c
	return w
}

func TestSDK011WorldWriteWallDeadline(t *testing.T) {
	if os.Getenv("LEEROY_SDK011_WRITE_PROBE") == "" {
		for _, speed := range []float64{0.1, 1, 10} {
			t.Run(fmt.Sprint(speed), func(t *testing.T) {
				clock := filepath.Join(t.TempDir(), "clock")
				now := time.Now()
				if err := os.WriteFile(clock, []byte(fmt.Sprintf("LEEROY_SIM_CLOCK_V1 %g %d %d\n", speed, now.UnixNano(), now.Add(time.Hour).UnixNano())), 0600); err != nil {
					t.Fatal(err)
				}
				ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
				defer cancel()
				cmd := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestSDK011WorldWriteWallDeadline$", "-test.v")
				cmd.Env = append(os.Environ(), "LEEROY_SDK011_WRITE_PROBE=1", "LEEROY_SIM_CLOCK="+clock, fmt.Sprintf("LEEROY_SIM_SPEED=%g", speed))
				if out, err := cmd.CombinedOutput(); err != nil {
					t.Fatalf("wall deadline at %gx: %v\n%s", speed, err, out)
				}
			})
		}
		return
	}
	if err := simtime.ConfigureFromEnv(); err != nil {
		t.Fatal(err)
	}
	c := &sdk011Conn{chunk: 2}
	w := sdk011World(c)
	defer w.Close()
	if err := w.SendPing(7); err != nil {
		t.Fatal(err)
	}
	if len(c.deadlines) != 2 || !c.deadlines[1].IsZero() {
		t.Fatalf("deadline was not cleared: %v", c.deadlines)
	}
	left := c.deadlines[0].Sub(c.deadlineAt[0])
	if left < 2*time.Second || left > 3100*time.Millisecond {
		t.Fatalf("write deadline became %v at %gx", left, simtime.Speed())
	}
	if c.bytes.Len() != 14 {
		t.Fatalf("short frame: %x", c.bytes.Bytes())
	}
}

func TestSDK011WorldPartialEncryptedFrames(t *testing.T) {
	c := &sdk011Conn{chunk: 2}
	w := sdk011World(c)
	defer w.Close()
	key := []byte("sdk011-stream")
	w.encryptClient, _ = rc4.NewCipher(key)
	w.encrypted = true
	payloads := [][]byte{{1, 2, 3}, {4, 5, 6, 7}}
	for _, data := range payloads {
		if err := w.sendPacket(CmsgPing, data); err != nil {
			t.Fatal(err)
		}
	}
	decode, _ := rc4.NewCipher(key)
	wire := append([]byte(nil), c.bytes.Bytes()...)
	for _, payload := range payloads {
		if len(wire) < 6+len(payload) {
			t.Fatalf("truncated wire: %x", wire)
		}
		header := append([]byte(nil), wire[:6]...)
		decode.XORKeyStream(header, header)
		if binary.BigEndian.Uint16(header[:2]) != uint16(len(payload)+4) || binary.LittleEndian.Uint32(header[2:]) != uint32(CmsgPing) || !bytes.Equal(wire[6:6+len(payload)], payload) {
			t.Fatalf("cipher/frame changed: %x %x", header, wire)
		}
		wire = wire[6+len(payload):]
	}
	if len(wire) != 0 {
		t.Fatalf("extra wire: %x", wire)
	}
}

func TestSDK011WorldConcurrentFramesStaySerialized(t *testing.T) {
	c := &sdk011Conn{chunk: 1}
	w := sdk011World(c)
	defer w.Close()
	var group sync.WaitGroup
	errors := make(chan error, 24)
	for seq := uint32(1); seq <= 24; seq++ {
		group.Add(1)
		go func(seq uint32) { defer group.Done(); errors <- w.SendPing(seq) }(seq)
	}
	group.Wait()
	for range 24 {
		if err := <-errors; err != nil {
			t.Fatal(err)
		}
	}
	wire := c.bytes.Bytes()
	seen := map[uint32]bool{}
	for len(wire) >= 14 {
		if binary.BigEndian.Uint16(wire[:2]) != 12 || binary.LittleEndian.Uint32(wire[2:6]) != uint32(CmsgPing) {
			t.Fatalf("interleaved frame: %x", wire[:14])
		}
		seq := binary.LittleEndian.Uint32(wire[6:10])
		if seq < 1 || seq > 24 || seen[seq] {
			t.Fatalf("duplicate/corrupt sequence: %d", seq)
		}
		seen[seq] = true
		wire = wire[14:]
	}
	if len(wire) != 0 || len(seen) != 24 {
		t.Fatalf("incomplete frames: tail=%x count=%d", wire, len(seen))
	}
}

func TestSDK011WorldWriteFailurePoisonsConnection(t *testing.T) {
	for _, name := range []string{"write", "zero", "deadline", "clear"} {
		t.Run(name, func(t *testing.T) {
			c := &sdk011Conn{chunk: 2}
			switch name {
			case "write":
				c.writeErr = errors.New("injected partial failure")
			case "zero":
				c.zero = true
			case "deadline":
				c.deadlineErr = errors.New("unsupported deadline")
			case "clear":
				c.clearErr = errors.New("cannot clear deadline")
			}
			w := sdk011World(c)
			defer w.Close()
			if err := w.SendPing(1); err == nil {
				t.Fatal("failure accepted")
			}
			if !c.closed || !w.IsStopped() {
				t.Fatal("failed stream remained usable")
			}
			select {
			case <-w.StopChan():
			default:
				t.Fatal("waiters were not woken")
			}
			before := c.bytes.Len()
			if err := w.SendPing(2); err == nil || c.bytes.Len() != before {
				t.Fatal("retried a failed stream")
			}
		})
	}
}

func TestSDK011UnencryptedFramesUseSameWriteBound(t *testing.T) {
	c := &sdk011Conn{chunk: 1}
	w := sdk011World(c)
	defer w.Close()
	if err := w.sendPacketUnencrypted(CmsgAuthSession, []byte{1, 2, 3}); err != nil {
		t.Fatal(err)
	}
	if c.bytes.Len() != 9 || len(c.deadlines) != 2 || !c.deadlines[1].IsZero() {
		t.Fatalf("unencrypted write bypassed complete-frame/deadline behavior: %x", c.bytes.Bytes())
	}
}

type sdk011StartedConn struct {
	net.Conn
	started chan struct{}
	once    sync.Once
}

func (c *sdk011StartedConn) Write(p []byte) (int, error) {
	c.once.Do(func() { close(c.started) })
	return c.Conn.Write(p)
}

func TestSDK011BlockedWriteBoundsQueuedSendsAndClose(t *testing.T) {
	client, server := net.Pipe()
	defer server.Close()
	c := &sdk011StartedConn{Conn: client, started: make(chan struct{})}
	w := sdk011World(c)
	defer w.Close()
	results := make(chan error, 9)
	go func() { results <- w.SendPing(1) }()
	select {
	case <-c.started:
	case <-time.After(2 * time.Second):
		t.Fatal("write did not start")
	}
	for seq := uint32(2); seq <= 9; seq++ {
		go func(seq uint32) { results <- w.SendPing(seq) }(seq)
	}
	closed := make(chan struct{})
	go func() { w.Close(); close(closed) }()
	deadline := time.NewTimer(worldWriteTimeout + 3*time.Second)
	defer deadline.Stop()
	for range 9 {
		select {
		case err := <-results:
			if err == nil {
				t.Fatal("blocked/queued write succeeded")
			}
		case <-deadline.C:
			t.Fatal("queued sends exceeded one write budget")
		}
	}
	select {
	case <-closed:
	case <-deadline.C:
		t.Fatal("Close stayed blocked behind sendMu")
	}
	select {
	case <-w.StopChan():
	default:
		t.Fatal("Close did not wake waiters")
	}
}

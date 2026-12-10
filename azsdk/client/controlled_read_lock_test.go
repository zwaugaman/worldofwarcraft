package client

import (
	"testing"
	"time"
)

type controlledReadConn struct {
	sdk011Conn
	entered, release chan struct{}
}

func (c *controlledReadConn) Write(b []byte) (int, error) {
	close(c.entered)
	<-c.release
	return c.sdk011Conn.Write(b)
}

func TestControlledMovementReadsDoNotWaitForSocket(t *testing.T) {
	w, _, s := controlledWorld(t)
	conn := &controlledReadConn{entered: make(chan struct{}), release: make(chan struct{})}
	w.conn = conn
	written := make(chan error, 1)
	go func() {
		written <- w.SendControlledMovement(s, MsgMoveStartForward, [4]float32{21, 30, 1, 0}, time.Time{}, nil)
	}()
	select {
	case <-conn.entered:
	case <-time.After(time.Second):
		t.Fatal("write did not enter fixture")
	}
	observed := make(chan error, 1)
	go func() { _, e := w.ControlledPosition(); observed <- e }()
	blocked := false
	select {
	case e := <-observed:
		if e != nil {
			t.Error(e)
		}
	case <-time.After(200 * time.Millisecond):
		blocked = true
	}
	close(conn.release)
	select {
	case e := <-written:
		if e != nil {
			t.Error(e)
		}
	case <-time.After(time.Second):
		t.Fatal("write did not drain")
	}
	if blocked {
		select {
		case <-observed:
		case <-time.After(time.Second):
			t.Fatal("reader did not drain")
		}
		t.Fatal("controlled position read waited for the socket write")
	}
}

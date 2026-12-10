package main

import (
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"testing"
)

func TestCommandsFailOnRPCError(t *testing.T) {
	t.Setenv("WOW_CHAR", "Missing")
	useTCPServer(t, func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprint(w, `{"jsonrpc":"2.0","id":1,"error":{"code":-32000,"message":"no such character"}}`)
	})
	for _, args := range [][]string{
		{"events"}, {"wait", "0"}, {"subscribe"}, {"subscribe", "chat"},
		{"subscribe", "+chat"}, {"subscribe", "-chat"}, {"-c", "0", "return 1"},
	} {
		t.Run(fmt.Sprint(args), func(t *testing.T) {
			if got := run(args); got != 1 {
				t.Fatalf("RPC failure returned exit %d", got)
			}
		})
	}
}

func TestCommandsFailOnInvalidHTTPReply(t *testing.T) {
	for _, reply := range []struct {
		name, body string
		status     int
	}{
		{"server-error", `{"jsonrpc":"2.0","id":1,"result":[]}`, 503},
		{"not-json", "<html>another service</html>", 200},
		{"missing-result", `{}`, 200},
		{"wrong-id", `{"jsonrpc":"2.0","id":2,"result":[]}`, 200},
		{"multiple-replies", `{"jsonrpc":"2.0","id":1,"result":[]} {}`, 200},
	} {
		t.Run(reply.name, func(t *testing.T) {
			useTCPServer(t, func(w http.ResponseWriter, r *http.Request) {
				w.WriteHeader(reply.status)
				fmt.Fprint(w, reply.body)
			})
			if got := run([]string{"events"}); got != 1 {
				t.Fatalf("invalid HTTP reply returned exit %d", got)
			}
		})
	}
}

func TestDependentCommandsStopAfterFailedRead(t *testing.T) {
	for _, args := range [][]string{{"subscribe", "+chat"}, {"subscribe", "-chat"}, {"-c", "0", "return 1"}} {
		t.Run(fmt.Sprint(args), func(t *testing.T) {
			methods := make(chan string, 4)
			useTCPServer(t, func(w http.ResponseWriter, r *http.Request) {
				var req struct{ Method string }
				if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
					t.Error(err)
				}
				methods <- req.Method
				fmt.Fprint(w, `{"jsonrpc":"2.0","id":1,"error":{"code":-32000,"message":"unavailable"}}`)
			})
			if got := run(args); got != 1 || len(methods) != 1 {
				t.Fatalf("failed read continued: exit=%d, calls=%d", got, len(methods))
			}
		})
	}
}

func TestDisconnectedCommandsFail(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	_, port, err := net.SplitHostPort(listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	if err := listener.Close(); err != nil {
		t.Fatal(err)
	}
	t.Setenv("WOW_PORT", port)
	for _, args := range [][]string{{"events"}, {"wait", "0"}, {"subscribe"}, {"subscribe", "+chat"}} {
		if got := run(args); got != 1 {
			t.Fatalf("disconnected command %v returned exit %d", args, got)
		}
	}
}

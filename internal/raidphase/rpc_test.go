package raidphase

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"testing/synctest"
	"time"

	"github.com/pthm/leeroy/azsdk/api"
)

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func rpcResponse(r *http.Request, result string) *http.Response {
	var request struct{ ID string }
	_ = json.NewDecoder(r.Body).Decode(&request)
	id, _ := json.Marshal(request.ID)
	return &http.Response{StatusCode: http.StatusOK, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(`{"jsonrpc":"2.0","id":` + string(id) + `,` + result + `}`)), Request: r}
}

func verifiedRPC(t *testing.T, transport http.RoundTripper, verify func(context.Context) error) *RPC {
	t.Helper()
	if verify == nil {
		verify = func(context.Context) error { return nil } // Explicit test ownership fixture.
	}
	rpc, err := NewRPC("http://127.0.0.1:12345/rpc", verify, transport)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(rpc.CloseIdleConnections)
	return rpc
}

func TestRPCUsesRealHandlerRefusal(t *testing.T) {
	// Framing/dispatch use the production handler in process. No listener, SDK
	// daemon, login, engine or realm is required for a missing-session refusal.
	handler := api.Handler(api.Sessions{})
	var calls int
	rpc := verifiedRPC(t, roundTrip(func(r *http.Request) (*http.Response, error) {
		calls++
		recorder := httptest.NewRecorder()
		handler.ServeHTTP(recorder, r)
		return recorder.Result(), nil
	}), nil)
	_, err := rpc.Evaluate(context.Background(), "Missing", `error("must never run")`)
	if err == nil || !strings.Contains(err.Error(), `no session for character`) || calls != 1 {
		t.Fatal("native dispatch refusal lost", calls, err)
	}
}

func TestRPCOwnershipAndEnvelope(t *testing.T) {
	var checks, calls int
	rpc := verifiedRPC(t, roundTrip(func(r *http.Request) (*http.Response, error) {
		calls++
		if checks != 1 || r.Method != "POST" || r.URL.String() != "http://127.0.0.1:12345/rpc" || r.Header.Get("Content-Type") != "application/json" {
			t.Fatal("unverified or rerouted request", checks, r)
		}
		return rpcResponse(r, `"result":{"result":{"exact":18446744073709551615}}`), nil
	}), func(context.Context) error { checks++; return nil })
	raw, err := rpc.Evaluate(context.Background(), "Explicit", "return {}")
	if err != nil || string(raw) != `{"exact":18446744073709551615}` || checks != 2 || calls != 1 {
		t.Fatal(string(raw), checks, calls, err)
	}
	for _, failAt := range []int{1, 2} {
		checks, calls = 0, 0
		rpc.verify = func(context.Context) error {
			checks++
			if checks == failAt {
				return errors.New("pinned process or listener changed")
			}
			return nil
		}
		if _, err := rpc.Evaluate(context.Background(), "Explicit", "return {}"); err == nil || !strings.Contains(err.Error(), "changed") || calls != failAt-1 {
			t.Fatal("ownership change accepted", checks, calls, err)
		}
	}
}

func TestRPCInvalidRepliesAndLostReply(t *testing.T) {
	for _, body := range []string{
		`"result":{"result":{}},"error":{"code":-1}`,
		`"error":{"code":-1,"message":"native refusal"}`,
		`"result":{"result":{},"script_errors":[{"error":"driver failed"}]}`,
		`"result":{"events":[]}`,
		`"result":null`,
		`"result":{"result":{}},"id":"wrong"`,
		`"result":{"result":{}},"jsonrpc":"1.0"`,
		`"result":{"result":{}}} {"extra":true`,
	} {
		t.Run(body, func(t *testing.T) {
			var calls int
			rpc := verifiedRPC(t, roundTrip(func(r *http.Request) (*http.Response, error) {
				calls++
				return rpcResponse(r, body), nil
			}), nil)
			if _, err := rpc.Evaluate(context.Background(), "Actor", "return {}"); err == nil || calls != 1 {
				t.Fatal("invalid reply accepted or retried", calls, err)
			}
		})
	}
	var calls int
	rpc := verifiedRPC(t, roundTrip(func(r *http.Request) (*http.Response, error) {
		calls++
		return nil, io.ErrUnexpectedEOF
	}), nil)
	if _, err := rpc.Evaluate(context.Background(), "Actor", "return {}"); err == nil || calls != 1 {
		t.Fatal("lost mutating reply retried", calls, err)
	}
}

func TestRPCBoundsAndRedirect(t *testing.T) {
	for _, mode := range []string{"request", "reply", "redirect"} {
		t.Run(mode, func(t *testing.T) {
			var calls int
			rpc := verifiedRPC(t, roundTrip(func(r *http.Request) (*http.Response, error) {
				calls++
				response := rpcResponse(r, `"result":{"result":{}}`)
				if mode == "reply" {
					response.Body = io.NopCloser(strings.NewReader(strings.Repeat(" ", rpcBytes+1)))
				} else if mode == "redirect" {
					response.StatusCode = 307
					response.Header.Set("Location", "http://127.0.0.1:54321/rpc")
				}
				return response, nil
			}), nil)
			code, expectedCalls := "return {}", 1
			if mode == "request" {
				code, expectedCalls = strings.Repeat("x", rpcBytes), 0
			}
			if _, err := rpc.Evaluate(context.Background(), "Actor", code); err == nil || calls != expectedCalls {
				t.Fatal("unbounded or redirected evaluation", calls, err)
			}
		})
	}
}

func TestRPCRequiresPinnedEndpointAndVerifier(t *testing.T) {
	verify := func(context.Context) error { return nil }
	for _, endpoint := range []string{"http://localhost:123/rpc", "http://8.8.8.8:123/rpc", "https://127.0.0.1:123/rpc", "http://127.0.0.1/rpc", "http://127.0.0.1:65536/rpc", "http://127.0.0.1:123/rpc?x=1", "http://user@127.0.0.1:123/rpc", "http://127.0.0.1:123/other"} {
		if _, err := NewRPC(endpoint, verify, nil); err == nil {
			t.Fatal("unpinned endpoint accepted", endpoint)
		}
	}
	if _, err := NewRPC("http://127.0.0.1:123/rpc", nil, nil); err == nil {
		t.Fatal("omitted ownership verifier accepted")
	}
	rpc := verifiedRPC(t, roundTrip(func(*http.Request) (*http.Response, error) {
		t.Fatal("canceled or implicit actor request sent")
		return nil, nil
	}), nil)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := rpc.Evaluate(ctx, "Actor", ""); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
	if _, err := rpc.Evaluate(context.Background(), "", ""); err == nil {
		t.Fatal("implicit actor accepted")
	}
}

func TestRPCDeadline(t *testing.T) {
	for _, mode := range []string{"ceiling", "shorter_caller", "in_flight_cancel"} {
		t.Run(mode, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				var calls atomic.Int32
				rpc := verifiedRPC(t, roundTrip(func(r *http.Request) (*http.Response, error) {
					calls.Add(1)
					<-r.Context().Done()
					return nil, r.Context().Err()
				}), nil)
				ctx := context.Background()
				elapsed, expected := 15*time.Second, error(context.DeadlineExceeded)
				if mode == "shorter_caller" {
					var cancel context.CancelFunc
					ctx, cancel = context.WithTimeout(ctx, 3*time.Second)
					defer cancel()
					elapsed = 3 * time.Second
				} else if mode == "in_flight_cancel" {
					var cancel context.CancelFunc
					ctx, cancel = context.WithCancel(ctx)
					defer cancel()
					time.AfterFunc(time.Second, cancel)
					elapsed, expected = time.Second, context.Canceled
				}
				begin := time.Now()
				_, err := rpc.Evaluate(ctx, "Actor", "return {}")
				if !errors.Is(err, expected) || time.Since(begin) != elapsed || calls.Load() != 1 {
					t.Fatal("RPC deadline/retry", time.Since(begin), calls.Load(), err)
				}
			})
		})
	}
}

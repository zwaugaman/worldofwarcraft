//go:build windows

package raidphase

import (
	"context"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"os"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/pthm/leeroy/azsdk/api"
	"golang.org/x/sys/windows"
)

func ownWindowsProcess(t *testing.T) ProcessOwner {
	t.Helper()
	pid := uint32(os.Getpid())
	handle, err := windows.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION, false, pid)
	if err != nil {
		t.Fatal(err)
	}
	defer windows.CloseHandle(handle)
	var created, exited, kernel, user windows.Filetime
	if err := windows.GetProcessTimes(handle, &created, &exited, &kernel, &user); err != nil {
		t.Fatal(err)
	}
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	return ProcessOwner{pid, uint64(created.HighDateTime)<<32 | uint64(created.LowDateTime), exe}
}

func TestOwnershipNativeWindowsRPC(t *testing.T) {
	// The only process and listener being verified belong to this Go test.
	// Use the real handler for a refused missing actor; no realm or SDK daemon.
	owner := ownWindowsProcess(t)
	path, write := processRegistry(t, owner)
	var calls atomic.Int32
	var replaceDuringReply atomic.Bool
	handler := api.Handler(api.Sessions{})
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if replaceDuringReply.Load() {
			modified := owner
			modified.Created++
			raw, _ := json.Marshal(map[string]ProcessOwner{"scenario-raid": modified})
			if err := os.WriteFile(path, raw, 0600); err != nil {
				http.Error(w, err.Error(), http.StatusInternalServerError)
				return
			}
		}
		handler.ServeHTTP(w, r)
	}))
	t.Cleanup(server.Close)
	endpoint := server.URL + "/rpc"
	rpc, err := NewOwnedRPC(context.Background(), path, "scenario-raid", endpoint, nil)
	if err != nil {
		t.Fatal("native identity/listener verification failed", err)
	}
	t.Cleanup(rpc.CloseIdleConnections)
	if _, err := rpc.Evaluate(context.Background(), "Missing", "return {}"); err == nil || !strings.Contains(err.Error(), "no session for character") || calls.Load() != 1 {
		t.Fatal("real verified RPC dispatch", calls.Load(), err)
	}
	for _, change := range []func(*ProcessOwner){func(p *ProcessOwner) { p.Created++ }, func(p *ProcessOwner) { p.Exe += ".foreign" }} {
		modified := owner
		change(&modified)
		write(modified)
		if _, err := NewOwnedRPC(context.Background(), path, "scenario-raid", endpoint, nil); err == nil {
			t.Fatal("forged native identity accepted")
		}
		if _, err := rpc.Evaluate(context.Background(), "Missing", "return {}"); err == nil || calls.Load() != 1 {
			t.Fatal("request sent after owner changed", calls.Load(), err)
		}
	}
	write(owner)
	replaceDuringReply.Store(true)
	if _, err := rpc.Evaluate(context.Background(), "Missing", "return {}"); err == nil || !strings.Contains(err.Error(), "ownership after request") || calls.Load() != 2 {
		t.Fatal("reply accepted after registry ownership changed", calls.Load(), err)
	}
	write(owner)
	server.Close()
	if _, err := rpc.Evaluate(context.Background(), "Missing", "return {}"); err == nil || !strings.Contains(err.Error(), "listener is unavailable") || calls.Load() != 2 {
		t.Fatal("request sent to disappeared listener", calls.Load(), err)
	}
}

func TestOwnershipNativeWindowsIPv6(t *testing.T) {
	listener, err := net.Listen("tcp6", "[::1]:0")
	if err != nil {
		t.Skipf("IPv6 loopback unavailable: %v", err)
	}
	defer listener.Close()
	target := netip.MustParseAddrPort(listener.Addr().String())
	if err := nativeOwnership(context.Background(), ownWindowsProcess(t), target); err != nil {
		t.Fatal("native IPv6 owner rejected", err)
	}
}

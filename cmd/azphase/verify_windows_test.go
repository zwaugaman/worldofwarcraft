//go:build windows

package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net"
	"os"
	"path/filepath"
	"testing"

	"github.com/pthm/leeroy/internal/raidphase"
	"golang.org/x/sys/windows"
)

func TestCommandVerifiesOnlyExplicitNativeEndpoint(t *testing.T) {
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	handle, err := windows.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION, false, uint32(os.Getpid()))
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
	owner := raidphase.ProcessOwner{PID: uint32(os.Getpid()), Created: uint64(created.HighDateTime)<<32 | uint64(created.LowDateTime), Exe: exe}
	raw, _ := json.Marshal(map[string]raidphase.ProcessOwner{"fixture": owner})
	path := filepath.Join(t.TempDir(), "processes.json")
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	endpoint := "http://" + listener.Addr().String() + "/rpc"
	var out, errout bytes.Buffer
	if code := run([]string{"verify", path, "fixture", endpoint}, &out, &errout); code != 0 {
		t.Fatal(code, out.String(), errout.String())
	}
	var report struct {
		Verified  bool                `json:"verified"`
		Ownership raidphase.Ownership `json:"ownership"`
	}
	if err := json.Unmarshal(out.Bytes(), &report); err != nil || !report.Verified || report.Ownership.Process != owner || report.Ownership.Endpoint != endpoint {
		t.Fatal("invalid verification report", report, err)
	}
	for _, args := range [][]string{{"verify", path, "missing", endpoint}, {"verify", path, "fixture", "http://localhost:123/rpc"}} {
		out.Reset()
		errout.Reset()
		if code := run(args, &out, &errout); code != 1 || out.Len() != 0 || errout.Len() == 0 {
			t.Fatal("verification refusal lost", code, out.String(), errout.String())
		}
	}
	if code := run([]string{"verify", path, "fixture"}, io.Discard, io.Discard); code != 2 {
		t.Fatal("incomplete selection accepted", code)
	}
	listener.Close()
	out.Reset()
	errout.Reset()
	if code := run([]string{"verify", path, "fixture", endpoint}, &out, &errout); code != 1 || out.Len() != 0 {
		t.Fatal("closed endpoint accepted", code, out.String(), errout.String())
	}
}

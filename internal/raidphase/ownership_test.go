package raidphase

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"testing/synctest"
	"time"
	"unicode/utf16"
)

func processRegistry(t *testing.T, owner ProcessOwner) (string, func(ProcessOwner)) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "processes.json")
	write := func(value ProcessOwner) {
		t.Helper()
		raw, err := json.Marshal(map[string]any{"scenario-raid": value, "other": map[string]any{"preserved": true}})
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	write(owner)
	return path, write
}

func fixtureOwner(t *testing.T) ProcessOwner {
	return ProcessOwner{12345, 134117400000000001, filepath.Join(t.TempDir(), "SDK-雪😀.exe")}
}

func TestOwnershipPinsSelectedProcess(t *testing.T) {
	expected := fixtureOwner(t)
	path, write := processRegistry(t, expected)
	var nativeCalls int
	v, err := newEndpointVerifier(context.Background(), path, "scenario-raid", "http://127.0.0.1:12345/rpc", func(ctx context.Context, owner ProcessOwner, address netip.AddrPort) error {
		nativeCalls++
		if owner != expected || address != netip.MustParseAddrPort("127.0.0.1:12345") {
			t.Fatal("changed native routing", owner, address)
		}
		return context.Cause(ctx)
	})
	if err != nil || nativeCalls != 1 {
		t.Fatal(v, nativeCalls, err)
	}
	// A returned snapshot cannot mutate the verifier's private pin.
	snapshot := v.Snapshot()
	snapshot.Process.Created++
	if err := v.Verify(context.Background()); err != nil {
		t.Fatal(err)
	}
	for _, change := range []func(*ProcessOwner){
		func(p *ProcessOwner) { p.PID++ },
		func(p *ProcessOwner) { p.Created++ }, // One FILETIME tick, below float64 resolution.
		func(p *ProcessOwner) { p.Exe = filepath.Join(filepath.Dir(p.Exe), "other.exe") },
	} {
		modified := expected
		change(&modified)
		write(modified)
		nativeCalls = 0
		if err := v.Verify(context.Background()); err == nil || nativeCalls != 0 {
			t.Fatal("replacement owner was adopted", nativeCalls, err)
		}
	}
	write(expected)
	v.inspect = func(context.Context, ProcessOwner, netip.AddrPort) error {
		modified := expected
		modified.Created++
		write(modified)
		return nil
	}
	if err := v.Verify(context.Background()); err == nil || !strings.Contains(err.Error(), "identity changed") {
		t.Fatal("registry change during native observation accepted", err)
	}
}

func TestOwnershipReadsOnlySelectedEntryAndPreservesNativeFailure(t *testing.T) {
	expected := fixtureOwner(t)
	path, _ := processRegistry(t, expected)
	marker := errors.New("native process/listener mismatch")
	v, err := newEndpointVerifier(context.Background(), path, "scenario-raid", "http://[::1]:12345/rpc", func(context.Context, ProcessOwner, netip.AddrPort) error { return nil })
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(map[string]any{"scenario-raid": expected, "unrelated": "new unrelated state"})
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := v.Verify(context.Background()); err != nil {
		t.Fatal("unrelated entry change invalidated owner", err)
	}
	v.inspect = func(context.Context, ProcessOwner, netip.AddrPort) error { return marker }
	if err := v.Verify(context.Background()); !errors.Is(err, marker) {
		t.Fatal("native refusal lost", err)
	}
}

func TestOwnershipRegistryEncodingAndExactIntegers(t *testing.T) {
	expected := fixtureOwner(t)
	text, _ := json.Marshal(map[string]ProcessOwner{"scenario-raid": expected})
	for _, format := range []string{"utf8", "utf8_bom", "utf16le", "utf16be"} {
		t.Run(format, func(t *testing.T) {
			raw := text
			if format == "utf8_bom" {
				raw = append([]byte{0xef, 0xbb, 0xbf}, text...)
			} else if strings.HasPrefix(format, "utf16") {
				var order binary.ByteOrder = binary.LittleEndian
				raw = []byte{0xff, 0xfe}
				if format == "utf16be" {
					order, raw = binary.BigEndian, []byte{0xfe, 0xff}
				}
				for _, unit := range utf16.Encode([]rune(string(text))) {
					var pair [2]byte
					order.PutUint16(pair[:], unit)
					raw = append(raw, pair[:]...)
				}
			}
			path := filepath.Join(t.TempDir(), "processes.json")
			if err := os.WriteFile(path, raw, 0600); err != nil {
				t.Fatal(err)
			}
			owner, err := readProcessOwner(context.Background(), path, "scenario-raid")
			if err != nil || owner != expected {
				t.Fatal("record encoding changed exact owner", owner, err)
			}
		})
	}
	for _, raw := range [][]byte{{0xff, 0xfe, 0}, {0xff, 0xfe, 0x00, 0xd8}, {0xfe, 0xff, 0xdc, 0}, {0xfe, 0xff, 0xd8, 0, 0, 0x20}, {0xff, 0x20}} {
		if _, err := ownershipJSON(raw); err == nil {
			t.Fatal("malformed registry text repaired", raw)
		}
	}
}

func TestOwnershipRejectsIncompleteAndLegacyRecords(t *testing.T) {
	path := filepath.Join(t.TempDir(), "processes.json")
	exe, _ := json.Marshal(fixtureOwner(t).Exe)
	for _, value := range []string{
		`{"pid":1,"started":1796816400,"exe":` + string(exe) + `}`,
		`{"pid":1,"created":1.5,"exe":` + string(exe) + `}`,
		`{"pid":4294967296,"created":1,"exe":` + string(exe) + `}`,
		`{"pid":true,"created":1,"exe":` + string(exe) + `}`,
		`{"pid":1,"created":0,"exe":` + string(exe) + `}`,
		`{"pid":1,"created":1,"exe":"relative.exe"}`,
		`null`,
	} {
		if err := os.WriteFile(path, []byte(`{"scenario-raid":`+value+`}`), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := readProcessOwner(context.Background(), path, "scenario-raid"); err == nil {
			t.Fatal("inexact identity accepted", value)
		}
	}
	if err := os.WriteFile(path, []byte(`{} {}`), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := readProcessOwner(context.Background(), path, "scenario-raid"); err == nil {
		t.Fatal("multiple registry documents accepted")
	}
}

func TestOwnershipReadRetriesRespectCancellation(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		calls := 0
		begin := time.Now()
		raw, err := readOwnershipFile(context.Background(), "fixture", func(string) ([]byte, error) {
			calls++
			if calls <= 2 {
				return nil, os.ErrPermission
			}
			return []byte(`{}`), nil
		})
		if err != nil || string(raw) != `{}` || calls != 3 || time.Since(begin) != 100*time.Millisecond {
			t.Fatal(raw, calls, err)
		}
		ctx, cancel := context.WithTimeout(context.Background(), 75*time.Millisecond)
		defer cancel()
		calls = 0
		_, err = readOwnershipFile(ctx, "fixture", func(string) ([]byte, error) { calls++; return nil, os.ErrPermission })
		if !errors.Is(err, context.DeadlineExceeded) || calls != 2 {
			t.Fatal("persistent sharing denial escaped deadline", calls, err)
		}
		calls = 0
		_, err = readOwnershipFile(ctx, "fixture", func(string) ([]byte, error) { calls++; return nil, nil })
		if !errors.Is(err, context.DeadlineExceeded) || calls != 0 {
			t.Fatal("read started after deadline", calls, err)
		}
	})
}

func tcpFixture(address string, port uint16, pid, state uint32) []byte {
	ip := netip.MustParseAddr(address)
	rowSize, portOffset, stateOffset, pidOffset := 24, 8, 0, 20
	if ip.Is6() {
		rowSize, portOffset, stateOffset, pidOffset = 56, 20, 48, 52
	}
	table := make([]byte, 4+rowSize)
	binary.LittleEndian.PutUint32(table, 1)
	row := table[4:]
	if ip.Is4() {
		addr := ip.As4()
		copy(row[4:8], addr[:])
	} else {
		addr := ip.As16()
		copy(row[:16], addr[:])
	}
	binary.BigEndian.PutUint16(row[portOffset:], port)
	binary.LittleEndian.PutUint32(row[stateOffset:], state)
	binary.LittleEndian.PutUint32(row[pidOffset:], pid)
	return table
}

func TestOwnershipTCPTableSelectionAndBounds(t *testing.T) {
	for _, family := range []struct{ target, wildcard, unrelated string }{{"127.0.0.1", "0.0.0.0", "192.0.2.5"}, {"::1", "::", "2001:db8::5"}} {
		t.Run(family.target, func(t *testing.T) {
			target := netip.AddrPortFrom(netip.MustParseAddr(family.target), 54321)
			for _, address := range []string{family.target, family.wildcard} {
				if err := verifyTCPTable(tcpFixture(address, 54321, 17, 2), target, 17); err != nil {
					t.Fatal("native port/address byte order", err)
				}
			}
			for _, table := range [][]byte{nil, {0, 0, 0}, {255, 255, 255, 255}, tcpFixture(family.target, 54321, 18, 2), tcpFixture(family.target, 54320, 17, 2), tcpFixture(family.unrelated, 54321, 17, 2), tcpFixture(family.target, 54321, 17, 5)} {
				if err := verifyTCPTable(table, target, 17); err == nil {
					t.Fatal("unavailable/foreign/truncated table accepted", fmt.Sprintf("%x", table))
				}
			}
			for _, reverse := range []bool{false, true} {
				a, b := tcpFixture(family.target, 54321, 17, 2), tcpFixture(family.wildcard, 54321, 18, 2)
				if reverse {
					a, b = b, a
				}
				binary.LittleEndian.PutUint32(a, 2)
				if err := verifyTCPTable(append(a, b[4:]...), target, 17); err == nil {
					t.Fatal("ambiguous listener ownership silently selected")
				}
			}
		})
	}
}

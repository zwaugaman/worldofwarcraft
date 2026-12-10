package raidphase

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
	"time"
	"unicode/utf16"
	"unicode/utf8"
)

// ProcessOwner uses the launcher's exact Windows FILETIME integer. PID, image
// path or approximate wall-clock start time alone cannot establish ownership.
type ProcessOwner struct {
	PID     uint32 `json:"pid"`
	Created uint64 `json:"created"`
	Exe     string `json:"exe"`
}

type Ownership struct {
	Registry string       `json:"registry"`
	Service  string       `json:"service"`
	Endpoint string       `json:"endpoint"`
	Process  ProcessOwner `json:"process"`
}

type inspectOwnership func(context.Context, ProcessOwner, netip.AddrPort) error

// EndpointVerifier pins one explicit registry entry for its lifetime. Unrelated
// entries can change; replacing the selected process requires a new verifier.
type EndpointVerifier struct {
	pin     Ownership
	target  netip.AddrPort
	inspect inspectOwnership
}

func NewEndpointVerifier(ctx context.Context, registry, service, endpoint string) (*EndpointVerifier, error) {
	return newEndpointVerifier(ctx, registry, service, endpoint, nativeOwnership)
}

func newEndpointVerifier(ctx context.Context, registry, service, endpoint string, inspect inspectOwnership) (*EndpointVerifier, error) {
	if registry == "" || service == "" {
		return nil, fmt.Errorf("ownership requires an explicit process registry and service")
	}
	target, err := rpcTarget(endpoint)
	if err != nil {
		return nil, err
	}
	registry, err = filepath.Abs(registry)
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	expected, err := readProcessOwner(ctx, registry, service)
	if err != nil {
		return nil, err
	}
	v := &EndpointVerifier{pin: Ownership{registry, service, endpoint, expected}, target: target, inspect: inspect}
	if err := v.Verify(ctx); err != nil {
		return nil, err
	}
	return v, nil
}

func (v *EndpointVerifier) Snapshot() Ownership { return v.pin }

// Verify observes native state without sending packets or controlling a process.
// Registry reads bracket the native observation; a changed owner is never
// silently adopted, including between requests on a persistent HTTP connection.
func (v *EndpointVerifier) Verify(ctx context.Context) error {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	checkRecord := func() error {
		current, err := readProcessOwner(ctx, v.pin.Registry, v.pin.Service)
		if err != nil {
			return err
		}
		if !sameProcess(current, v.pin.Process) {
			return fmt.Errorf("recorded SDK process identity changed")
		}
		return nil
	}
	if err := checkRecord(); err != nil {
		return err
	}
	if err := v.inspect(ctx, v.pin.Process, v.target); err != nil {
		return fmt.Errorf("native SDK ownership: %w", err)
	}
	return checkRecord()
}

// NewOwnedRPC connects the native verifier to both sides of every RPC. It does
// not discover a realm, launch an SDK, select actors or send an initial request.
func NewOwnedRPC(ctx context.Context, registry, service, endpoint string, transport http.RoundTripper) (*RPC, error) {
	v, err := NewEndpointVerifier(ctx, registry, service, endpoint)
	if err != nil {
		return nil, err
	}
	return NewRPC(endpoint, v.Verify, transport)
}

func sameProcess(a, b ProcessOwner) bool {
	return a.PID == b.PID && a.Created == b.Created && strings.EqualFold(cleanImage(a.Exe), cleanImage(b.Exe))
}

func cleanImage(path string) string {
	// QueryFullProcessImageName returns a Win32 path; accept its extended form too.
	if strings.HasPrefix(path, `\\?\UNC\`) {
		path = `\\` + path[8:]
	} else {
		path = strings.TrimPrefix(path, `\\?\`)
	}
	return filepath.Clean(path)
}

func readProcessOwner(ctx context.Context, path, service string) (ProcessOwner, error) {
	raw, err := readOwnershipFile(ctx, path, func(path string) ([]byte, error) {
		file, err := os.Open(path)
		if err != nil {
			return nil, err
		}
		defer file.Close()
		data, err := io.ReadAll(io.LimitReader(file, (1<<20)+1))
		if err == nil && len(data) > 1<<20 {
			return nil, fmt.Errorf("process registry exceeds 1 MiB")
		}
		return data, err
	})
	if err != nil {
		return ProcessOwner{}, fmt.Errorf("read process registry: %w", err)
	}
	raw, err = ownershipJSON(raw)
	if err != nil {
		return ProcessOwner{}, err
	}
	var records map[string]json.RawMessage
	if err := json.Unmarshal(raw, &records); err != nil {
		return ProcessOwner{}, fmt.Errorf("invalid process registry: %w", err)
	}
	var owner ProcessOwner
	if err := json.Unmarshal(records[service], &owner); err != nil || owner.PID == 0 || owner.Created == 0 || !filepath.IsAbs(owner.Exe) {
		return ProcessOwner{}, fmt.Errorf("service %q requires exact pid, created FILETIME and absolute exe", service)
	}
	if err := context.Cause(ctx); err != nil {
		return ProcessOwner{}, err
	}
	return owner, nil
}

func readOwnershipFile(ctx context.Context, path string, read func(string) ([]byte, error)) ([]byte, error) {
	for {
		if err := context.Cause(ctx); err != nil {
			return nil, err
		}
		raw, err := read(path)
		if cause := context.Cause(ctx); cause != nil {
			return nil, cause
		}
		if err == nil || !transientOwnershipRead(err) {
			return raw, err
		}
		if err := wait(ctx, 50*time.Millisecond); err != nil {
			return nil, err
		}
	}
}

// Both PowerShell editions' BOM-marked JSON formats are read without ANSI or
// floating-point conversion. Malformed/truncated text is refused, not repaired.
func ownershipJSON(raw []byte) ([]byte, error) {
	if bytes.HasPrefix(raw, []byte{0xef, 0xbb, 0xbf}) {
		raw = raw[3:]
	}
	var order binary.ByteOrder
	if bytes.HasPrefix(raw, []byte{0xff, 0xfe}) {
		order = binary.LittleEndian
	} else if bytes.HasPrefix(raw, []byte{0xfe, 0xff}) {
		order = binary.BigEndian
	}
	if order != nil {
		raw = raw[2:]
		if len(raw)%2 != 0 {
			return nil, fmt.Errorf("truncated UTF-16 process registry")
		}
		units := make([]uint16, len(raw)/2)
		for i := range units {
			units[i] = order.Uint16(raw[2*i:])
			if units[i] >= 0xdc00 && units[i] <= 0xdfff && (i == 0 || units[i-1] < 0xd800 || units[i-1] > 0xdbff) {
				return nil, fmt.Errorf("invalid UTF-16 process registry")
			}
		}
		for i, unit := range units {
			if unit >= 0xd800 && unit <= 0xdbff && (i+1 == len(units) || units[i+1] < 0xdc00 || units[i+1] > 0xdfff) {
				return nil, fmt.Errorf("invalid UTF-16 process registry")
			}
		}
		raw = []byte(string(utf16.Decode(units)))
	}
	if !utf8.Valid(raw) {
		return nil, errors.New("invalid UTF-8 process registry")
	}
	return raw, nil
}

package raidphase

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/netip"
	"net/url"
	"strconv"
	"sync/atomic"
	"time"
)

const rpcBytes = 8 << 20

// RPC is a single pinned loopback SDK endpoint. Verify must check the selected
// realm's recorded process identity and native listener ownership within ctx.
// A nil verifier is refused: an owner token cannot establish endpoint ownership.
// The transport must honor request contexts; nil uses a proxy-free HTTP transport.
type RPC struct {
	endpoint string
	verify   func(context.Context) error
	client   http.Client
	sequence atomic.Uint64
}

func NewRPC(endpoint string, verify func(context.Context) error, transport http.RoundTripper) (*RPC, error) {
	if verify == nil {
		return nil, fmt.Errorf("SDK RPC requires an ownership verifier")
	}
	if _, err := rpcTarget(endpoint); err != nil {
		return nil, err
	}
	if transport == nil {
		transport = &http.Transport{MaxIdleConnsPerHost: 10, IdleConnTimeout: 30 * time.Second, ResponseHeaderTimeout: 15 * time.Second}
	}
	return &RPC{endpoint: endpoint, verify: verify, client: http.Client{
		Transport:     transport,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}}, nil
}

func rpcTarget(endpoint string) (netip.AddrPort, error) {
	u, err := url.Parse(endpoint)
	if err != nil {
		return netip.AddrPort{}, fmt.Errorf("invalid SDK endpoint: %w", err)
	}
	ip, ipErr := netip.ParseAddr(u.Hostname())
	port, portErr := strconv.Atoi(u.Port())
	if u.Scheme != "http" || ipErr != nil || !ip.IsLoopback() || ip.Zone() != "" || portErr != nil || port < 1 || port > 65535 ||
		u.Path != "/rpc" || u.RawPath != "" || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" || u.User != nil || u.Opaque != "" {
		return netip.AddrPort{}, fmt.Errorf("SDK RPC requires a numeric loopback /rpc endpoint and explicit port")
	}
	return netip.AddrPortFrom(ip.Unmap(), uint16(port)), nil
}

func (r *RPC) CloseIdleConnections() { r.client.CloseIdleConnections() }

// Evaluate sends a mutating POST once, with no redirect, fallback endpoint or
// application retry. A lost reply must be reconciled through token-owned stop.
// Both request and reply are bounded; the caller's shorter deadline wins.
func (r *RPC) Evaluate(ctx context.Context, actor, code string) (json.RawMessage, error) {
	ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	if actor == "" {
		return nil, fmt.Errorf("SDK RPC requires an explicit actor")
	}
	if err := context.Cause(ctx); err != nil {
		return nil, err
	}
	if err := r.verify(ctx); err != nil {
		return nil, fmt.Errorf("SDK ownership before request: %w", err)
	}
	id := "phase-" + strconv.FormatUint(r.sequence.Add(1), 10)
	request, err := json.Marshal(struct {
		Version string            `json:"jsonrpc"`
		ID      string            `json:"id"`
		Method  string            `json:"method"`
		Params  map[string]string `json:"params"`
	}{"2.0", id, "script.eval", map[string]string{"char": actor, "code": code}})
	if err != nil {
		return nil, err
	}
	if len(request) > rpcBytes {
		return nil, fmt.Errorf("SDK RPC request exceeds %d bytes", rpcBytes)
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, r.endpoint, bytes.NewReader(request))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	response, err := r.client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("SDK RPC: %w", err)
	}
	defer response.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(response.Body, rpcBytes+1))
	if err != nil {
		return nil, fmt.Errorf("SDK RPC read: %w", err)
	}
	if err := r.verify(ctx); err != nil {
		return nil, fmt.Errorf("SDK ownership after request: %w", err)
	}
	if err := context.Cause(ctx); err != nil {
		return nil, err
	}
	if response.StatusCode != http.StatusOK || len(raw) > rpcBytes {
		return nil, fmt.Errorf("SDK RPC refused HTTP status %d or oversized reply", response.StatusCode)
	}
	var reply struct {
		Version string          `json:"jsonrpc"`
		ID      string          `json:"id"`
		Result  json.RawMessage `json:"result"`
		Error   json.RawMessage `json:"error"`
	}
	if err := json.Unmarshal(raw, &reply); err != nil {
		return nil, fmt.Errorf("invalid SDK RPC reply: %w", err)
	}
	if reply.Version != "2.0" || reply.ID != id || (len(reply.Result) == 0) == (len(reply.Error) == 0) {
		return nil, fmt.Errorf("SDK RPC version, request ID or result/error boundary mismatch")
	}
	if len(reply.Error) != 0 {
		return nil, fmt.Errorf("SDK RPC error: %s", reply.Error)
	}
	var evaluation struct {
		Result json.RawMessage   `json:"result"`
		Errors []json.RawMessage `json:"script_errors"`
	}
	if err := json.Unmarshal(reply.Result, &evaluation); err != nil {
		return nil, fmt.Errorf("invalid script.eval reply: %w", err)
	}
	if len(evaluation.Errors) != 0 || len(evaluation.Result) == 0 {
		return nil, fmt.Errorf("script.eval failed or omitted its result: %s", reply.Result)
	}
	return bytes.Clone(evaluation.Result), nil
}

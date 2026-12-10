package main

// A small, same-origin command dock over the existing viewer and SDK. The SDK
// remains the source of live state; recordings remain the source of replay data.
import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
)

type commandCenter struct {
	v                         *server
	rpcURL, shotsDir, logPath string
	viewerURL                 string
	chars                     []string
	client                    *http.Client
	commandMu                 sync.Mutex // serialize batches, so a double submit cannot interleave them
	historyMu                 sync.Mutex
	history                   []commandRecord
	captures                  *captureService
	thumbMu                   sync.Mutex
	thumbnails                map[string][]byte
}

type commandRecord struct {
	ID         string          `json:"id"`
	T          int64           `json:"t"`
	Characters []string        `json:"characters"`
	Action     string          `json:"action"`
	Code       string          `json:"code,omitempty"`
	Results    []commandResult `json:"results,omitempty"`
}

type commandResult struct {
	Char   string `json:"char"`
	Result any    `json:"result,omitempty"`
	Error  string `json:"error,omitempty"`
}

type liveCharacter struct {
	Char   string `json:"char"`
	Status string `json:"status"`
	Error  string `json:"error,omitempty"`
	State  any    `json:"state,omitempty"`
}

func newCommandCenter(v *server) *commandCenter {
	c := &commandCenter{v: v, client: &http.Client{Timeout: 5 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
	v.HandleFunc("GET /command", c.page)
	v.HandleFunc("GET /api/command/state", c.state)
	v.HandleFunc("GET /api/command/events", c.events)
	v.HandleFunc("POST /api/command", c.execute)
	v.HandleFunc("GET /api/screenshots", c.screenshots)
	v.HandleFunc("GET /api/screenshots/file/{name}", c.screenshot)
	v.HandleFunc("GET /api/screenshots/thumb/{name}", c.screenshotThumbnail)
	c.captures = newCaptureService(c)
	return c
}

func localHost(host string) bool {
	return strings.EqualFold(host, "localhost") || (net.ParseIP(host) != nil && net.ParseIP(host).IsLoopback())
}

func validateRPC(raw string) error {
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "http" || !localHost(u.Hostname()) || u.User != nil || u.RawQuery != "" || u.Fragment != "" || u.Path != "/rpc" {
		return errors.New("--rpc must be a loopback HTTP SDK endpoint, e.g. http://127.0.0.1:8780/rpc")
	}
	return nil
}

func (c *commandCenter) page(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Security-Policy", "frame-ancestors 'self'")
	w.Header().Set("X-Frame-Options", "SAMEORIGIN")
	if err := templates().ExecuteTemplate(w, "command.html", map[string]any{"Title": c.v.title}); err != nil {
		http.Error(w, err.Error(), 500)
	}
}

func (c *commandCenter) call(ctx context.Context, method string, params any) (any, error) {
	if c.rpcURL == "" {
		return nil, errors.New("SDK controls are disabled; launch azview with --host 127.0.0.1 --rpc http://127.0.0.1:8780/rpc")
	}
	b, err := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, "POST", c.rpcURL, bytes.NewReader(b))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := c.client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("SDK unavailable: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return nil, fmt.Errorf("SDK returned HTTP %d", resp.StatusCode)
	}
	var out struct {
		Result any `json:"result"`
		Error  *struct {
			Message string `json:"message"`
		} `json:"error"`
	}
	if err = json.NewDecoder(io.LimitReader(resp.Body, 4<<20)).Decode(&out); err != nil {
		return nil, fmt.Errorf("invalid SDK reply: %w", err)
	}
	if out.Error != nil {
		return nil, errors.New(out.Error.Message)
	}
	return out.Result, nil
}

func (c *commandCenter) sessions(ctx context.Context) ([]liveCharacter, error) {
	res, err := c.call(ctx, "sessions.list", map[string]any{})
	if err != nil {
		return nil, err
	}
	b, _ := json.Marshal(res)
	var sessions []liveCharacter
	if err = json.Unmarshal(b, &sessions); err != nil {
		return nil, fmt.Errorf("invalid session list: %w", err)
	}
	sessions = slices.DeleteFunc(sessions, func(s liveCharacter) bool { return len(c.chars) > 0 && !slices.Contains(c.chars, s.Char) })
	sort.Slice(sessions, func(i, j int) bool { return sessions[i].Char < sessions[j].Char })
	if len(sessions) > 32 {
		sessions = sessions[:32]
	}
	return sessions, nil
}

func (c *commandCenter) state(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	ctx, cancel := context.WithTimeout(r.Context(), 6*time.Second)
	defer cancel()
	sessions, err := c.sessions(ctx)
	var wg sync.WaitGroup
	for i := range sessions {
		if sessions[i].Status != "in_world" {
			continue
		}
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			// api.call does not consume the agent's script.eval event/error cursor.
			state, e := c.call(ctx, "api.call", map[string]any{"char": sessions[i].Char, "fn": "me.status", "args": []any{}})
			if e != nil {
				sessions[i].Error = e.Error()
			} else {
				sessions[i].State = state
			}
		}(i)
	}
	wg.Wait()
	s := c.v.s
	s.mu.RLock()
	recorded := []map[string]any{}
	for _, p := range s.players {
		if len(c.chars) > 0 && !slices.Contains(c.chars, p.Name) {
			continue
		}
		row := map[string]any{"char": p.Name, "class": p.Cls, "damage": 0.0, "taken": 0.0, "kills": 0, "deaths": 0}
		if len(p.Track) > 0 {
			row["sample"] = p.Track[len(p.Track)-1]
		}
		var dealt, taken float64
		for _, e := range p.hits {
			dealt += N(e, "amount")
		}
		for _, e := range s.byEv["damage"] {
			if S(e, "char") == p.Name && Truthy(e["taken"]) {
				taken += N(e, "amount")
			}
		}
		row["damage"], row["taken"] = dealt, taken
		for _, kind := range []string{"kill", "death"} {
			n := 0
			for _, e := range s.byEv[kind] {
				if S(e, "char") == p.Name {
					n++
				}
			}
			if kind == "kill" {
				row["kills"] = n
			} else {
				row["deaths"] = n
			}
		}
		recorded = append(recorded, row)
	}
	start, last := s.Start, s.last
	s.mu.RUnlock()
	c.historyMu.Lock()
	history := append([]commandRecord{}, c.history...)
	c.historyMu.Unlock()
	msg := ""
	if err != nil {
		msg = err.Error()
	}
	if sessions == nil {
		sessions = []liveCharacter{}
	}
	writeJSON(w, map[string]any{"t": time.Now().UnixMilli(), "title": c.v.title, "controls": c.rpcURL != "", "connected": err == nil,
		"error": msg, "sessions": sessions, "recorded": recorded, "start": start, "last": last, "history": history, "screenshots": c.shotsDir != ""})
}

func (c *commandCenter) events(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	char, kind := r.URL.Query().Get("char"), r.URL.Query().Get("kind")
	s := c.v.s
	s.mu.RLock()
	defer s.mu.RUnlock()
	out := []Ev{}
	for i := len(s.feed) - 1; i >= 0 && len(out) < 150; i-- {
		e := s.feed[i]
		if len(c.chars) > 0 && !slices.Contains(c.chars, S(e, "char")) {
			continue
		}
		if char != "" && S(e, "char") != char {
			continue
		}
		if kind == "activity" && S(e, "type") == "api" {
			continue
		}
		if kind != "" && kind != "activity" && !slices.Contains(strings.Split(kind, ","), S(e, "type")) {
			continue
		}
		out = append(out, e)
	}
	slices.Reverse(out)
	writeJSON(w, out)
}

// This is an opt-in local control surface, not a remote RPC proxy. In addition to
// binding locally, reject rebinding hosts, cross-site writes and ordinary forms.
func commandRequestAllowed(r *http.Request) bool {
	host := r.Host
	if h, _, err := net.SplitHostPort(host); err == nil {
		host = h
	}
	remote, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil || !localHost(host) || net.ParseIP(remote) == nil || !net.ParseIP(remote).IsLoopback() {
		return false
	}
	if origin := r.Header.Get("Origin"); origin != "" && origin != "http://"+r.Host {
		return false
	}
	if site := r.Header.Get("Sec-Fetch-Site"); site != "" && site != "same-origin" && site != "none" {
		return false
	}
	return r.Header.Get("X-Leeroy-Command") == "1" && strings.Split(r.Header.Get("Content-Type"), ";")[0] == "application/json"
}

type commandInput struct {
	Characters []string `json:"characters"`
	Action     string   `json:"action"`
	Code       string   `json:"code"`
	Text       string   `json:"text"`
	Peer       string   `json:"peer"`
	Channel    string   `json:"channel"`
	ID         uint64   `json:"id"`
	Choice     string   `json:"choice"`
}

// A long bracket literal preserves arbitrary UTF-8 without letting text become
// Lua. The extra newline is the one Lua discards immediately after an opener.
func luaString(s string) string {
	eq := ""
	for strings.Contains(s, "]"+eq+"]") {
		eq += "="
	}
	return "[" + eq + "[\n" + s + "]" + eq + "]"
}

func commandCode(in commandInput) (string, error) {
	switch in.Action {
	case "eval":
		if strings.TrimSpace(in.Code) == "" || len(in.Code) > 12000 {
			return "", errors.New("enter Lua code (maximum 12000 bytes)")
		}
		return in.Code, nil
	case "stop":
		return `task.stop(); on_tick=nil; return {move=move.stop(), combat=combat.stop(), cast=spells.stop_casting(), repeat_cast=spells.stop_auto_repeat(), tasks=task.list()}`, nil
	case "pause":
		return `local changed={} for _,t in ipairs(task.list()) do if t.state=="waiting" and task.pause(t.id) then table.insert(changed,t.id) end end return {paused=changed,tasks=task.list()}`, nil
	case "resume":
		return `local changed={} for _,t in ipairs(task.list()) do if t.state=="paused" and task.resume(t.id) then table.insert(changed,t.id) end end return {resumed=changed,tasks=task.list()}`, nil
	case "say":
		if strings.TrimSpace(in.Text) == "" || len(in.Text) > 255 {
			return "", errors.New("chat text must be 1–255 bytes")
		}
		if in.Channel != "say" && in.Channel != "party" {
			return "", errors.New("choose say or party")
		}
		return "return chat." + in.Channel + "(" + luaString(in.Text) + ")", nil
	case "invite":
		if in.Peer == "" || len(in.Peer) > 24 {
			return "", errors.New("enter a character name to invite")
		}
		return "return group.invite(" + luaString(in.Peer) + ")", nil
	case "accept":
		return "return group.accept()", nil
	case "answer":
		if in.ID == 0 || in.Choice == "" || len(in.Choice) > 512 {
			return "", errors.New("enter the attention event ID and a choice")
		}
		return fmt.Sprintf("return answer(%d,%s)", in.ID, luaString(in.Choice)), nil
	default:
		return "", errors.New("unknown command action")
	}
}

func (c *commandCenter) execute(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	if c.rpcURL == "" {
		http.Error(w, "controls disabled: start with --rpc", http.StatusForbidden)
		return
	}
	if !commandRequestAllowed(r) {
		http.Error(w, "local same-origin JSON command required", http.StatusForbidden)
		return
	}
	var in commandInput
	d := json.NewDecoder(http.MaxBytesReader(w, r.Body, 24<<10))
	d.DisallowUnknownFields()
	if err := d.Decode(&in); err != nil {
		http.Error(w, "invalid command: "+err.Error(), 400)
		return
	}
	if err := d.Decode(new(any)); err != io.EOF {
		http.Error(w, "expected one JSON command", 400)
		return
	}
	if len(in.Characters) == 0 || len(in.Characters) > 32 {
		http.Error(w, "select 1–32 characters", 400)
		return
	}
	seen := map[string]bool{}
	for _, n := range in.Characters {
		if seen[n] {
			http.Error(w, "duplicate character", 400)
			return
		}
		seen[n] = true
	}
	code, err := commandCode(in)
	if err != nil {
		http.Error(w, err.Error(), 400)
		return
	}
	c.commandMu.Lock()
	defer c.commandMu.Unlock()
	sessions, err := c.sessions(r.Context())
	if err != nil {
		http.Error(w, err.Error(), 502)
		return
	}
	for _, n := range in.Characters {
		if !slices.ContainsFunc(sessions, func(s liveCharacter) bool { return s.Char == n && s.Status == "in_world" }) {
			http.Error(w, "character not available in world: "+n, 400)
			return
		}
	}
	now := time.Now()
	record := commandRecord{ID: fmt.Sprintf("%x", now.UnixNano()), T: now.UnixMilli(), Characters: in.Characters, Action: in.Action, Code: code}
	// Keep a durable intent before making a potentially ambiguous network call.
	if err = c.record(record); err != nil {
		http.Error(w, "cannot record command: "+err.Error(), 500)
		return
	}
	for _, n := range in.Characters {
		result, e := c.call(r.Context(), "script.eval", map[string]any{"char": n, "code": code})
		row := commandResult{Char: n, Result: result}
		if e != nil {
			row.Error = e.Error() + " (delivery may be unknown; inspect state before retrying)"
		}
		record.Results = append(record.Results, row)
	}
	err = c.record(record)
	if err != nil {
		writeJSON(w, map[string]any{"results": record.Results, "warning": "command sent, but result audit failed: " + err.Error()})
		return
	}
	writeJSON(w, record)
}

func (c *commandCenter) record(record commandRecord) error {
	c.historyMu.Lock()
	defer c.historyMu.Unlock()
	if c.logPath != "" {
		if err := os.MkdirAll(filepath.Dir(c.logPath), 0o755); err != nil {
			return err
		}
		f, err := os.OpenFile(c.logPath, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o600)
		if err != nil {
			return err
		}
		err = json.NewEncoder(f).Encode(record)
		if err == nil {
			err = f.Sync()
		}
		closeErr := f.Close()
		if err != nil {
			return err
		}
		if closeErr != nil {
			return closeErr
		}
	}
	if n := len(c.history); n > 0 && c.history[n-1].ID == record.ID {
		c.history[n-1] = record
	} else {
		c.history = append(c.history, record)
	}
	if len(c.history) > 50 {
		c.history = c.history[len(c.history)-50:]
	}
	return nil
}

func (c *commandCenter) loadHistory() {
	if c.logPath == "" {
		return
	}
	f, err := os.Open(c.logPath)
	if err != nil {
		return
	}
	defer f.Close()
	s := bufio.NewScanner(f)
	s.Buffer(make([]byte, 4096), 1<<20)
	for s.Scan() {
		var rec commandRecord
		if json.Unmarshal(s.Bytes(), &rec) != nil {
			continue
		}
		if n := len(c.history); n > 0 && c.history[n-1].ID == rec.ID {
			c.history[n-1] = rec
		} else {
			c.history = append(c.history, rec)
		}
		if len(c.history) > 50 {
			c.history = c.history[len(c.history)-50:]
		}
	}
}

type screenshotFile struct {
	Name        string         `json:"name"`
	T           int64          `json:"t"`
	Size        int64          `json:"size"`
	URL         string         `json:"url"`
	Thumbnail   string         `json:"thumbnail"`
	Kind        string         `json:"kind"`
	Width       int            `json:"width"`
	Height      int            `json:"height"`
	RecordedT   float64        `json:"recorded_t,omitempty"`
	MetadataURL string         `json:"metadata_url,omitempty"`
	Origin      *captureOrigin `json:"origin,omitempty"`
}

func imageExtension(name string) bool {
	return slices.Contains([]string{".png", ".jpg", ".jpeg", ".webp"}, strings.ToLower(filepath.Ext(name)))
}

func (c *commandCenter) screenshotPath(name string) (string, error) {
	if c.shotsDir == "" || name == "" || name != filepath.Base(name) || strings.ContainsAny(name, "/\\:") || !imageExtension(name) {
		return "", errors.New("invalid screenshot")
	}
	root, err := filepath.EvalSymlinks(c.shotsDir)
	if err != nil {
		return "", err
	}
	path, err := filepath.EvalSymlinks(filepath.Join(root, name))
	if err != nil {
		return "", err
	}
	rel, err := filepath.Rel(root, path)
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) || filepath.IsAbs(rel) {
		return "", errors.New("screenshot outside configured folder")
	}
	return path, nil
}

func (c *commandCenter) screenshots(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	out := []screenshotFile{}
	if c.shotsDir != "" {
		entries, err := os.ReadDir(c.shotsDir)
		if err != nil && !os.IsNotExist(err) {
			http.Error(w, "cannot read screenshot folder: "+err.Error(), 500)
			return
		}
		for _, e := range entries {
			if e.IsDir() || !imageExtension(e.Name()) {
				continue
			}
			path, err := c.screenshotPath(e.Name())
			if err != nil {
				continue
			}
			st, err := os.Stat(path)
			if err != nil || !st.Mode().IsRegular() || st.Size() > 32<<20 {
				continue
			}
			cfg, _, err := screenshotConfig(path)
			if err != nil {
				continue
			}
			version := fmt.Sprintf("?v=%d", st.ModTime().UnixNano())
			shot := screenshotFile{Name: e.Name(), T: st.ModTime().UnixMilli(), Size: st.Size(), URL: "/api/screenshots/file/" + url.PathEscape(e.Name()) + version, Thumbnail: "/api/screenshots/thumb/" + url.PathEscape(e.Name()) + version, Kind: "external", Width: cfg.Width, Height: cfg.Height}
			if meta := readCaptureMetadata(c.shotsDir, e.Name()); meta != nil {
				shot.Kind = "headless-map"
				shot.RecordedT = meta.Scene.T
				shot.MetadataURL = meta.MetadataURL
				shot.Origin = &meta.Scene.Origin
			}
			out = append(out, shot)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].T == out[j].T {
			return out[i].Name < out[j].Name
		}
		return out[i].T > out[j].T
	})
	if len(out) > 100 {
		out = out[:100]
	}
	writeJSON(w, map[string]any{"enabled": c.shotsDir != "", "files": out})
}

func (c *commandCenter) screenshot(w http.ResponseWriter, r *http.Request) {
	path, err := c.screenshotPath(r.PathValue("name"))
	if err != nil {
		http.NotFound(w, r)
		return
	}
	f, err := os.Open(path)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() || st.Size() > 32<<20 {
		http.NotFound(w, r)
		return
	}
	// Sniff rather than trusting the extension; never serve executable HTML/SVG.
	head := make([]byte, 512)
	n, _ := f.Read(head)
	mime := http.DetectContentType(head[:n])
	if !slices.Contains([]string{"image/png", "image/jpeg", "image/webp"}, mime) {
		http.Error(w, "unsupported image content", 415)
		return
	}
	_, _ = f.Seek(0, io.SeekStart)
	w.Header().Set("Content-Type", mime)
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Cache-Control", "no-cache")
	http.ServeContent(w, r, st.Name(), st.ModTime(), f)
}

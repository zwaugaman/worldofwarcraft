package raidphase

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"
)

// Evaluate runs one script.eval on an explicitly routed actor. Implementations
// must verify the pinned process/listener and honor ctx. RPC.Evaluate supplies
// the wire boundary; its required verifier supplies native ownership checks.
type Evaluate func(ctx context.Context, actor, code string) (json.RawMessage, error)

type LuaActor struct {
	Driver string
	Config json.RawMessage
}

// LuaBackend runs the existing preparation helper and drivers unchanged. The
// actor set, sources and configs are captured at construction, not rediscovered
// during a phase. A successful start caches one helper in that actor's engine;
// samples use it, while stop always includes the helper to handle a lost start.
type LuaBackend struct {
	evaluate Evaluate
	control  string
	version  string
	actors   map[string]luaActor
}

type luaActor struct{ driver, config string }

func NewLuaBackend(control string, actors map[string]LuaActor, evaluate Evaluate) (*LuaBackend, error) {
	if strings.TrimSpace(control) == "" || len(actors) == 0 || evaluate == nil {
		return nil, fmt.Errorf("preparation requires a helper, explicit actors and an evaluator")
	}
	b := &LuaBackend{evaluate: evaluate, control: control, version: fmt.Sprintf("%x", sha256.Sum256([]byte(control))), actors: map[string]luaActor{}}
	for name, actor := range actors {
		if name == "" || strings.TrimSpace(actor.Driver) == "" {
			return nil, fmt.Errorf("preparation requires a named actor and driver")
		}
		config := actor.Config
		if len(config) == 0 {
			config = json.RawMessage(`{}`)
		}
		if !json.Valid(config) {
			return nil, fmt.Errorf("%s: invalid preparation config", name)
		}
		var value any
		decoder := json.NewDecoder(bytes.NewReader(config))
		decoder.UseNumber()
		if err := decoder.Decode(&value); err != nil {
			return nil, err
		}
		if _, ok := value.(map[string]any); !ok {
			return nil, fmt.Errorf("%s: preparation config must be an object", name)
		}
		literal, err := luaValue(value)
		if err != nil {
			return nil, fmt.Errorf("%s: %w", name, err)
		}
		b.actors[name] = luaActor{actor.Driver, literal}
	}
	return b, nil
}

// Lua 5.1 does not support JSON's \u escapes or Go's \x escapes. Fixed-width
// decimal byte escapes preserve UTF-8 and prevent strings from becoming code.
func luaString(value string) string {
	var out strings.Builder
	out.WriteByte('"')
	for _, b := range []byte(value) {
		if b >= 32 && b <= 126 && b != '"' && b != '\\' {
			out.WriteByte(b)
		} else {
			fmt.Fprintf(&out, "\\%03d", b)
		}
	}
	out.WriteByte('"')
	return out.String()
}

func luaValue(value any) (string, error) {
	switch v := value.(type) {
	case nil:
		return "nil", nil
	case string:
		return luaString(v), nil
	case bool:
		return strconv.FormatBool(v), nil
	case json.Number:
		f, err := v.Float64()
		if err != nil || math.IsNaN(f) || math.IsInf(f, 0) {
			return "", fmt.Errorf("config number is outside Lua's finite range")
		}
		return string(v), nil
	case []any:
		entries := make([]string, len(v))
		for i, item := range v {
			encoded, err := luaValue(item)
			if err != nil {
				return "", err
			}
			entries[i] = fmt.Sprintf("[%d]=%s", i+1, encoded)
		}
		return "{" + strings.Join(entries, ",") + "}", nil
	case map[string]any:
		keys := make([]string, 0, len(v))
		for key := range v {
			keys = append(keys, key)
		}
		sort.Strings(keys)
		entries := make([]string, 0, len(keys))
		for _, key := range keys {
			encoded, err := luaValue(v[key])
			if err != nil {
				return "", err
			}
			entries = append(entries, "["+luaString(key)+"]="+encoded)
		}
		return "{" + strings.Join(entries, ",") + "}", nil
	default:
		return "", fmt.Errorf("unsupported config value %T", value)
	}
}

func (b *LuaBackend) call(ctx context.Context, actor, owner, code string, target any) (json.RawMessage, error) {
	if _, ok := b.actors[actor]; !ok || owner == "" {
		return nil, fmt.Errorf("preparation requires a configured actor and nonempty owner")
	}
	if err := context.Cause(ctx); err != nil {
		return nil, err
	}
	raw, err := b.evaluate(ctx, actor, code)
	if err != nil {
		return nil, err
	}
	if err := context.Cause(ctx); err != nil {
		return nil, err
	}
	trimmed := bytes.TrimSpace(raw)
	if len(trimmed) == 0 || trimmed[0] != '{' {
		return nil, fmt.Errorf("%s: preparation reply must be an object", actor)
	}
	if err := json.Unmarshal(raw, target); err != nil {
		return nil, fmt.Errorf("%s: invalid preparation reply: %w", actor, err)
	}
	return bytes.Clone(raw), nil
}

func (b *LuaBackend) helper() string {
	return "local control=(function()\n" + b.control + "\nend)();\n"
}

func (b *LuaBackend) Start(ctx context.Context, actor, owner string) (Start, error) {
	a := b.actors[actor]
	code := b.helper() + "local result=control.start(" + luaString(owner) + "," + a.config + ",function()\n" + a.driver + "\nend);\n" +
		"raid_prepare_go_control={owner=" + luaString(owner) + ",version=" + luaString(b.version) + ",control=control};return result"
	var value Start
	_, err := b.call(ctx, actor, owner, code, &value)
	return value, err
}

func (b *LuaBackend) Sample(ctx context.Context, actor, owner string) (Sample, error) {
	code := "local cache=raid_prepare_go_control;" +
		"if type(cache)~='table' or cache.owner~=" + luaString(owner) + " or cache.version~=" + luaString(b.version) +
		" or type(cache.control)~='table' or type(cache.control.sample)~='function' then error('preparation helper cache unavailable') end;" +
		"return cache.control.sample(" + luaString(owner) + ")"
	var value Sample
	raw, err := b.call(ctx, actor, owner, code, &value)
	value.Raw = raw
	return value, err
}

func (b *LuaBackend) Stop(ctx context.Context, actor, owner string) (Stop, error) {
	code := b.helper() + "local result=control.stop(" + luaString(owner) + ");local cache=raid_prepare_go_control;" +
		"if result.stopped and type(cache)=='table' and cache.owner==" + luaString(owner) + " then raid_prepare_go_control=nil end;return result"
	var value Stop
	_, err := b.call(ctx, actor, owner, code, &value)
	return value, err
}

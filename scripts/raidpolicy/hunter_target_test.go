package raidpolicy

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/pthm/leeroy/azsdk/script"
)

func hunterSource(t *testing.T) (string, string) {
	t.Helper()
	path := os.Getenv("LEEROY_HUNTER_POLICY_SOURCE")
	if path == "" {
		path = "../anubrekhan_tactics.lua"
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	text := string(raw)
	between := func(start, end string) string {
		_, tail, ok := strings.Cut(text, start)
		if !ok {
			t.Fatal("missing policy boundary", start)
		}
		body, _, ok := strings.Cut(tail, end)
		if !ok {
			t.Fatal("missing policy boundary", end)
		}
		return body
	}
	base, err := os.ReadFile(filepath.Join("fixtures", "hunter_target_base.lua"))
	if err != nil {
		t.Fatal(err)
	}
	prefix := string(base) + "\nlocal function cast_boundary(" + between("    local function cast_boundary(", "    local function refresh(")
	prefix += "\n" + between("-- BEGIN verified boss finish policy", "-- END verified boss finish policy")
	if strings.Contains(text, "-- BEGIN range-aware hunter targeting") {
		prefix += "\n" + between("-- BEGIN range-aware hunter targeting", "-- END range-aware hunter targeting")
	} else {
		// Captured earlier policies kept the original target for both actors.
		prefix += "\nlocal function hunter_target(target) return target,target end\n"
	}
	rotation := "local target,pet_target=hunter_target('close',guards,scarabs);local u=unit(target);\n" +
		between("                        elseif class==\"hunter\" then", "                        elseif class==\"shaman\" then")
	return prefix, rotation
}

func runHunterPolicy(t *testing.T, code string) {
	t.Helper()
	e := script.NewEngine(func(string, ...any) {}, nil)
	defer e.Close()
	if _, err := e.Eval(code); err != nil {
		t.Fatal(err)
	}
}

func TestHunterRangeAwareTargeting(t *testing.T) {
	prefix, rotation := hunterSource(t)
	raw, err := os.ReadFile(filepath.Join("fixtures", "hunter_targeting.json"))
	if err != nil {
		t.Fatal(err)
	}
	var rows []struct{ Name, Fixture string }
	if err := json.Unmarshal(raw, &rows); err != nil {
		t.Fatal(err)
	}
	for _, row := range rows {
		t.Run(row.Name, func(t *testing.T) {
			runHunterPolicy(t, prefix+"\n"+strings.ReplaceAll(row.Fixture, "<HUNTER_ROTATION>", rotation))
		})
	}
}

func TestNativeHunterDeadzoneReplay(t *testing.T) {
	prefix, _ := hunterSource(t)
	raw, err := os.ReadFile(filepath.Join("..", "testdata", "native_hunter_deadzone.json"))
	if err != nil {
		t.Fatal(err)
	}
	var data struct {
		SourceSHA256 string `json:"source_sha256"`
		Attempts     []struct {
			Name, Target string
			Check        struct {
				Distance *float64 `json:"distance_yards"`
			}
			Outcome struct {
				OK    *bool `json:"ok"`
				Error struct{ Code string }
			}
		}
	}
	if err := json.Unmarshal(raw, &data); err != nil {
		t.Fatal(err)
	}
	if len(data.Attempts) == 0 || len(data.SourceSHA256) != 64 {
		t.Fatal("native refusal fixture needs attempts and a source report hash")
	}
	for i, row := range data.Attempts {
		t.Run(fmt.Sprintf("%02d_%s", i, row.Name), func(t *testing.T) {
			if row.Name == "" || row.Target == "" || row.Check.Distance == nil || math.IsNaN(*row.Check.Distance) ||
				math.IsInf(*row.Check.Distance, 0) || *row.Check.Distance < 0 ||
				row.Outcome.OK == nil || *row.Outcome.OK || row.Outcome.Error.Code != "too_close" {
				t.Fatal("replay requires an identified native refusal and an observed finite distance")
			}
			code := fmt.Sprintf("\nunits_by_guid[%q]=units_by_guid.close;units_by_guid.close.guid=%q;units_by_guid.close.distance=%.17g;native_refusal=true;assert(not cast(%q,%q,nil,nil,nil,9));assert(#submissions==0)",
				row.Target, row.Target, *row.Check.Distance, row.Name, row.Target)
			runHunterPolicy(t, prefix+code)
		})
	}
}

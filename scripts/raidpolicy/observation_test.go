package raidpolicy

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"github.com/pthm/leeroy/azsdk/script"
)

// The same behavior cases can be run in a pinned native SDK's Lua scheduler
// without building a new executable on a memory-constrained development host.
func TestObservationAndEscortPolicy(t *testing.T) {
	data, err := os.ReadFile(filepath.Join("fixtures", "observation.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct{ Name, Fixture, Check string }
	if err := json.Unmarshal(data, &cases); err != nil {
		t.Fatal(err)
	}
	phase, err := os.ReadFile(filepath.Join("..", "anubrekhan_phases.lua"))
	if err != nil {
		t.Fatal(err)
	}
	controller, err := os.ReadFile(filepath.Join("..", "anubrekhan_tactics.lua"))
	if err != nil {
		t.Fatal(err)
	}
	for _, row := range cases {
		t.Run(row.Name, func(t *testing.T) {
			e := script.NewEngine(func(string, ...any) {}, nil)
			t.Cleanup(e.Close)
			code := "anubrekhan_phase_policy=(function() " + string(phase) + " end)();" + combatFixture + row.Fixture + "\n" + string(controller)
			if _, err := e.Eval(code); err != nil {
				t.Fatal(err)
			}
			e.CallTick()
			if _, err := e.Eval("local s=concurrency_probe_state;" + row.Check); err != nil {
				t.Fatal(err)
			}
		})
	}
}

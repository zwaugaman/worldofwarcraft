package raidpolicy

import (
	"encoding/json"
	"os"
	"strings"
	"testing"

	"github.com/pthm/leeroy/azsdk/script"
)

// These templates exercise the current controller body, rather than a retained
// copy. The same cases also run in the actual SDK task scheduler during native
// acceptance; this portable check does not start a character or world.
func TestOpeningAndCastRegressions(t *testing.T) {
	controller, err := os.ReadFile("../anubrekhan_tactics.lua")
	if err != nil {
		t.Fatal(err)
	}
	between := func(start, end string) string {
		_, tail, ok := strings.Cut(string(controller), start)
		if !ok {
			t.Fatal("missing policy boundary", start)
		}
		body, _, ok := strings.Cut(tail, end)
		if !ok {
			t.Fatal("missing policy boundary", end)
		}
		return body
	}
	bodies := map[string]string{
		"<RAID_READY>":        "local function tank_seed_ready()" + between("    local function tank_seed_ready()", "    local function stationary_pull()"),
		"<RAID_CAST>":         "local function cast_boundary(" + between("    local function cast_boundary(", "    local function refresh("),
		"<RAID_UNIT>":         "local function unit(" + between("    local function unit(", "    local function creatures("),
		"<RAID_PALADIN_HEAL>": "if power.current<power.max*.7 then" + between("                        if power.current<power.max*.7 then", "                    elseif class==\"druid\" then"),
		"<RAID_OPENING>":      between("-- BEGIN native pre-pull protection", "-- END native pre-pull protection"),
		"<RAID_FINISH>":       between("-- BEGIN verified boss finish policy", "-- END verified boss finish policy"),
		"<RAID_RECOVERY>":     "local function recovery_tick()\nlocal recovery_hold=false" + between("            local recovery_hold=false", "            if not swarm and not kiting then") + "\nreturn recovery_hold\nend\n",
		"<RAID_HEALER>":       "local function healer_tick()\n" + between("-- BEGIN owned healer support", "-- END owned healer support") + "\nend\n",
	}
	clearance, err := os.ReadFile("../raid_clearance.py")
	if err != nil {
		t.Fatal(err)
	}
	_, tail, ok := strings.Cut(string(clearance), "HELPER=r'''")
	if !ok {
		t.Fatal("missing clearance helper")
	}
	bodies["<RAID_CLEARANCE>"], _, _ = strings.Cut(tail, "'''")
	data, err := os.ReadFile("fixtures/opening_and_cast.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct{ Name, Template string }
	if err := json.Unmarshal(data, &cases); err != nil {
		t.Fatal(err)
	}
	for _, row := range cases {
		t.Run(row.Name, func(t *testing.T) {
			code := row.Template
			for token, body := range bodies {
				code = strings.ReplaceAll(code, token, body)
			}
			e := script.NewEngine(func(string, ...any) {}, nil)
			defer e.Close()
			if _, err := e.Eval(code); err != nil {
				t.Fatal(err)
			}
		})
	}
}

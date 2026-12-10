package session

import (
	"encoding/binary"
	"encoding/json"
	"fmt"
	"sync"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/script"
	"github.com/pthm/leeroy/azsdk/types"
)

func repeatTargetBot(t *testing.T) *Bot {
	t.Helper()
	previousDir := spellsDir
	t.Cleanup(func() {
		spellsDir, spellsOnce = previousDir, sync.Once{}
		spells, openLock = nil, nil
	})
	spellsOnce = sync.Once{}
	spellsOnce.Do(func() {})
	spells = map[uint32]*spellRec{75: {Name: "Auto Shot", attrsEx2: 0x20}}
	return testBot()
}

// Spell::SendSpellGo / WriteSpellGoTargets: packed caster item and caster,
// count, spell, flags, time, hit count + GUIDs, miss count + GUID/reason.
func repeatTargetPacket(count uint8, hits []uint64, misses []spellMiss) spellGo {
	le := binary.LittleEndian
	p := append(packGUID(11), packGUID(11)...)
	p = append(p, count)
	p = le.AppendUint32(p, 75)
	p = le.AppendUint32(p, 0x100)
	p = le.AppendUint32(p, 123456)
	p = append(p, byte(len(hits)))
	for _, guid := range hits {
		p = le.AppendUint64(p, guid)
	}
	p = append(p, byte(len(misses)))
	for _, miss := range misses {
		p = append(le.AppendUint64(p, miss.guid), miss.reason)
	}
	return parseSpellGo(p)
}

func TestAutoRepeatTargetPreservesPacketGUIDsInEvent(t *testing.T) {
	b := repeatTargetBot(t)
	const boss, guard uint64 = 17379391229720003283, 17379391240071545878
	cast := b.spellGoCast(repeatTargetPacket(0, []uint64{boss}, []spellMiss{{guard, 7}}))
	if cast.Hits != 1 || len(cast.HitTargets) != 1 || uint64(cast.HitTargets[0]) != boss ||
		len(cast.Misses) != 1 || uint64(cast.Misses[0].Unit.GUID) != guard || cast.Misses[0].Outcome != "immune" {
		t.Fatalf("packet targets lost in cast event: %+v", cast)
	}
	encoded, err := json.Marshal(cast)
	if err != nil {
		t.Fatal(err)
	}
	var decoded struct {
		Targets []string `json:"hit_targets"`
	}
	if err := json.Unmarshal(encoded, &decoded); err != nil || len(decoded.Targets) != 1 || decoded.Targets[0] != fmt.Sprint(boss) {
		t.Fatalf("large GUID lost precision in event JSON: %s (%v)", encoded, err)
	}
}

func TestAutoRepeatTargetOldShotCannotCompleteNewRequest(t *testing.T) {
	b := repeatTargetBot(t)
	const boss, oldGuard uint64 = 17379391229720003283, 17379391240071545878
	bus := script.NewBus("")
	requests := script.NewRequests(bus)
	handle := requests.Start(script.Spec{Op: "spells.cast", Timeout: time.Minute,
		Args:  map[string]any{"spell": 75, "target": gs(boss)},
		Match: castMatchRepeatingTarget(75, 41, true, boss)})
	id := handle["id"].(int)
	done := make(chan map[string]any, 1)
	requests.Observe(id, func(result map[string]any) { done <- result })
	bus.Emit("cast_done", b.spellGoCast(repeatTargetPacket(0, []uint64{oldGuard}, nil)))
	if result := requests.Result(id); result["pending"] != true {
		t.Fatalf("old target's shot completed new target request: %v", result)
	}
	bus.Emit("cast_done", b.spellGoCast(repeatTargetPacket(0, []uint64{boss}, nil)))
	select {
	case result := <-done:
		if result["ok"] != true || result["args"].(map[string]any)["target"] != gs(boss) {
			t.Fatalf("matching target did not complete the request: %v", result)
		}
	case <-time.After(time.Second):
		t.Fatal("matching target's count-zero shot did not complete")
	}
}

func TestAutoRepeatTargetMissIsNotHiddenByAnotherHit(t *testing.T) {
	b := repeatTargetBot(t)
	const boss, oldGuard uint64 = 17379391229720003283, 17379391240071545878
	match := castMatchRepeatingTarget(75, 41, true, boss)
	cast := b.spellGoCast(repeatTargetPacket(0, []uint64{oldGuard}, []spellMiss{{boss, 7}}))
	if result := match(script.Event{Type: "cast_done", Data: cast}); result == nil || result.OK || result.Code != "immune" {
		t.Fatalf("requested target's miss hidden by another target's hit: %+v", result)
	}
	cast = b.spellGoCast(repeatTargetPacket(0, nil, []spellMiss{{oldGuard, 2}}))
	if result := match(script.Event{Type: "cast_done", Data: cast}); result != nil {
		t.Fatalf("another target's resist completed the request: %+v", result)
	}
	cast = b.spellGoCast(repeatTargetPacket(0, []uint64{boss}, []spellMiss{{oldGuard, 2}}))
	if result := match(script.Event{Type: "cast_done", Data: cast}); result == nil || !result.OK {
		t.Fatalf("another target's resist hid the requested target's hit: %+v", result)
	}
}

func TestAutoRepeatTargetKeepsCountCorrelationAndRefusals(t *testing.T) {
	for _, tc := range []struct {
		name      string
		repeating bool
		typ       string
		cast      types.Cast
		want      string
	}{
		{"no_target_evidence", true, "cast_done", types.Cast{Spell: 75, Count: 0, Hits: 1}, "pending"},
		{"wrong_spell", true, "cast_done", types.Cast{Spell: 133, Count: 41, Hits: 1}, "pending"},
		{"other_request_failure", true, "cast_failed", types.Cast{Spell: 75, Count: 42, Code: "moving"}, "pending"},
		{"unsolicited_failure", true, "cast_failed", types.Cast{Spell: 75, Count: 0, Code: "interrupted"}, "pending"},
		{"own_native_failure", true, "cast_failed", types.Cast{Spell: 75, Count: 41, Code: "out_of_range", Detail: "target", Hint: "approach"}, "out_of_range: target: approach"},
		{"regular_unsolicited", false, "cast_done", types.Cast{Spell: 75, Count: 0, Hits: 1}, "pending"},
		{"regular_correlated", false, "cast_done", types.Cast{Spell: 75, Count: 41, Hits: 1}, "ok"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			result := castMatchRepeatingTarget(75, 41, tc.repeating, 123)(script.Event{Type: tc.typ, Data: tc.cast})
			if tc.want == "pending" {
				if result != nil {
					t.Fatalf("unrelated or unproven event resolved request: %+v", result)
				}
			} else if tc.want == "ok" {
				if result == nil || !result.OK {
					t.Fatalf("regular correlated cast changed: %+v", result)
				}
			} else if result == nil || result.OK || result.Code != tc.cast.Code || result.Message != tc.want {
				t.Fatalf("native refusal changed: %+v", result)
			}
		})
	}
}

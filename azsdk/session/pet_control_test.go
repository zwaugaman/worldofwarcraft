package session

import (
	"encoding/binary"
	"encoding/json"
	"fmt"
	"sync"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/script"
	"github.com/pthm/leeroy/azsdk/simtime"
	"github.com/pthm/leeroy/azsdk/types"
)

func controlledSpellFixture(t *testing.T) *Bot {
	t.Helper()
	previousDir := spellsDir
	t.Cleanup(func() { spellsDir, spellsOnce = previousDir, sync.Once{}; spells, openLock = nil, nil })
	spellsOnce = sync.Once{}
	spellsOnce.Do(func() {})
	spells = map[uint32]*spellRec{61696: {Name: "Blood Strike"}, 29060: {Name: "Taunt"}, 29061: {Name: "Bone Barrier"}, 33395: {Name: "Freeze"}}
	b := testBot()
	t.Cleanup(func() { b.lua.Close() })
	return b
}

func putControlledFields(b *Bot, charm, pet uint64) {
	b.world.PutObjectForTest(&client.WorldObject{GUID: b.world.CharGUID(), Values: map[uint16]uint32{client.UnitFieldCharm: uint32(charm), client.UnitFieldCharm + 1: uint32(charm >> 32), client.UnitFieldSummon: uint32(pet), client.UnitFieldSummon + 1: uint32(pet >> 32)}})
}
func petGoPacket(g uint64, count uint8, spell uint32, target uint64) []byte {
	le := binary.LittleEndian
	p := append(packGUID(g), packGUID(g)...)
	p = append(p, count)
	p = le.AppendUint32(p, spell)
	p = le.AppendUint32(p, 0x100)
	p = le.AppendUint32(p, 12345)
	p = append(p, 1)
	p = le.AppendUint64(p, target)
	return append(p, 0)
}

func TestPossessedPetGetGUIDAndRefusalsDoNotUseSummonFallback(t *testing.T) {
	b := controlledSpellFixture(t)
	const npc, pet uint64 = 0xF1300041A3000008, 0xF140000000000001
	putControlledFields(b, 0, pet)
	if b.GetPetGUID() != pet {
		t.Fatal("ordinary pet changed")
	}
	putControlledFields(b, npc, pet)
	if b.GetPetGUID() != 0 {
		t.Fatal("ungranted possession fell back to companion")
	}
	b.world.PutObjectForTest(&client.WorldObject{GUID: npc, TypeID: client.ObjectTypeUnit, Values: map[uint16]uint32{client.UnitFieldHealth: 100, client.UnitFieldMaxHealth: 100}})
	b.pet.read(petSpellsPacket(npc, [10]uint32{uint32(actPassive)<<24 | 61696}))
	b.setupPet()
	packets := 0
	b.world.OnPacketSend = func(uint16, []byte) { packets++ }
	if _, err := b.lua.Eval(`for _,f in ipairs({function() return pet.cast(61696,"12") end,function() return pet.cast_at(33395,1,2,3) end,function() return pet.follow() end,function() return pet.stay() end,function() return pet.react("passive") end}) do local h=f();local r=result(h.id);assert(r.ok==false and r.error.code=="control_pending",json.encode(r)) end`); err != nil {
		t.Fatal(err)
	}
	if packets != 0 {
		t.Fatal("ungranted unit received a command")
	}
}

func TestControlledPetBarIsBoundToUnitAndGeneration(t *testing.T) {
	p := &petBar{}
	state := client.PetControl{GUID: 99, Kind: "possessed", Generation: 4, Granted: true}
	p.readGeneration(petSpellsPacket(98, [10]uint32{uint32(actPassive)<<24 | 61696}), 4)
	if _, ok := p.spellFor(state, 61696); ok {
		t.Fatal("other unit's bar authorized spell")
	}
	p.readGeneration(petSpellsPacket(99, [10]uint32{uint32(actPassive)<<24 | 61696}), 3)
	if p.readyFor(state) {
		t.Fatal("old generation's bar authorized spell")
	}
	p.readGeneration(petSpellsPacket(99, [10]uint32{uint32(actPassive)<<24 | 61696}), 4)
	if _, ok := p.spellFor(state, 61696); !ok {
		t.Fatal("matching cast-only ability lost")
	}
	p.read(binary.LittleEndian.AppendUint64(nil, 0))
	if p.readyFor(state) {
		t.Fatal("removed bar remained ready")
	}
}

func TestControlledPetCastMatchesUnitCountAndGrant(t *testing.T) {
	const npc, other uint64 = 0xF1300041A3000008, 0xF1300041A3000009
	expected := client.PetControl{GUID: npc, Kind: "possessed", Generation: 4, Granted: true}
	current := expected
	spec := controlledPetCastSpec("pet.cast", nil, func() bool { return samePetControl(expected, current) }, expected, 61696, 23)
	for _, tc := range []struct {
		name string
		c    types.Cast
	}{{"old count", types.Cast{CasterGUID: types.GUID(npc), Count: 22, Spell: 61696}}, {"count zero", types.Cast{CasterGUID: types.GUID(npc), Spell: 61696}}, {"wrong unit", types.Cast{CasterGUID: types.GUID(other), Count: 23, Spell: 61696}}, {"wrong spell", types.Cast{CasterGUID: types.GUID(npc), Count: 23, Spell: 29060}}} {
		t.Run(tc.name, func(t *testing.T) {
			if got := spec.Match(script.Event{Type: "pet_cast_done", Data: tc.c}); got != nil {
				t.Fatalf("unrelated completion matched: %+v", got)
			}
		})
	}
	if got := spec.Match(script.Event{Type: "pet_cast_done", Data: types.Cast{CasterGUID: types.GUID(npc), Count: 23, Spell: 61696, Hits: 1}}); got == nil || !got.OK {
		t.Fatalf("matching cast lost: %+v", got)
	}
	if got := spec.Match(script.Event{Type: "pet_cast_failed", Data: types.Cast{Count: 22, Spell: 61696, Code: "not_ready"}}); got != nil {
		t.Fatal("another count's refusal matched")
	}
	if got := spec.Match(script.Event{Type: "pet_cast_failed", Data: types.Cast{Count: 23, Spell: 61696, Code: "dont_report"}}); got == nil || got.OK || got.Code != "out_of_range" {
		t.Fatalf("native refusal lost: %+v", got)
	}
	for _, state := range []client.PetControl{{GUID: npc, Kind: "possessed", Generation: 5, Granted: true}, {GUID: other, Kind: "possessed", Generation: 4, Granted: true}, {GUID: npc, Kind: "possessed", Generation: 4}} {
		current = state
		if got := spec.Check(); got == nil || got.Code != "control_lost" {
			t.Fatalf("loss not refused: %+v", got)
		}
		if got := spec.Match(script.Event{Type: "pet_cast_done", Data: types.Cast{CasterGUID: types.GUID(npc), Count: 23, Spell: 61696, Hits: 1}}); got == nil || got.Code != "control_lost" {
			t.Fatalf("late success after loss: %+v", got)
		}
	}
}

func TestControlledPetRegisteredAPICapturesImmediateNativeReply(t *testing.T) {
	b := controlledSpellFixture(t)
	const pet, boss uint64 = 0xF140000000000001, 0xF130003E2D000001
	putControlledFields(b, 0, pet)
	b.pet.read(petSpellsPacket(pet, [10]uint32{uint32(actPassive)<<24 | 61696, uint32(actPassive)<<24 | 33395}))
	b.setupPet()
	counts := []byte{}
	b.world.OnPacketSend = func(op uint16, data []byte) {
		if op != client.CmsgPetCastSpell {
			return
		}
		if len(data) < 14 {
			t.Fatal("short pet request")
		}
		g := binary.LittleEndian.Uint64(data)
		count := data[8]
		spell := binary.LittleEndian.Uint32(data[9:13])
		counts = append(counts, count)
		// The packet hook precedes the disconnected test transport's error.
		// Prove registration and wait for the bus's asynchronous resolver before
		// that artificial error; no real socket/native timing is inferred here.
		requestID := len(counts)
		if r := b.lua.Reqs.Result(requestID); r == nil || r["pending"] != true {
			t.Fatal("request was not registered before dispatch", r)
		}
		resolved := make(chan map[string]any, 1)
		b.lua.Reqs.Observe(requestID, func(r map[string]any) { resolved <- r })
		b.onPetPacket(smsgSpellGo, petGoPacket(g, count, spell, boss))
		select {
		case r := <-resolved:
			if r["ok"] != true {
				t.Fatal("matching immediate reply failed", r)
			}
		case <-time.After(time.Second):
			t.Fatal("matching immediate reply was lost")
		}
	}
	if _, err := b.lua.Eval(fmt.Sprintf(`h=pet.cast(61696,"%d");r=result(h.id);assert(r.ok==true,json.encode(r));assert(r.args.caster=="%d" and r.args.cast_count>0);assert(r.data.caster_guid=="%d")`, boss, pet, pet)); err != nil {
		t.Fatal(err)
	}
	if _, err := b.lua.Eval(`h=pet.cast_at(33395,1,2,3);r=result(h.id);assert(r.ok==true,json.encode(r))`); err != nil {
		t.Fatal(err)
	}
	if len(counts) != 2 || counts[0] == 0 || counts[1] == 0 || counts[0] == counts[1] {
		t.Fatal("pet requests reused a count", counts)
	}
}

func TestControlledPetWatcherPreservesGUIDAndRejectsTruncation(t *testing.T) {
	b := controlledSpellFixture(t)
	const pet uint64 = 0xF140000000000001
	putControlledFields(b, 0, pet)
	p := petGoPacket(pet, 23, 61696, 0xF130003E2D000001)
	for i := 0; i < len(p); i++ {
		if completePetSpellGo(p[:i]) {
			t.Fatalf("truncated completion accepted at %d", i)
		}
	}
	if !completePetSpellGo(p) {
		t.Fatal("native prefix rejected")
	}
	b.onPetPacket(smsgSpellGo, p)
	events := b.lua.Bus.Query(script.Query{Last: 10})
	var cast types.Cast
	for _, ev := range events {
		if ev.Type == "pet_cast_done" {
			cast = ev.Data.(types.Cast)
		}
	}
	encoded, err := json.Marshal(cast)
	if err != nil {
		t.Fatal(err)
	}
	var out map[string]any
	json.Unmarshal(encoded, &out)
	if out["caster_guid"] != fmt.Sprint(pet) || cast.Count != 23 || cast.Spell != 61696 {
		t.Fatalf("caster precision/correlation lost: %s", encoded)
	}
}

func TestControlledPetNativeBarRefreshIsAtomicForGeneration(t *testing.T) {
	p := &petBar{}
	state := client.PetControl{GUID: 99, Kind: "possessed", Generation: 7, Granted: true}
	packet := petSpellsPacket(99, [10]uint32{uint32(actPassive)<<24 | 61696})
	p.readGeneration(packet, 7)
	done := make(chan struct{})
	go func() {
		defer close(done)
		for i := 0; i < 1000; i++ {
			p.readGeneration(packet, 7)
		}
	}()
	for i := 0; i < 1000; i++ {
		if !p.readyFor(state) {
			t.Fatal("legitimate bar refresh transiently lost control")
		}
	}
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("bar refresh deadlocked")
	}
}

func TestControlledPetBarRemovalAndMalformedSpellListRevokeReadiness(t *testing.T) {
	p := &petBar{}
	s := client.PetControl{GUID: 99, Kind: "possessed", Generation: 7, Granted: true}
	packet := petSpellsPacket(99, [10]uint32{uint32(actPassive)<<24 | 61696})
	for _, bad := range [][]byte{make([]byte, 8), packet[:12], append(append([]byte{}, packet[:58]...), 1)} {
		p.readGeneration(packet, 7)
		if !p.readyFor(s) {
			t.Fatal("control bar fixture is incomplete")
		}
		p.readGeneration(bad, 7)
		if p.readyFor(s) {
			t.Fatal("removed/truncated bar retained authority")
		}
	}
}

func TestControlledPetGrantRequiresFreshBarEvenForSameUnit(t *testing.T) {
	b := controlledSpellFixture(t)
	const unit uint64 = 0xF1300041A3000008
	s := client.PetControl{GUID: unit, Kind: "possessed", Generation: 7, Granted: true}
	b.pet.readGeneration(petSpellsPacket(unit, [10]uint32{uint32(actPassive)<<24 | 61696}), 7)
	if !b.pet.readyFor(s) {
		t.Fatal("invalid fixture")
	}
	b.onPetPacket(client.SmsgClientControlUpdate, append(packGUID(unit), 1))
	if b.pet.readyFor(s) || b.pet.guid != 0 {
		t.Fatal("a new grant promoted a previous bar")
	}
}

func TestControlledPetRegisteredAPIRefusesWithoutDispatch(t *testing.T) {
	b := controlledSpellFixture(t)
	const pet uint64 = 0xF140000000000001
	putControlledFields(b, 0, pet)
	b.setupPet()
	dispatched := 0
	b.world.OnPacketSend = func(uint16, []byte) { dispatched++ }
	if _, err := b.lua.Eval(`h=pet.cast(61696,"12");r=result(h.id);assert(r.error.code=="not_known",json.encode(r))`); err != nil {
		t.Fatal(err)
	}
	b.pet.read(petSpellsPacket(pet, [10]uint32{uint32(actPassive)<<24 | 61696}))
	for i := 0; i < 255; i++ {
		if count, ok := b.castSequences.reserve(simtime.Now(), time.Hour); !ok || count == 0 {
			t.Fatal("could not occupy correlation slots")
		}
	}
	if _, err := b.lua.Eval(`h=pet.cast(61696,"12");r=result(h.id);assert(r.error.code=="cast_busy",json.encode(r))`); err != nil {
		t.Fatal(err)
	}
	if dispatched != 0 {
		t.Fatal("unready/correlation-exhausted cast reached transport", dispatched)
	}
}

func TestControlledPetRegisteredAPIRetainsNativeRefusal(t *testing.T) {
	b := controlledSpellFixture(t)
	const pet uint64 = 0xF140000000000001
	putControlledFields(b, 0, pet)
	b.pet.read(petSpellsPacket(pet, [10]uint32{uint32(actPassive)<<24 | 61696}))
	b.setupPet()
	b.world.OnPacketSend = func(op uint16, data []byte) {
		if op != client.CmsgPetCastSpell {
			return
		}
		resolved := make(chan map[string]any, 1)
		b.lua.Reqs.Observe(1, func(r map[string]any) { resolved <- r })
		packet := binary.LittleEndian.AppendUint32([]byte{data[8]}, 61696)
		// No caster GUID exists in SMSG_PET_CAST_FAILED.
		code := byte(0)
		for i, name := range castResultNames {
			if name == "not_ready" {
				code = byte(i)
				break
			}
		}
		packet = append(packet, code)
		b.onPetPacket(smsgPetCastFailed, packet)
		select {
		case <-resolved:
		case <-time.After(time.Second):
			t.Fatal("native refusal did not resolve")
		}
	}
	if _, err := b.lua.Eval(`h=pet.cast(61696,"12");r=result(h.id);assert(r.ok==false and r.error.code=="not_ready",json.encode(r));assert(r.data.count==r.args.cast_count and r.data.caster_guid==nil)`); err != nil {
		t.Fatal(err)
	}
}

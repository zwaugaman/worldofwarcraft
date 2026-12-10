package client

import (
	"bytes"
	"encoding/binary"
	"math"
	"testing"
)

func controlSelf(w *WorldClient, charm, pet uint64) {
	w.PutObjectForTest(&WorldObject{GUID: w.CharGUID(), Values: map[uint16]uint32{UnitFieldCharm: uint32(charm), UnitFieldCharm + 1: uint32(charm >> 32), UnitFieldSummon: uint32(pet), UnitFieldSummon + 1: uint32(pet >> 32)}})
}
func controlPacket(g uint64, on byte) []byte { return append(packGUIDForTest(g), on) }

func TestPossessedPetSelectionRequiresGrantAndSurvivesRevocation(t *testing.T) {
	w, _ := moveTestClient()
	const npc, other, pet uint64 = 0xF1300041A3000008, 0xF1300041A3000009, 0xF140000000000001
	controlSelf(w, npc, pet)
	if s := w.PetControlSnapshot(); s.GUID != npc || s.Kind != "possessed" || s.Granted {
		t.Fatalf("ungranted charm: %+v", s)
	}
	w.handlePacket(SmsgClientControlUpdate, controlPacket(npc, 1))
	first := w.PetControlSnapshot()
	if !first.Granted || first.GUID != npc || first.Generation == 0 {
		t.Fatalf("grant not selected: %+v", first)
	}
	w.handlePacket(SmsgClientControlUpdate, controlPacket(npc, 0))
	lost := w.PetControlSnapshot()
	if lost.Granted || lost.GUID != npc || lost.Generation == first.Generation {
		t.Fatalf("stale charm was authorized/fell back to summon: %+v", lost)
	}
	w.handlePacket(SmsgClientControlUpdate, controlPacket(npc, 1))
	again := w.PetControlSnapshot()
	if !again.Granted || again.Generation == first.Generation {
		t.Fatalf("same-GUID regrant reused old identity: %+v", again)
	}
	controlSelf(w, other, pet)
	if w.PetControlSnapshot().Granted {
		t.Fatal("another unit's grant authorized replacement charm")
	}
	w.handlePacket(SmsgClientControlUpdate, controlPacket(other, 1))
	if !w.PetControlSnapshot().Granted {
		t.Fatal("replacement grant lost")
	}
	controlSelf(w, 0, pet)
	s := w.PetControlSnapshot()
	if !s.Granted || s.GUID != pet || s.Kind != "pet" || s.Generation != 0 {
		t.Fatalf("ordinary pet not restored: %+v", s)
	}
	controlSelf(w, 0, 0)
	w.teleportedTo(movementInfo{flags: moveFlagOnTransport, transGUID: other})
	w.PutObjectForTest(&WorldObject{GUID: other, VehicleID: 12})
	if s = w.PetControlSnapshot(); s.GUID != 0 {
		t.Fatal("a passenger transport became a controlled pet", s)
	}
}

func TestPossessedPetPartialRelationAndMalformedGrant(t *testing.T) {
	w, _ := moveTestClient()
	const npc uint64 = 0xF1300041A3000008
	controlSelf(w, npc, 0)
	w.handlePacket(SmsgClientControlUpdate, controlPacket(npc, 1))
	before := w.PetControlSnapshot()
	for i := 0; i < len(controlPacket(npc, 1)); i++ {
		w.handlePacket(SmsgClientControlUpdate, controlPacket(npc, 1)[:i])
		if s := w.PetControlSnapshot(); s != before {
			t.Fatalf("truncated grant changed authority at byte %d: %+v", i, s)
		}
	}
	w.handlePacket(SmsgClientControlUpdate, controlPacket(npc, 2))
	if w.PetControlSnapshot() != before {
		t.Fatal("invalid allow flag changed authority")
	}
	self := w.GetObject(w.CharGUID())
	delete(self.Values, UnitFieldCharm+1)
	w.PutObjectForTest(self)
	if s := w.PetControlSnapshot(); s.Granted || s.GUID != 0 || s.Kind != "possessed" {
		t.Fatalf("partial GUID was authorized: %+v", s)
	}
	controlSelf(w, 0, 0)
	self = w.GetObject(w.CharGUID())
	self.Values[UnitFieldSummon] = 42
	delete(self.Values, UnitFieldSummon+1)
	w.PutObjectForTest(self)
	if s := w.PetControlSnapshot(); s.GUID != 42 || !s.Granted {
		t.Fatalf("legacy omitted zero summon word changed: %+v", s)
	}
}

func TestCountedPetCastPacketPreservesCasterTargetsAndCount(t *testing.T) {
	w, sent := moveTestClient()
	const npc, boss uint64 = 0xF1300041A3000008, 0xF130003E2D000001
	w.CastPetSpellCount(npc, 61696, boss, 23)
	if len(*sent) != 1 || (*sent)[0].op != CmsgPetCastSpell {
		t.Fatal("wrong opcode", *sent)
	}
	r := bytes.NewReader((*sent)[0].data)
	var guid uint64
	binary.Read(r, binary.LittleEndian, &guid)
	count, _ := r.ReadByte()
	var spell uint32
	binary.Read(r, binary.LittleEndian, &spell)
	flags, _ := r.ReadByte()
	var targetMask uint32
	binary.Read(r, binary.LittleEndian, &targetMask)
	target, err := readPackedGUID(r)
	if guid != npc || count != 23 || spell != 61696 || flags != 0 || targetMask != 2 || target != boss || err != nil || r.Len() != 0 {
		t.Fatalf("packet mismatch: guid=%x count=%d spell=%d flags=%d mask=%x target=%x %v", guid, count, spell, flags, targetMask, target, err)
	}
	w.CastPetSpellAtCount(npc, 33395, 1, 2, 3, 24)
	r = bytes.NewReader((*sent)[1].data)
	r.Seek(8, 0)
	c, _ := r.ReadByte()
	r.Seek(5, 1)
	binary.Read(r, binary.LittleEndian, &targetMask)
	transport, err := readPackedGUID(r)
	var xyz [3]float32
	binary.Read(r, binary.LittleEndian, &xyz)
	if c != 24 || targetMask != 0x40 || transport != 0 || err != nil || xyz != ([3]float32{1, 2, 3}) || r.Len() != 0 {
		t.Fatalf("ground packet mismatch: %d %#x %d %v %v", c, targetMask, transport, xyz, err)
	}
	before := len(*sent)
	for _, args := range []struct {
		g uint64
		s uint32
		c uint8
	}{{0, 1, 1}, {npc, 0, 1}, {npc, 1, 0}} {
		if err := w.CastPetSpellCount(args.g, args.s, 0, args.c); err == nil {
			t.Fatal("invalid controlled packet accepted")
		}
	}
	if err := w.CastPetSpellAtCount(npc, 33395, float32(math.NaN()), 2, 3, 25); err == nil {
		t.Fatal("nonfinite ground target accepted")
	}
	if len(*sent) != before {
		t.Fatal("invalid cast dispatched a packet")
	}
}

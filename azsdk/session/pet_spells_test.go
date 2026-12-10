package session

import (
	"bytes"
	"encoding/binary"
	"testing"
)

// Player::PetSpellInitialize omits the separate spell list for temporary pets,
// while CharmInfo::BuildActionBar still sends their abilities and autocast state.
func petSpellsPacket(guid uint64, bar [10]uint32, spells ...uint32) []byte {
	buf := new(bytes.Buffer)
	for _, field := range []any{guid, uint16(0), uint32(45000), uint8(1), uint8(1), uint16(0), bar, uint8(len(spells))} {
		binary.Write(buf, binary.LittleEndian, field)
	}
	for _, spell := range spells {
		binary.Write(buf, binary.LittleEndian, spell)
	}
	buf.WriteByte(0) // no cooldowns
	return buf.Bytes()
}

func TestTemporaryPetBarSpells(t *testing.T) {
	const waterbolt, freeze uint32 = 31707, 33395
	bar := [10]uint32{
		uint32(actCommand)<<24 | 2, uint32(actCommand)<<24 | 1, uint32(actCommand) << 24,
		uint32(actEnabled)<<24 | waterbolt, uint32(actPassive)<<24 | freeze,
		uint32(actPassive) << 24, uint32(actDisabled) << 24,
		uint32(actReaction)<<24 | 2, uint32(actReaction)<<24 | 1, uint32(actReaction) << 24,
	}
	p := &petBar{}
	p.read(petSpellsPacket(0xF140000001000001, bar))
	if p.guid != 0xF140000001000001 || p.react != 1 || p.command != 1 {
		t.Fatalf("pet header lost: %+v", p)
	}
	for id, state := range map[uint32]uint8{waterbolt: actEnabled, freeze: actPassive} {
		if spell, known := p.spell(id); !known || spell.state != state {
			t.Errorf("temporary pet ability %d: known=%v state=%#x, want %#x", id, known, spell.state, state)
		}
	}
	if len(p.spells) != 2 {
		t.Fatalf("temporary pet spells=%+v, want only Waterbolt and Freeze", p.spells)
	}
}

func TestPetBarSpellStatesAndReplacement(t *testing.T) {
	const bite, growl, passiveSpell, extra uint32 = 17253, 2649, 8875, 1742
	bar := [10]uint32{
		uint32(actEnabled)<<24 | bite,
		uint32(actDisabled)<<24 | growl,
		uint32(actPassive)<<24 | extra,
		uint32(actPassive)<<24 | extra, // the same ability must appear only once
	}
	p := &petBar{}
	p.read(petSpellsPacket(99, bar, uint32(actDisabled)<<24|bite, uint32(actEnabled)<<24|growl, uint32(actPassive)<<24|passiveSpell))
	for id, state := range map[uint32]uint8{bite: actEnabled, growl: actDisabled, passiveSpell: actPassive, extra: actPassive} {
		if spell, known := p.spell(id); !known || spell.state != state {
			t.Errorf("pet ability %d: known=%v state=%#x, want %#x", id, known, spell.state, state)
		}
	}
	if len(p.spells) != 4 {
		t.Fatalf("bar/list merge lost or duplicated abilities: %+v", p.spells)
	}
	// A fresh summon replaces the previous spell set, including bar-only entries.
	p.read(petSpellsPacket(100, [10]uint32{uint32(actDisabled)<<24 | growl}))
	if len(p.spells) != 1 || p.spells[0] != (petSpell{growl, actDisabled}) || p.guid != 100 {
		t.Fatalf("replacement kept previous pet abilities: %+v", p)
	}
	p.read(binary.LittleEndian.AppendUint64(nil, 0)) // zero-GUID removal form
	if p.guid != 0 || len(p.spells) != 0 {
		t.Fatalf("removed pet retained its bar: %+v", p)
	}
}

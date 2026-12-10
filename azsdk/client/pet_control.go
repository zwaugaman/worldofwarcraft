package client

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"math"
)

// PetControl identifies a summoned pet or explicitly granted possessed unit.
// A pending/stale CHARM relation takes precedence over SUMMON but is not a grant.
// Ordinary AI-only charms without a client-control grant are not authorized here.
type PetControl struct {
	GUID       uint64
	Kind       string // pet, possessed, or empty
	Generation uint64
	Granted    bool
}

func ParseClientControlUpdate(data []byte) (uint64, bool, error) {
	r := bytes.NewReader(data)
	g, err := readPackedGUID(r)
	if err != nil {
		return 0, false, err
	}
	a, err := r.ReadByte()
	if err != nil {
		return 0, false, err
	}
	if a > 1 {
		return 0, false, fmt.Errorf("invalid client-control flag %d", a)
	}
	return g, a == 1, nil
}

func (w *WorldClient) ClientControlSnapshot() (uint64, uint64) {
	w.vehicleMu.RLock()
	defer w.vehicleMu.RUnlock()
	return w.controlGUID, w.controlGeneration
}

func (w *WorldClient) PetControlSnapshot() PetControl {
	if w == nil {
		return PetControl{}
	}
	me := w.GetObject(w.CharGUID())
	if me == nil {
		return PetControl{}
	}
	lo, lowKnown := me.Values[UnitFieldCharm]
	hi, highKnown := me.Values[UnitFieldCharm+1]
	if lo != 0 || hi != 0 {
		control, generation := w.ClientControlSnapshot()
		g := uint64(lo) | uint64(hi)<<32
		if !lowKnown || !highKnown {
			return PetControl{Kind: "possessed", Generation: generation}
		}
		return PetControl{GUID: g, Kind: "possessed", Generation: generation, Granted: g != w.CharGUID() && control == g && generation != 0}
	}
	// Preserve the ordinary summon contract, including omitted zero words.
	g := me.GUIDField(UnitFieldSummon)
	if g == 0 {
		return PetControl{}
	}
	return PetControl{GUID: g, Kind: "pet", Granted: true}
}

const CmsgPetCastSpell uint16 = 0x1F0

// CastPetSpellCount uses the native counted opcode for pets and possessed units
// (WorldSession::HandlePetCastSpellOpcode), not an uncounted action-bar command.
func (w *WorldClient) CastPetSpellCount(guid uint64, spell uint32, target uint64, count uint8) error {
	if guid == 0 || spell == 0 || count == 0 {
		return fmt.Errorf("pet cast requires unit, spell and nonzero count")
	}
	b := bytes.NewBuffer(binary.LittleEndian.AppendUint64(nil, guid))
	b.WriteByte(count)
	binary.Write(b, binary.LittleEndian, spell)
	b.WriteByte(0)
	if target != 0 {
		binary.Write(b, binary.LittleEndian, uint32(2))
		writePackedGUID(b, target)
	} else {
		binary.Write(b, binary.LittleEndian, uint32(0))
	}
	return w.sendPacket(CmsgPetCastSpell, b.Bytes())
}

func (w *WorldClient) CastPetSpellAtCount(guid uint64, spell uint32, x, y, z float32, count uint8) error {
	if guid == 0 || spell == 0 || count == 0 {
		return fmt.Errorf("pet cast requires unit, spell and nonzero count")
	}
	for _, v := range []float32{x, y, z} {
		if math.IsNaN(float64(v)) || math.IsInf(float64(v), 0) {
			return fmt.Errorf("pet cast location must be finite")
		}
	}
	b := bytes.NewBuffer(binary.LittleEndian.AppendUint64(nil, guid))
	b.WriteByte(count)
	binary.Write(b, binary.LittleEndian, spell)
	b.WriteByte(0)
	binary.Write(b, binary.LittleEndian, uint32(0x40))
	b.WriteByte(0)
	for _, v := range []float32{x, y, z} {
		binary.Write(b, binary.LittleEndian, v)
	}
	return w.sendPacket(CmsgPetCastSpell, b.Bytes())
}

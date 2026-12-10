package client

import (
	"encoding/binary"
	"testing"
)

func playerTalentsPacket(active byte, specs ...[][2]uint32) []byte {
	p := binary.LittleEndian.AppendUint32([]byte{0}, 0)
	p = append(p, byte(len(specs)), active)
	for _, spec := range specs {
		p = append(p, byte(len(spec)))
		for _, entry := range spec {
			p = binary.LittleEndian.AppendUint32(p, entry[0])
			p = append(p, byte(entry[1]-1))
		}
		p = append(p, 6)
		for range 6 {
			p = binary.LittleEndian.AppendUint16(p, 0)
		}
	}
	return p
}

func TestPlayerTalentAllocationsSurviveSpellUpgrade(t *testing.T) {
	w := NewWorldClient("t", nil, func(string, ...any) {})
	w.knownSpells[47498] = &KnownSpell{SpellID: 47498, Active: true} // trained Devastate 5; talent's 20243 is absent
	if _, known := w.PlayerTalentRank(1666); known {
		t.Fatal("allocation certified before native packet")
	}
	w.handlePacket(0x4C0, playerTalentsPacket(0, [][2]uint32{{1666, 1}, {1, 5}}))
	if rank, known := w.PlayerTalentRank(1666); !known || rank != 1 {
		t.Fatalf("Devastate allocation=%d known=%v", rank, known)
	}
	if w.KnowsSpell(20243) || !w.KnowsSpell(47498) {
		t.Fatal("observation changed spellbook")
	}
	ranks, _ := w.PlayerTalentRanks()
	ranks[1666] = 0
	if rank, _ := w.PlayerTalentRank(1666); rank != 1 {
		t.Fatal("snapshot mutation changed cache")
	}
	w.handlePacket(SmsgTalentsInfo, playerTalentsPacket(1, [][2]uint32{{1666, 1}}, [][2]uint32{{2, 3}}))
	if rank, known := w.PlayerTalentRank(1666); !known || rank != 0 {
		t.Fatal("inactive spec leaked", rank, known)
	}
	if rank, _ := w.PlayerTalentRank(2); rank != 3 {
		t.Fatal("wrong active allocation", rank)
	}
	w.handlePacket(SmsgTalentsInfo, playerTalentsPacket(0, [][2]uint32{}))
	if rank, known := w.PlayerTalentRank(2); !known || rank != 0 {
		t.Fatal("respec retained old allocations", rank, known)
	}
	_ = w.LoginCharacter(7) // no network connection; still resets observations for the next login
	if _, known := w.PlayerTalentRank(2); known {
		t.Fatal("new login retained previous allocations")
	}
}

func TestMalformedOrPetTalentInfoPreservesAllocation(t *testing.T) {
	w := NewWorldClient("t", nil, func(string, ...any) {})
	p := playerTalentsPacket(0, [][2]uint32{{1666, 1}})
	w.handleTalentsInfo(p)
	for n := 0; n < len(p); n++ {
		w.handleTalentsInfo(p[:n])
		if rank, known := w.PlayerTalentRank(1666); !known || rank != 1 {
			t.Fatalf("truncated packet %d replaced snapshot", n)
		}
	}
	pet := append([]byte(nil), p...)
	pet[0] = 1
	invalid := append([]byte(nil), p...)
	invalid[6] = 2
	badRank := append([]byte(nil), p...)
	badRank[12] = 5
	for _, data := range [][]byte{pet, invalid, badRank, append(p, 1)} {
		w.handleTalentsInfo(data)
		if rank, known := w.PlayerTalentRank(1666); !known || rank != 1 {
			t.Fatal("invalid/pet packet changed player allocation")
		}
	}
}

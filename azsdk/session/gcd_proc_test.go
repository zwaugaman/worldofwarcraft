package session

import (
	"encoding/binary"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/simtime"
)

const gcdProcMe, gcdProcHeal, gcdProcRevitalize, gcdProcInstant = uint64(8), uint32(50464), uint32(48542), uint32(1243)

func gcdProcState() *agentState {
	return &agentState{cd: map[uint32]time.Time{}, catCD: map[uint32]time.Time{}, onEvent: map[uint32]cdRule{}, pushed: map[uint32]time.Time{}}
}
func gcdProcPacket(s *agentState, op uint16, caster uint64, id uint32, count byte) {
	p := append(append(packGUID(caster), packGUID(caster)...), count)
	le := binary.LittleEndian
	p = le.AppendUint32(le.AppendUint32(le.AppendUint32(p, id), 0), 1348)
	if op == smsgSpellGo {
		p = append(p, 1)
		p = le.AppendUint64(p, gcdProcMe)
		p = append(p, 0)
	}
	s.onPacket(gcdProcMe, op, p)
}
func gcdProcFixture(t *testing.T) {
	t.Helper()
	previousDir := spellsDir
	spellsDir = ""
	spellsOnce = sync.Once{}
	spellsOnce.Do(func() {})
	spells = map[uint32]*spellRec{
		gcdProcHeal:       {Name: "Nourish", GCD: 1500, GCDCategory: 133},
		gcdProcRevitalize: {Name: "Revitalize"},
		gcdProcInstant:    {Name: "Fortitude", GCD: 1500, GCDCategory: 133},
	}
	t.Cleanup(func() { spellsDir = previousDir; spellsOnce = sync.Once{}; spells, openLock = nil, nil })
}
func gcdProcInterleave(t *testing.T, expired bool) {
	t.Helper()
	s := gcdProcState()
	gcdProcPacket(s, smsgSpellStart, gcdProcMe, gcdProcHeal, 39)
	if expired {
		s.gcdUntil = simtime.Now().Add(-time.Second)
	}
	until := s.gcdUntil
	for i := 0; i < 3; i++ {
		gcdProcPacket(s, smsgSpellGo, gcdProcMe, gcdProcRevitalize, 0)
		if s.gcdSpell != gcdProcHeal || s.castSpell != gcdProcHeal || !s.gcdUntil.Equal(until) {
			t.Fatalf("proc consumed START or changed GCD: marker=%d cast=%d until=%v want=%v", s.gcdSpell, s.castSpell, s.gcdUntil, until)
		}
	}
	gcdProcPacket(s, smsgSpellGo, gcdProcMe, gcdProcHeal, 39)
	if s.gcdSpell != 0 || s.castSpell != 0 || !s.gcdUntil.Equal(until) {
		t.Fatalf("matching completion restarted GCD: marker=%d left=%v", s.gcdSpell, s.cooldownLeft(gcdProcHeal))
	}
	if expired && s.cooldownLeft(gcdProcHeal) != 0 {
		t.Fatal("elapsed GCD became active after completion")
	}
}
func TestGCDProcInterleaving(t *testing.T) {
	gcdProcFixture(t)
	t.Run("elapsed", func(t *testing.T) { gcdProcInterleave(t, true) })
	t.Run("active", func(t *testing.T) { gcdProcInterleave(t, false) })
	t.Run("unknown_own_GO", func(t *testing.T) {
		s := gcdProcState()
		gcdProcPacket(s, smsgSpellStart, gcdProcMe, gcdProcHeal, 39)
		gcdProcPacket(s, smsgSpellGo, gcdProcMe, 999999, 0)
		if s.gcdSpell != gcdProcHeal {
			t.Fatal("unknown own GO consumed START")
		}
	})
	t.Run("foreign_GO", func(t *testing.T) {
		s := gcdProcState()
		gcdProcPacket(s, smsgSpellStart, gcdProcMe, gcdProcHeal, 39)
		until := s.gcdUntil
		gcdProcPacket(s, smsgSpellGo, 42, gcdProcHeal, 39)
		if s.gcdSpell != gcdProcHeal || !s.gcdUntil.Equal(until) {
			t.Fatal("foreign completion changed GCD")
		}
	})
	t.Run("other_direct_GCD", func(t *testing.T) {
		s := gcdProcState()
		gcdProcPacket(s, smsgSpellStart, gcdProcMe, gcdProcHeal, 39)
		s.gcdUntil = simtime.Now().Add(-time.Second)
		gcdProcPacket(s, smsgSpellGo, gcdProcMe, gcdProcInstant, 0)
		until := s.gcdUntil
		if s.gcdSpell != gcdProcHeal {
			t.Fatal("another direct GO consumed the original START")
		}
		if s.cooldownLeft(gcdProcInstant) == 0 {
			t.Fatal("direct GCD was lost")
		}
		gcdProcPacket(s, smsgSpellGo, gcdProcMe, gcdProcHeal, 39)
		if !s.gcdUntil.Equal(until) {
			t.Fatal("original completion replaced the direct cast's GCD")
		}
	})
	t.Run("interruption_after_proc", func(t *testing.T) {
		s := gcdProcState()
		gcdProcPacket(s, smsgSpellStart, gcdProcMe, gcdProcHeal, 39)
		gcdProcPacket(s, smsgSpellGo, gcdProcMe, gcdProcRevitalize, 0)
		p := binary.LittleEndian.AppendUint32(append(packGUID(gcdProcMe), 39), gcdProcHeal)
		s.onPacket(gcdProcMe, smsgSpellFailure, append(p, 0x28))
		if s.gcdSpell != 0 || !s.gcdUntil.IsZero() {
			t.Fatal("matching interruption did not cancel GCD")
		}
	})
	t.Run("direct_and_paired_controls", func(t *testing.T) {
		s := gcdProcState()
		gcdProcPacket(s, smsgSpellGo, gcdProcMe, gcdProcInstant, 1)
		if s.cooldownLeft(gcdProcInstant) == 0 {
			t.Fatal("direct instant has no GCD")
		}
		gcdProcPacket(s, smsgSpellStart, gcdProcMe, gcdProcHeal, 39)
		until := s.gcdUntil
		gcdProcPacket(s, smsgSpellGo, gcdProcMe, gcdProcHeal, 39)
		if !s.gcdUntil.Equal(until) || s.gcdSpell != 0 {
			t.Fatal("uninterrupted pair restarted GCD")
		}
	})
}
func TestGCDProcKeepsNativeSpellAndCategoryCooldowns(t *testing.T) {
	gcdProcFixture(t)
	spells[gcdProcRevitalize].Cooldown = 10000
	spells[gcdProcRevitalize].Category = 11
	spells[gcdProcRevitalize].CategoryCooldown = 3000
	s := gcdProcState()
	gcdProcPacket(s, smsgSpellStart, gcdProcMe, gcdProcHeal, 39)
	s.gcdUntil = simtime.Now().Add(-time.Second)
	until := s.gcdUntil
	gcdProcPacket(s, smsgSpellGo, gcdProcMe, gcdProcRevitalize, 0)
	procCD, catCD := s.cd[gcdProcRevitalize], s.catCD[11]
	p := binary.LittleEndian.AppendUint32(binary.LittleEndian.AppendUint32(binary.LittleEndian.AppendUint64(nil, gcdProcMe), uint32(gcdProcHeal)), 8000)
	// SMSG_SPELL_COOLDOWN includes one flags byte after the caster.
	p = append(append(append([]byte{}, p[:8]...), 0), p[8:]...)
	s.onPacket(gcdProcMe, smsgSpellCooldown, p)
	nativeCD := s.cd[gcdProcHeal]
	gcdProcPacket(s, smsgSpellGo, gcdProcMe, gcdProcHeal, 39)
	if !s.gcdUntil.Equal(until) || !s.cd[gcdProcHeal].Equal(nativeCD) || !s.cd[gcdProcRevitalize].Equal(procCD) || !s.catCD[11].Equal(catCD) {
		t.Fatal("GCD fix disturbed native spell/category cooldowns")
	}
	if s.cooldownLeft(gcdProcHeal) <= 0 || s.cooldownLeft(gcdProcRevitalize) <= 0 {
		t.Fatal("native cooldown was hidden by the GCD correction")
	}
}

// The native metadata case lives in its own process: it cannot replace the
// synthetic spell cache used by other package tests or start a realm/client.
func TestGCDProcInstalledMetadata(t *testing.T) {
	data := os.Getenv("LEEROY_GCD_METADATA_DATA")
	if os.Getenv("LEEROY_GCD_METADATA_CHILD") == "" {
		if data == "" {
			t.Skip("set LEEROY_GCD_METADATA_DATA for the isolated installed DBC check")
		}
		cmd := exec.Command(os.Args[0], "-test.run=^TestGCDProcInstalledMetadata$", "-test.timeout=60s")
		cmd.Env = append(os.Environ(), "LEEROY_GCD_METADATA_CHILD=1")
		if out, e := cmd.CombinedOutput(); e != nil {
			t.Fatalf("isolated metadata test: %v\n%s", e, out)
		}
		return
	}
	if data == "" {
		t.Fatal("explicit installed metadata required")
	}
	if _, e := os.Stat(filepath.Join(data, "dbc", "Spell.dbc")); e != nil {
		t.Fatal(e)
	}
	spellsDir = data
	spellsOnce = sync.Once{}
	loadSpells()
	if sp := spellInfo(gcdProcHeal); sp == nil || sp.GCD != 1500 || sp.GCDCategory == 0 {
		t.Fatalf("unexpected Nourish metadata: %+v", sp)
	}
	if sp := spellInfo(gcdProcRevitalize); sp == nil || sp.GCD != 0 {
		t.Fatalf("unexpected Revitalize metadata: %+v", sp)
	}
	gcdProcInterleave(t, true)
	gcdProcInterleave(t, false)
}

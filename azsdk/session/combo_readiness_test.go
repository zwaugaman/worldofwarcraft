package session

import (
	"os"
	"path/filepath"
	"sync"
	"testing"
)

func TestComboReadinessUsesObservedPacketAndTarget(t *testing.T) {
	ci := &combatInfo{}
	finisher := &spellRec{attrsEx: 0x100000, comboTarget: true, comboTargetKnown: true}
	if usable, known := ci.comboReadiness(finisher, 42); usable || !known {
		t.Fatal("a finisher was ready without observed combo points")
	}
	// SMSG_UPDATE_COMBO_POINTS: packed GUID 42, then the point count.
	ci.onPacket(smsgUpdateComboPoints, []byte{1, 42, 3})
	if usable, known := ci.comboReadiness(finisher, 42); !usable || !known {
		t.Fatal("three observed points did not enable the matching target")
	}
	if usable, _ := ci.comboReadiness(finisher, 43); usable {
		t.Fatal("points on a different target enabled the finisher")
	}
	selfBuff := &spellRec{attrsEx: 0x400000, comboTargetKnown: true}
	if usable, known := ci.comboReadiness(selfBuff, 7); !usable || !known {
		t.Fatal("a self buff incorrectly required points on the caster")
	}
	ci.onPacket(smsgUpdateComboPoints, []byte{1, 42, 0})
	if usable, _ := ci.comboReadiness(selfBuff, 7); usable {
		t.Fatal("a self buff was ready after the points were consumed")
	}
	if usable, known := (*combatInfo)(nil).comboReadiness(finisher, 42); !usable || known {
		t.Fatal("missing combo observation was certified or treated as zero")
	}
	if usable, known := ci.comboReadiness(&spellRec{}, 42); !usable || !known {
		t.Fatal("ordinary spells must not require combo points")
	}
}

func TestComboRequirementsFromActualSpellDBC(t *testing.T) {
	previousDir := spellsDir
	t.Cleanup(func() {
		spellsDir, spellsOnce = previousDir, sync.Once{}
		spells, openLock = nil, nil
	})
	dir, _ := filepath.Abs("../../data")
	if _, err := os.Stat(filepath.Join(dir, "dbc", "Spell.dbc")); err != nil {
		t.Skip("no game data in ../../data")
	}
	spellsDir, spellsOnce = dir, sync.Once{}
	for _, tc := range []struct {
		id     uint32
		combo  bool
		target bool
	}{
		{6761, true, true},   // Eviscerate rank 3, observed in Deadmines
		{8643, true, true},   // Kidney Shot
		{5171, true, true},   // Slice and Dice: its dummy effect still selects an enemy
		{52610, true, true},  // Savage Roar also has an explicit enemy dummy effect
		{14179, true, false}, // Relentless Strikes: caster-only effects
		{1752, false, true},  // Sinister Strike builds points
	} {
		sp := spellInfo(tc.id)
		if sp == nil || (sp.attrsEx&0x500000 != 0) != tc.combo || sp.comboTarget != tc.target || !sp.comboTargetKnown {
			t.Errorf("spell %d has incorrect combo metadata: %+v", tc.id, sp)
		}
	}
}

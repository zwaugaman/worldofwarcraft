package loadout

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/pthm/leeroy/world"
)

func fixedBonusRow(aura, misc uint32, amount int32) []uint32 {
	r := make([]uint32, 234)
	r[68] = ^uint32(0)
	r[71], r[74], r[80], r[86], r[95], r[110] = 6, 1, uint32(amount-1), 1, aura, misc
	return r
}

func TestFixedEquipSpellSeparatesHealingAndDamage(t *testing.T) {
	r := fixedBonusRow(13, 126, 355)
	r[72], r[75], r[81], r[87], r[96], r[111] = 6, 1, 354, 1, 135, 126
	b := fixedEquipSpell(r, nil)
	if b != (equipBonuses{damage: 355, healing: 355}) {
		t.Fatalf("paired spell power: %+v", b)
	}
	_, _, caster := gearPlan(8, "frost", 80)
	_, _, healer := gearPlan(11, "restodruid", 80)
	if b.score("frost", caster) != 710 || b.score("restodruid", healer) != 532.5 {
		t.Fatal("paired damage/healing was counted twice")
	}
	healing := fixedEquipSpell(fixedBonusRow(135, 126, 275), nil)
	if healing.score("frost", caster) != 0 || healing.score("restodruid", healer) != 412.5 {
		t.Fatal("healing-only bonus leaked into caster damage")
	}
	if gearSpec(5, "") != "holy" || !healingKit(gearSpec(5, "")) {
		t.Fatal("default priest kit lost healing classification")
	}
}

func TestFixedEquipSpellRejectsConditionalAndVariableBonuses(t *testing.T) {
	for name, change := range map[string]func([]uint32){
		"weapon restriction": func(r []uint32) { r[68] = 2 },
		"aura prerequisite":  func(r []uint32) { r[20] = 1 },
		"required spell":     func(r []uint32) { r[24] = 123 },
		"proc flags":         func(r []uint32) { r[34] = 1 },
		"interruptible":      func(r []uint32) { r[32] = 1 },
		"finite duration":    func(r []uint32) { r[40] = 1 },
		"unknown duration":   func(r []uint32) { r[40] = 99 },
		"enemy target":       func(r []uint32) { r[86] = 6 },
		"area target":        func(r []uint32) { r[89] = 30 },
		"random dice":        func(r []uint32) { r[74] = 20 },
		"level scaling":      func(r []uint32) { r[77] = 1 },
		"combo scaling":      func(r []uint32) { r[119] = 1 },
		"triggered":          func(r []uint32) { r[116] = 123 },
		"proc aura":          func(r []uint32) { r[95] = 42 },
		"school specific":    func(r []uint32) { r[110] = 16 },
	} {
		t.Run(name, func(t *testing.T) {
			r := fixedBonusRow(13, 126, 50)
			change(r)
			if b := fixedEquipSpell(r, map[uint32]int32{1: 15000}); b != (equipBonuses{}) {
				t.Fatalf("conditional bonus scored as fixed: %+v", b)
			}
		})
	}
	if b := fixedEquipSpell(nil, nil); b != (equipBonuses{}) {
		t.Fatal("malformed spell row accepted")
	}
}

func TestFixedEquipSpellPermanentRegenAndSignedPoints(t *testing.T) {
	r := fixedBonusRow(85, 0, 24)
	r[40] = 21
	if b := fixedEquipSpell(r, map[uint32]int32{21: -1}); b != (equipBonuses{mp5: 24}) {
		t.Fatalf("permanent native mana/5s: %+v", b)
	}
	if b := fixedEquipSpell(fixedBonusRow(13, 126, -20), nil); b.damage != -20 {
		t.Fatalf("negative amount lost signedness: %+v", b)
	}
	if b := fixedEquipSpell(fixedBonusRow(85, 1, 24), nil); b != (equipBonuses{}) {
		t.Fatal("non-mana regen counted as mana")
	}
}

func TestItemEquipBonusesIgnoresUseProcAndDuplicateSlots(t *testing.T) {
	b := itemEquipBonuses("1 1 2 0 3 2 1 1 -1 1", map[int]equipBonuses{
		1: {damage: 51, healing: 51}, 2: {damage: 999}, 3: {mp5: 999},
	})
	if b != (equipBonuses{damage: 51, healing: 51}) {
		t.Fatalf("non-equip or duplicate contribution: %+v", b)
	}
}

func TestInstalledFixedEquipSpellBonuses(t *testing.T) {
	if _, err := os.Stat(filepath.Join(world.DataDir(), "dbc", "Spell.dbc")); err != nil {
		t.Skipf("installed DBC unavailable: %v", err)
	}
	spells, err := fixedEquipSpells()
	if err != nil {
		t.Fatal(err)
	}
	for id, expected := range map[int]equipBonuses{
		39903: {damage: 51, healing: 51},   // Handler's Arm Strap
		26690: {damage: 59, healing: 59},   // Grotto Mist Gloves
		33136: {damage: 50, healing: 50},   // Telestra's Journal
		48644: {damage: 355, healing: 355}, // Staff of Sinister Claws
		48251: {damage: 408, healing: 408}, // War Mace (epic eligibility remains separate)
		42115: {mp5: 24},
		60510: {}, // Soul Preserver proc: no fixed-uptime claim
	} {
		if got := spells[id]; got != expected {
			t.Errorf("installed spell %d: got %+v, want %+v", id, got, expected)
		}
	}
}

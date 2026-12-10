package loadout

import (
	"fmt"
	"strings"
	"sync"
)

// These are fixed, unconditional character bonuses, not estimates of proc/use
// uptime. Spell damage and healing are distinct: an old healing-only item must
// not be scored as caster damage, and paired spell-power auras count once.
type equipBonuses struct{ damage, healing, mp5 float64 }

func (b *equipBonuses) add(a equipBonuses) {
	b.damage += a.damage
	b.healing += a.healing
	b.mp5 += a.mp5
}

func fixedEquipSpell(r []uint32, durations map[uint32]int32) equipBonuses {
	var b equipBonuses
	// Item/weapon restrictions, required aura states/spells and finite durations
	// make a bonus conditional. Keep these out of this deliberately small model.
	if len(r) != 234 || int32(r[68]) != -1 || r[69] != 0 || r[70] != 0 || r[32] != 0 || r[34] != 0 {
		return b
	}
	for _, v := range r[20:28] {
		if v != 0 {
			return b
		}
	}
	if r[40] != 0 {
		if duration, ok := durations[r[40]]; !ok || duration != -1 {
			return b
		}
	}
	for i := 0; i < 3; i++ {
		// APPLY_AURA to self, with deterministic non-scaling points. Never follow
		// trigger spells, school-specific damage, periodic or percentage effects.
		if r[71+i] != 6 || r[86+i] != 1 || r[89+i] != 0 || r[92+i] != 0 ||
			r[77+i] != 0 || r[119+i] != 0 || r[116+i] != 0 {
			continue
		}
		die := int32(r[74+i])
		if die != 0 && die != 1 {
			continue
		}
		amount := float64(int64(int32(r[80+i])) + int64(die))
		switch r[95+i] {
		case 13: // MOD_DAMAGE_DONE, all six magic schools
			if r[110+i] == 126 {
				b.damage += amount
			}
		case 135: // MOD_HEALING_DONE, all magic schools
			if r[110+i] == 126 {
				b.healing += amount
			}
		case 85: // MOD_POWER_REGEN, POWER_MANA; native amount is mana/5 seconds
			if r[110+i] == 0 {
				b.mp5 += amount
			}
		}
	}
	return b
}

var fixedEquipSpells = sync.OnceValues(func() (map[int]equipBonuses, error) {
	durations := map[uint32]int32{}
	if err := visitDBC("SpellDuration", 4, func(r []uint32) { durations[r[0]] = int32(r[1]) }); err != nil {
		return nil, fmt.Errorf("kit fixed equipped effects: %w", err)
	}
	spells := map[int]equipBonuses{}
	if err := visitDBC("Spell", 234, func(r []uint32) {
		if b := fixedEquipSpell(r, durations); b != (equipBonuses{}) {
			spells[int(r[0])] = b
		}
	}); err != nil {
		return nil, fmt.Errorf("kit fixed equipped effects: %w", err)
	}
	return spells, nil
})

func itemEquipBonuses(fields string, spells map[int]equipBonuses) equipBonuses {
	var result equipBonuses
	seen := map[int]bool{}
	words := strings.Fields(fields)
	for i := 0; i+1 < len(words); i += 2 {
		id, trigger := atoi(words[i]), atoi(words[i+1])
		if id > 0 && trigger == 1 && !seen[id] { // ITEM_SPELLTRIGGER_ON_EQUIP only
			seen[id] = true
			result.add(spells[id])
		}
	}
	return result
}

func healingKit(spec string) bool {
	switch spec {
	case "holy", "discipline", "holypaladin", "restoshaman", "restodruid":
		return true
	}
	return false
}

func (b equipBonuses) score(spec string, weights map[int]float64) float64 {
	power := b.damage
	if healingKit(spec) {
		power = b.healing
	}
	return weights[45]*power + weights[43]*b.mp5
}

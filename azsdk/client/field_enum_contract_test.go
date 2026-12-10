package client

import (
	"regexp"
	"strings"
	"testing"
)

func TestAzerothCoreUpdateFieldValues(t *testing.T) {
	fields := azerothCoreConstants(t, azerothCoreFile(t, "src/server/game/Entities/Object/Updates/UpdateFields.h"))
	upstream := map[string]uint64{}
	for name, value := range fields {
		upstream[strings.ReplaceAll(name, "_", "")] = value
	}
	aliases := map[string]string{
		"UnitFieldEntry":            "OBJECT_FIELD_ENTRY",
		"UnitFieldFaction":          "UNIT_FIELD_FACTIONTEMPLATE",
		"fieldUnitFaction":          "UNIT_FIELD_FACTIONTEMPLATE",
		"unitFieldPowerCostMod":     "UNIT_FIELD_POWER_COST_MODIFIER",
		"unitFieldPowerCostMult":    "UNIT_FIELD_POWER_COST_MULTIPLIER",
		"fieldPlayerFlags":          "PLAYER_FLAGS",
		"fieldQuestLog":             "PLAYER_QUEST_LOG_1_1",
		"fieldInvSlots":             "PLAYER_FIELD_INV_SLOT_HEAD",
		"fieldItemStack":            "ITEM_FIELD_STACK_COUNT",
		"fieldItemCharges":          "ITEM_FIELD_SPELL_CHARGES",
		"fieldItemFlags":            "ITEM_FIELD_FLAGS",
		"fieldItemDur":              "ITEM_FIELD_DURABILITY",
		"fieldItemMaxDur":           "ITEM_FIELD_MAXDURABILITY",
		"fieldContainerSize":        "CONTAINER_FIELD_NUM_SLOTS",
		"fieldContainerSlot":        "CONTAINER_FIELD_SLOT_1",
		"fieldUnitBytes0":           "UNIT_FIELD_BYTES_0",
		"fieldVisibleItem1":         "PLAYER_VISIBLE_ITEM_1_ENTRYID",
		"fieldAuraState":            "UNIT_FIELD_AURASTATE",
		"fieldRangedAttack":         "UNIT_FIELD_RANGEDATTACKTIME",
		"fieldGOBytes1":             "GAMEOBJECT_BYTES_1",
		"fieldSkillInfo":            "PLAYER_SKILL_INFO_1_1",
		"fieldGODynamic":            "GAMEOBJECT_DYNAMIC",
		"fieldCharacterPoints":      "PLAYER_CHARACTER_POINTS1",
		"fieldBlockPercentage":      "PLAYER_BLOCK_PERCENTAGE",
		"fieldShieldBlock":          "PLAYER_SHIELD_BLOCK",
		"fieldRangedCritPercentage": "PLAYER_RANGED_CRIT_PERCENTAGE",
		"fieldCombatRating1":        "PLAYER_FIELD_COMBAT_RATING_1",
		"fieldMinRangedDamage":      "UNIT_FIELD_MINRANGEDDAMAGE",
		"fieldMaxRangedDamage":      "UNIT_FIELD_MAXRANGEDDAMAGE",
	}
	selectName := func(name string) bool {
		_, alias := aliases[name]
		_, exact := upstream[strings.ToUpper(name)]
		return alias || exact || strings.HasPrefix(name, "field") || strings.Contains(name, "Field")
	}
	checked := sdkContractConstants(t, selectName)
	for _, sdk := range checked {
		name := sdk.name
		if canonical, ok := aliases[name]; ok {
			name = canonical
		}
		want, ok := upstream[strings.ReplaceAll(strings.ToUpper(name), "_", "")]
		if !ok {
			t.Errorf("%s: field %s needs an AzerothCore name mapping", sdk.file, sdk.name)
			continue
		}
		if sdk.value != want {
			t.Errorf("%s: %s = %#x, AzerothCore %s = %#x", sdk.file, sdk.name, sdk.value, name, want)
		}
	}
	if len(checked) == 0 {
		t.Fatal("no SDK update-field constants found")
	}
	if want := fields["PLAYER_VISIBLE_ITEM_2_ENTRYID"] - fields["PLAYER_VISIBLE_ITEM_1_ENTRYID"]; uint64(PlayerVisibleItemStride) != want {
		t.Errorf("visible-item stride = %d, AzerothCore expects %d", PlayerVisibleItemStride, want)
	}
	t.Logf("checked %d update-field definitions and the visible-item stride", len(checked))
}

func TestAzerothCoreCombatRatingValues(t *testing.T) {
	values := azerothCoreEnum(t, azerothCoreFile(t, "src/server/game/Entities/Unit/Unit.h"), "CombatRating")
	aliases := map[string]string{
		"combatRatingDefenseSkill": "CR_DEFENSE_SKILL",
		"combatRatingBlock":        "CR_BLOCK",
		"combatRatingHitMelee":     "CR_HIT_MELEE",
		"combatRatingHitRanged":    "CR_HIT_RANGED",
		"combatRatingHitSpell":     "CR_HIT_SPELL",
	}
	checked := sdkContractConstants(t, func(name string) bool { return strings.HasPrefix(name, "combatRating") })
	for _, sdk := range checked {
		canonical, ok := aliases[sdk.name]
		want, exists := values[canonical]
		if !ok || !exists || sdk.value != want {
			t.Errorf("%s: %s=%d, AzerothCore %s=%d (present=%v)", sdk.file, sdk.name, sdk.value, canonical, want, exists)
		}
	}
	if len(checked) != len(aliases) {
		t.Fatalf("checked %d combat rating indices, expected %d", len(checked), len(aliases))
	}
}

func TestAzerothCoreGeneratedEnums(t *testing.T) {
	spells := azerothCoreEnum(t, azerothCoreFile(t, "src/server/shared/SharedDefines.h"), "SpellCastResult")
	inventory := azerothCoreEnum(t, azerothCoreFile(t, "src/server/game/Entities/Item/Item.h"), "InventoryResult")
	trailingNumber := regexp.MustCompile(`_?\d+$`)
	for _, table := range []struct {
		file, name, prefix string
		values             map[string]uint64
	}{
		{"../session/castresults.go", "castResultNames", "SPELL_FAILED_", spells},
		{"../session/inventoryresults.go", "inventoryResultNames", "EQUIP_ERR_", inventory},
	} {
		sdk := sdkStringMap(t, table.file, table.name)
		count := 0
		for name, value := range table.values {
			if !strings.HasPrefix(name, table.prefix) {
				continue
			}
			count++
			want := strings.ToLower(strings.TrimPrefix(name, table.prefix))
			if table.prefix == "EQUIP_ERR_" {
				want = trailingNumber.ReplaceAllString(want, "")
			}
			if got := sdk[value]; got != want {
				t.Errorf("%s: code %d = %q, AzerothCore %s requires %q", table.file, value, got, name, want)
			}
		}
		if count != len(sdk) {
			t.Errorf("%s: %d entries, AzerothCore has %d", table.file, len(sdk), count)
		}
		t.Logf("checked %d entries in %s", count, table.name)
	}
	short := sdkStringMap(t, "spell_fail.go", "names")
	for value, name := range short {
		canonical := "SPELL_FAILED_" + name
		if want, ok := spells[canonical]; !ok || value != want {
			t.Errorf("SpellFailReasonName(%d) = %s, AzerothCore defines %s as %d (present=%v)", value, name, canonical, want, ok)
		}
	}
	t.Logf("checked %d short spell-error names", len(short))
}

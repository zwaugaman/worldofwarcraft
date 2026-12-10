package session

import (
	"fmt"
	"math"

	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/types"
)

const (
	fieldBlockPercentage      uint16 = 0x0400
	fieldShieldBlock          uint16 = 0x040F
	fieldRangedCritPercentage uint16 = 0x0406
	fieldCombatRating1        uint16 = 0x04CF
	fieldMinRangedDamage      uint16 = 0x0081
	fieldMaxRangedDamage      uint16 = 0x0082
	combatRatingDefenseSkill         = 1
	combatRatingBlock                = 4
	combatRatingHitMelee             = 5
	combatRatingHitRanged            = 6
	combatRatingHitSpell             = 7
)

// Update-object packets can omit zero words. Absence from the snapshot is not
// evidence of a transmitted zero, so these additions preserve unknown values.
func addCombatStats(st *types.Stats, o *client.WorldObject) {
	st.Sources = map[string]string{}
	st.Unknown = map[string]string{
		"effective_defense_skill": "not directly replicated; skill bonuses and level/class-dependent defense-rating conversion are separate",
		"melee_hit_pct":           "total hit percentage is not replicated; melee_hit_rating is a raw rating",
		"ranged_hit_pct":          "total hit percentage is not replicated; ranged_hit_rating is a raw rating",
		"spell_hit_pct":           "total hit percentage is not replicated; spell_hit_rating is a raw rating",
	}
	source := func(field uint16, name string) string { return fmt.Sprintf("%s (update field %#04x)", name, field) }
	u := func(name string, field uint16, native string) *uint32 {
		st.Sources[name] = source(field, native)
		value, ok := o.Values[field]
		if !ok {
			st.Unknown[name] = "update word not observed; zero may be omitted by the server"
			return nil
		}
		return &value
	}
	f := func(name string, field uint16, native string) *float64 {
		value := u(name, field, native)
		if value == nil {
			return nil
		}
		v := float64(math.Float32frombits(*value))
		if math.IsNaN(v) || math.IsInf(v, 0) {
			st.Unknown[name] = "non-finite update value"
			return nil
		}
		return &v
	}
	st.DefenseRating = u("defense_rating", fieldCombatRating1+combatRatingDefenseSkill, "PLAYER_FIELD_COMBAT_RATING_1[CR_DEFENSE_SKILL=1]")
	st.BlockRating = u("block_rating", fieldCombatRating1+combatRatingBlock, "PLAYER_FIELD_COMBAT_RATING_1[CR_BLOCK=4]")
	st.MeleeHitRating = u("melee_hit_rating", fieldCombatRating1+combatRatingHitMelee, "PLAYER_FIELD_COMBAT_RATING_1[CR_HIT_MELEE=5]")
	st.RangedHitRating = u("ranged_hit_rating", fieldCombatRating1+combatRatingHitRanged, "PLAYER_FIELD_COMBAT_RATING_1[CR_HIT_RANGED=6]")
	st.SpellHitRating = u("spell_hit_rating", fieldCombatRating1+combatRatingHitSpell, "PLAYER_FIELD_COMBAT_RATING_1[CR_HIT_SPELL=7]")
	st.BlockPct = f("block_pct", fieldBlockPercentage, "PLAYER_BLOCK_PERCENTAGE")
	st.BlockValue = u("block_value", fieldShieldBlock, "PLAYER_SHIELD_BLOCK")
	st.RangedCritPct = f("ranged_crit_pct", fieldRangedCritPercentage, "PLAYER_RANGED_CRIT_PERCENTAGE")

	st.Sources["ranged_weapon_speed"] = source(fieldRangedAttack, "UNIT_FIELD_RANGEDATTACKTIME") + " / 1000"
	if ms := u("ranged_attack_time_ms", fieldRangedAttack, "UNIT_FIELD_RANGEDATTACKTIME"); ms != nil {
		seconds := float64(*ms) / 1000
		st.RangedWeaponSpeed = &seconds
	} else {
		st.Unknown["ranged_weapon_speed"] = "ranged attack time not observed"
	}
	minD := f("ranged_min_damage", fieldMinRangedDamage, "UNIT_FIELD_MINRANGEDDAMAGE")
	maxD := f("ranged_max_damage", fieldMaxRangedDamage, "UNIT_FIELD_MAXRANGEDDAMAGE")
	st.Sources["ranged_weapon_damage"] = "UNIT_FIELD_MINRANGEDDAMAGE, UNIT_FIELD_MAXRANGEDDAMAGE"
	if minD != nil && maxD != nil && *minD >= 0 && *maxD >= *minD {
		st.RangedWeaponDamage = &[2]float64{*minD, *maxD}
	} else {
		st.Unknown["ranged_weapon_damage"] = "both finite, ordered, nonnegative ranged damage bounds are required"
	}
	st.Sources["ranged_dps"] = "mean(ranged_weapon_damage) / ranged_weapon_speed; rounded to 0.1"
	if st.RangedWeaponDamage != nil && st.RangedWeaponSpeed != nil && *st.RangedWeaponSpeed > 0 {
		dps := math.Round((*minD+*maxD)/2 / *st.RangedWeaponSpeed * 10) / 10
		st.RangedDPS = &dps
	} else {
		st.Unknown["ranged_dps"] = "ranged damage bounds and a positive attack interval are required"
	}

	for _, name := range []string{"defense_skill_base", "defense_skill_temporary_bonus", "defense_skill_permanent_bonus", "defense_skill_with_bonuses"} {
		st.Unknown[name] = "skill 95 entry not observed"
	}
	for slot := uint16(0); slot < 128; slot++ {
		field := fieldSkillInfo + slot*3
		if o.Values[field]&0xFFFF != 95 {
			continue
		}
		if value := u("defense_skill_base", field+1, fmt.Sprintf("PLAYER_SKILL_INFO_1_1[%d].value low16", slot)); value != nil {
			base := *value & 0xFFFF
			st.DefenseSkillBase = &base
			delete(st.Unknown, "defense_skill_base")
		}
		st.Sources["defense_skill_permanent_bonus"] = source(field+2, fmt.Sprintf("PLAYER_SKILL_INFO_1_1[%d].bonus signed high16", slot))
		if bonus := u("defense_skill_temporary_bonus", field+2, fmt.Sprintf("PLAYER_SKILL_INFO_1_1[%d].bonus signed low16", slot)); bonus != nil {
			temporary, permanent := int32(int16(*bonus&0xFFFF)), int32(int16(*bonus>>16))
			st.DefenseSkillTemporaryBonus, st.DefenseSkillPermanentBonus = &temporary, &permanent
			delete(st.Unknown, "defense_skill_temporary_bonus")
			delete(st.Unknown, "defense_skill_permanent_bonus")
		} else {
			st.Unknown["defense_skill_permanent_bonus"] = "skill bonus word not observed; zero may be omitted by the server"
		}
		if st.DefenseSkillBase != nil && st.DefenseSkillTemporaryBonus != nil && st.DefenseSkillPermanentBonus != nil {
			sum := max(0, int32(*st.DefenseSkillBase)+*st.DefenseSkillTemporaryBonus+*st.DefenseSkillPermanentBonus)
			if sum <= math.MaxUint16 {
				value := uint32(sum)
				st.DefenseSkillWithBonuses = &value
				st.Sources["defense_skill_with_bonuses"] = "max(0, defense_skill_base + defense_skill_temporary_bonus + defense_skill_permanent_bonus); excludes defense_rating"
				delete(st.Unknown, "defense_skill_with_bonuses")
			} else {
				st.Unknown["defense_skill_with_bonuses"] = "observed skill sum exceeds uint16 range"
			}
		} else {
			st.Unknown["defense_skill_with_bonuses"] = "base and both signed skill bonuses are required; defense_rating is separate"
		}
		break
	}
}

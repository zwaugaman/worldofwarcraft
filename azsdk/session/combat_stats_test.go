package session

import (
	"encoding/json"
	"math"
	"strings"
	"testing"

	"github.com/pthm/leeroy/azsdk/client"
)

func TestObservedCombatStats(t *testing.T) {
	b := testBot()
	if got := characterStats(b.world); got != nil {
		t.Fatal("stats before character observation", got)
	}
	// Use literal protocol offsets to catch crossed rating indices and array slots.
	fields := map[uint16]uint32{
		0x4D0: 689, 0x4D3: 120, 0x4D4: 80, 0x4D5: 160, 0x4D6: 240,
		0x400: math.Float32bits(23.5), 0x40F: 1300, 0x406: math.Float32bits(18.75),
		0x81: math.Float32bits(120.5), 0x82: math.Float32bits(240.5), 0x40: 2500,
		0x27C + 127*3: 95, 0x27C + 127*3 + 1: 400 | 400<<16, 0x27C + 127*3 + 2: 25<<16 | 0xFFFB,
		0x46: math.Float32bits(100), 0x47: math.Float32bits(150), 0x3E: 2000, 0x7B: 500, 0x7E: 700,
	}
	b.world.PutObjectForTest(&client.WorldObject{GUID: b.world.CharGUID(), Values: fields})
	st := characterStats(b.world)
	for name, pair := range map[string]struct {
		got  *uint32
		want uint32
	}{
		"defense": {st.DefenseRating, 689}, "block": {st.BlockRating, 120},
		"melee hit": {st.MeleeHitRating, 80}, "ranged hit": {st.RangedHitRating, 160}, "spell hit": {st.SpellHitRating, 240},
		"block value": {st.BlockValue, 1300}, "base skill": {st.DefenseSkillBase, 400}, "skill bonuses": {st.DefenseSkillWithBonuses, 420},
	} {
		if pair.got == nil || *pair.got != pair.want {
			t.Errorf("%s: %v, want %d", name, pair.got, pair.want)
		}
	}
	if st.DefenseSkillTemporaryBonus == nil || *st.DefenseSkillTemporaryBonus != -5 || st.DefenseSkillPermanentBonus == nil || *st.DefenseSkillPermanentBonus != 25 {
		t.Fatal("signed skill bonuses", st)
	}
	if st.BlockPct == nil || *st.BlockPct != 23.5 || st.RangedCritPct == nil || *st.RangedCritPct != 18.75 || st.RangedDPS == nil || *st.RangedDPS != 72.2 || st.RangedWeaponSpeed == nil || *st.RangedWeaponSpeed != 2.5 {
		t.Fatal("combat float fields", st)
	}
	if st.RangedWeaponDamage == nil || *st.RangedWeaponDamage != [2]float64{120.5, 240.5} {
		t.Fatal("ranged damage", st.RangedWeaponDamage)
	}
	if len(st.Unknown) != 4 || !strings.Contains(st.Unknown["effective_defense_skill"], "conversion") || !strings.Contains(st.Sources["defense_rating"], "CR_DEFENSE_SKILL=1") {
		t.Fatal("combat provenance", st.Sources, st.Unknown)
	}
	if st.MeleeDPS != 62.5 || st.AttackPower != 500 || st.RangedAttackPower != 700 {
		t.Fatal("legacy stats changed", st)
	}
	if base := characterStatsBase(b.world.GetObject(b.world.CharGUID())); base.Sources != nil || base.Unknown != nil {
		t.Fatal("tooltip scaling built the combat audit")
	}
}

func TestCombatStatsUnknownAndObservedZero(t *testing.T) {
	b := testBot()
	b.setupAgentAPI()
	me := &client.WorldObject{GUID: b.world.CharGUID(), Values: map[uint16]uint32{}}
	b.world.PutObjectForTest(me)
	st := characterStats(b.world)
	if st.DefenseRating != nil || st.BlockPct != nil || st.RangedDPS != nil || st.Unknown["defense_rating"] == "" {
		t.Fatal("missing fields became zero", st)
	}
	encoded, err := json.Marshal(st)
	if err != nil || strings.Contains(string(encoded), `"defense_rating":0`) {
		t.Fatal("missing rating serialized as zero", string(encoded), err)
	}
	me.Values[0x4D0], me.Values[0x400] = 0, math.Float32bits(0)
	st = characterStats(b.world)
	if st.DefenseRating == nil || *st.DefenseRating != 0 || st.BlockPct == nil || *st.BlockPct != 0 || st.Unknown["defense_rating"] != "" {
		t.Fatal("observed zero lost", st)
	}
	if _, err := b.lua.Eval(`local s=me.stats();assert(s.defense_rating==0 and s.block_pct==0 and s.ranged_dps==nil and s.unknown.ranged_dps and s.sources.defense_rating)`); err != nil {
		t.Fatal(err)
	}
}

func TestCombatStatsRejectInvalidRangedInputs(t *testing.T) {
	for _, tc := range []struct {
		name     string
		min, max float32
		ms       uint32
	}{
		{"zero interval", 100, 200, 0}, {"NaN", float32(math.NaN()), 200, 2000}, {"infinite", 100, float32(math.Inf(1)), 2000}, {"reversed", 200, 100, 2000}, {"negative", -1, 100, 2000},
	} {
		t.Run(tc.name, func(t *testing.T) {
			b := testBot()
			b.world.PutObjectForTest(&client.WorldObject{GUID: b.world.CharGUID(), Values: map[uint16]uint32{0x81: math.Float32bits(tc.min), 0x82: math.Float32bits(tc.max), 0x40: tc.ms}})
			st := characterStats(b.world)
			if st.RangedDPS != nil || st.Unknown["ranged_dps"] == "" {
				t.Fatal("invalid ranged DPS", st)
			}
			if _, err := json.Marshal(st); err != nil {
				t.Fatal("stats JSON contains non-finite data", err)
			}
		})
	}
}

func TestCombatDefenseBonusClampingAndPartialWords(t *testing.T) {
	b := testBot()
	me := &client.WorldObject{GUID: b.world.CharGUID(), Values: map[uint16]uint32{0x27C: 95, 0x27D: 10 | 400<<16}}
	b.world.PutObjectForTest(me)
	if st := characterStats(b.world); st.DefenseSkillBase == nil || *st.DefenseSkillBase != 10 || st.DefenseSkillWithBonuses != nil {
		t.Fatal("missing skill bonus word invented", st)
	}
	me.Values[0x27E] = 0xFFE7 // temporary -25, permanent 0
	st := characterStats(b.world)
	if st.DefenseSkillWithBonuses == nil || *st.DefenseSkillWithBonuses != 0 || st.DefenseSkillTemporaryBonus == nil || *st.DefenseSkillTemporaryBonus != -25 {
		t.Fatal("negative skill sum not clamped", st)
	}
}

func TestCombatStatsPreserveObservedFloatPrecision(t *testing.T) {
	b := testBot()
	value := float32(23.456789)
	b.world.PutObjectForTest(&client.WorldObject{GUID: b.world.CharGUID(), Values: map[uint16]uint32{0x400: math.Float32bits(value)}})
	st := characterStats(b.world)
	if st.BlockPct == nil || *st.BlockPct != float64(value) {
		t.Fatalf("observed block precision lost: %v", st.BlockPct)
	}
}

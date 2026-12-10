package world

import (
	"encoding/json"
	"testing"
)

func TestWorldSpellCastTimeJSON(t *testing.T) {
	for _, tc := range []struct {
		name    string
		raw     float64
		want    float64
		special bool
	}{
		{"hunter_sentinel", -1000000, 0, true},
		{"other_negative", -1, 0, true},
		{"minimum_signed", -2147483648, 0, true},
		{"instant", 0, 0, false},
		{"fireball", 1500, 1500, false},
		{"maximum_signed", 2147483647, 2147483647, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			row := newObj("id", 75, "name", "Spell", "cast_ms", tc.raw, "range_yd", 35)
			encoded, err := json.Marshal(spellCastTimeMetadata(row))
			if err != nil {
				t.Fatal(err)
			}
			var result map[string]any
			if err := json.Unmarshal(encoded, &result); err != nil {
				t.Fatal(err)
			}
			if result["cast_ms"] != tc.want || result["cast_time_raw_ms"] != tc.raw || result["cast_time_special"] != tc.special {
				t.Fatalf("wrong cast metadata: %s", encoded)
			}
			if result["id"] != float64(75) || result["name"] != "Spell" || result["range_yd"] != float64(35) {
				t.Fatalf("other spell metadata changed: %s", encoded)
			}
		})
	}
}

func TestWorldSpellQueryCastMetadata(t *testing.T) {
	worldDB(t)
	for _, tc := range []struct {
		id      string
		raw     float64
		want    float64
		special bool
	}{
		{"75", -1000000, 0, true},    // Auto Shot
		{"19434", -1000000, 0, true}, // Aimed Shot is not auto-repeat
		{"133", 1500, 1500, false},   // Fireball
		{"78", 0, 0, false},          // Heroic Strike is queued, with a zero base
	} {
		t.Run(tc.id, func(t *testing.T) {
			result := lookup(t, "spell", tc.id)
			if result["cast_ms"] != tc.want || result["cast_time_raw_ms"] != tc.raw || result["cast_time_special"] != tc.special {
				t.Fatalf("spell %s: wrong public metadata: %v", tc.id, result)
			}
		})
	}
}

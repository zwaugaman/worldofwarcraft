package session

import (
	"bytes"
	"encoding/binary"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"
)

// Exercise the actual DBC loader without requiring downloaded game data. The
// server reads SpellCastTimesEntry.CastTime as int32 and clamps negative values
// in SpellInfo::CalcCastTime; auto-repeat comes from a separate attribute.
func TestCastTimeSignedBoundariesFromDBC(t *testing.T) {
	previousDir := spellsDir
	t.Cleanup(func() {
		spellsDir, spellsOnce = previousDir, sync.Once{}
		spells, openLock = nil, nil
	})
	dir := t.TempDir()
	if err := os.Mkdir(filepath.Join(dir, "dbc"), 0700); err != nil {
		t.Fatal(err)
	}
	writeDBC := func(name string, columns int, rows [][]uint32) {
		t.Helper()
		var data bytes.Buffer
		data.WriteString("WDBC")
		for _, header := range []uint32{uint32(len(rows)), uint32(columns), uint32(columns * 4), 1} {
			if err := binary.Write(&data, binary.LittleEndian, header); err != nil {
				t.Fatal(err)
			}
		}
		for _, row := range rows {
			if len(row) != columns {
				t.Fatalf("%s fixture has %d columns, want %d", name, len(row), columns)
			}
			if err := binary.Write(&data, binary.LittleEndian, row); err != nil {
				t.Fatal(err)
			}
		}
		data.WriteByte(0)
		if err := os.WriteFile(filepath.Join(dir, "dbc", name), data.Bytes(), 0600); err != nil {
			t.Fatal(err)
		}
	}
	cases := []struct {
		name string
		raw  int32
		want uint32
	}{
		{"minimum_signed", -2147483648, 0},
		{"hunter_sentinel", -1000000, 0},
		{"minus_one", -1, 0},
		{"instant", 0, 0},
		{"one_ms", 1, 1},
		{"fireball", 1500, 1500},
		{"maximum_signed", 2147483647, 2147483647},
	}
	var castRows, spellRows [][]uint32
	for i, tc := range cases {
		castRows = append(castRows, []uint32{uint32(i + 1), uint32(tc.raw), 0, 0})
		for repeat := 0; repeat < 2; repeat++ {
			row := make([]uint32, 226)
			row[0], row[28] = uint32(1000+i*2+repeat), uint32(i+1)
			row[6] = uint32(repeat) * 0x20 // AttributesEx2 auto-repeat
			spellRows = append(spellRows, row)
		}
	}
	writeDBC("SpellCastTimes.dbc", 4, castRows)
	writeDBC("Spell.dbc", 226, spellRows)
	spellsDir, spellsOnce = dir, sync.Once{}
	for i, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			for repeat := 0; repeat < 2; repeat++ {
				id := uint32(1000 + i*2 + repeat)
				sp := spellInfo(id)
				if sp == nil {
					t.Fatalf("spell %d was not loaded", id)
				}
				if sp.CastMS != tc.want {
					t.Errorf("spell %d raw=%d: cast_ms=%d, want %d", id, tc.raw, sp.CastMS, tc.want)
				}
				if sp.CastTimeRawMS != tc.raw {
					t.Errorf("spell %d: raw cast time=%d, want %d", id, sp.CastTimeRawMS, tc.raw)
				}
				if got, want := castTimeout(id), 5*time.Second+time.Duration(tc.want)*time.Millisecond; got != want {
					t.Errorf("spell %d: request timeout=%v, want %v", id, got, want)
				}
				if got := autoRepeat(id); got != (repeat == 1) {
					t.Errorf("spell %d: auto-repeat=%v, want %v", id, got, repeat == 1)
				}
			}
		})
	}
}

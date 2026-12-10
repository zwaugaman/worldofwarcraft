package loadout

import (
	"context"
	"database/sql"
	"encoding/binary"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/pthm/leeroy/world"
)

func TestTrainingDBCValidation(t *testing.T) {
	fixture := func(records, fields int) []byte {
		b := make([]byte, 20+records*fields*4+1)
		copy(b, "WDBC")
		for i, value := range []int{records, fields, fields * 4, 1} {
			binary.LittleEndian.PutUint32(b[4+i*4:], uint32(value))
		}
		return b
	}
	valid := fixture(2, 14)
	binary.LittleEndian.PutUint32(valid[20:], 123)
	binary.LittleEndian.PutUint32(valid[20+14*4:], 456)
	for _, tc := range []struct {
		name  string
		data  []byte
		valid bool
	}{
		{"valid", valid, true},
		{"empty", fixture(0, 14), false},
		{"changed layout", fixture(1, 15), false},
		{"short header", []byte("WDBC"), false},
		{"short records", valid[:len(valid)-2], false},
		{"short strings", valid[:len(valid)-1], false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "SkillLineAbility.dbc")
			if err := os.WriteFile(path, tc.data, 0600); err != nil {
				t.Fatal(err)
			}
			var ids []uint32
			err := visitDBCFile(path, 14, func(row []uint32) { ids = append(ids, row[0]) })
			if tc.valid {
				if err != nil || !slices.Equal(ids, []uint32{123, 456}) {
					t.Fatalf("valid records: %v %v", ids, err)
				}
			} else if err == nil || len(ids) != 0 {
				t.Fatalf("accepted invalid DBC: callbacks=%v error=%v", ids, err)
			}
		})
	}
}

func TestTrainingQueryDeadline(t *testing.T) {
	if os.Getenv("LEEROY_TEST_TRAINING_REPAIR") != "1" {
		t.Skip("set LEEROY_TEST_TRAINING_REPAIR=1 for read-only database cancellation verification")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	tx, err := world.World().BeginTx(ctx, &sql.TxOptions{ReadOnly: true})
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback()
	start := time.Now()
	_, err = trainingRows(ctx, tx, "SELECT SLEEP(2)")
	if !errors.Is(err, context.DeadlineExceeded) || time.Since(start) > time.Second {
		t.Fatalf("query ignored deadline: elapsed=%v error=%v", time.Since(start), err)
	}
}

func TestTrainingClosure(t *testing.T) {
	// Reverse rank order, a quest seed (7386), a trainer learn effect (101 ->
	// 102), and a cycle all need to converge without skipping a prerequisite.
	offers := []trainerSpell{
		{47467, 0, 0, [3]int{7405}}, {7405, 0, 0, [3]int{7386}},
		{48782, 0, 0, [3]int{639}}, {639, 0, 0, [3]int{635}},
		{103, 0, 0, [3]int{102}}, {101, 0, 0, [3]int{635}},
		{999, 0, 0, [3]int{9999}}, {1000, 0, 0, [3]int{635, 9999}},
		{33391, 762, 75, [3]int{}}, {33388, 0, 0, [3]int{}},
		{34090, 762, 225, [3]int{}}, {2000, 164, 75, [3]int{}},
	}
	seeds := []int{635, 7386, 635}
	spells := trainingClosure(seeds, offers, map[int][]int{101: {102}, 102: {101}}, nil)
	for _, id := range []int{635, 639, 48782, 7386, 7405, 47467, 101, 102, 103, 33388, 33391} {
		if !slices.Contains(spells, id) {
			t.Errorf("missing reachable spell %d: %v", id, spells)
		}
	}
	for _, id := range []int{999, 1000, 34090, 2000} {
		if slices.Contains(spells, id) {
			t.Errorf("granted ineligible spell %d", id)
		}
	}
	if !slices.Equal(seeds, []int{635, 7386, 635}) {
		t.Fatal("mutated explicit kit seeds")
	}
	if got := trainingClosure(nil, nil, map[int][]int{1: {2}}, nil); len(got) != 0 {
		t.Fatal(got)
	}
	if got := trainingClosure([]int{1}, nil, map[int][]int{1: {2}, 2: {1}}, nil); !slices.Equal(got, []int{1, 2}) {
		t.Fatal(got)
	}
}

func TestTrainingStarterEligibility(t *testing.T) {
	d := &trainingDBCData{
		identities: []skillIdentity{{594, 1, 2}},
		abilities: map[int][]skillAbility{
			635: {{skill: 594, spell: 635, classMask: 2, acquire: 2}},
			639: {{skill: 594, spell: 639, classMask: 2, acquire: 0}},
			10:  {{skill: 594, spell: 10, raceMask: 2, classMask: 2, acquire: 2}},
			11:  {{skill: 594, spell: 11, classMask: 1, acquire: 2}},
			12:  {{skill: 594, spell: 12, classMask: 2, acquire: 1, minRank: 50}},
			13:  {{skill: 999, spell: 13, classMask: 2, acquire: 2}},
		},
	}
	if got := d.starters(map[int]int{594: 1, 999: 1}, 1, 2); !slices.Equal(got, []int{635}) {
		t.Fatalf("starter eligibility: %v", got)
	}
	if d.spellFits(10, 1, 2) || d.spellFits(11, 1, 2) || d.spellFits(13, 1, 2) || !d.spellFits(639, 1, 2) || !d.spellFits(99999, 1, 2) {
		t.Fatal("trainer race/class filtering differs from core")
	}
	if got := d.starters(nil, 1, 2); len(got) != 0 {
		t.Fatalf("granted unknown skill: %v", got)
	}
}

func trainingAssets(t *testing.T) {
	t.Helper()
	for _, name := range []string{"Spell", "SkillLineAbility", "SkillRaceClassInfo"} {
		if _, err := os.Stat(filepath.Join(world.DataDir(), "dbc", name+".dbc")); err != nil {
			if os.Getenv("LEEROY_REQUIRE_TRAINING_TESTS") == "1" {
				t.Fatal(err)
			}
			t.Skipf("training DBC assets unavailable: %v", err)
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := world.World().PingContext(ctx); err != nil {
		if os.Getenv("LEEROY_REQUIRE_TRAINING_TESTS") == "1" {
			t.Fatal(err)
		}
		t.Skipf("world database unavailable: %v", err)
	}
}

// Reads only the actual world schema and DBC files, never character state.
func TestTrainedSpellsWorldData(t *testing.T) {
	trainingAssets(t)
	for _, tc := range []struct {
		name               string
		class, race, level int
		want, absent       []int
	}{
		{"paladin80", 2, 1, 80, []int{635, 639, 48782}, []int{5185, 48378, 47467}},
		{"druid80", 11, 4, 80, []int{5185, 5186, 48378}, []int{635, 48782, 47467}},
		// Current Wrath data uses the percentage-based, rankless 7386.
		// Its obsolete rank chain is not a class trainer offer.
		{"warrior80", 1, 1, 80, []int{71, 355, 7386}, []int{635, 48378, 47467}},
		{"priest80", 5, 1, 80, []int{48063}, []int{48782}},
		{"paladin1", 2, 1, 1, []int{635}, []int{639, 48782, 33388}},
		{"druid1", 11, 4, 1, []int{5185}, []int{5186, 48378}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			spells, err := trainedSpells(t.Context(), world.World(), tc.class, tc.race, tc.level, nil, nil)
			if err != nil {
				t.Fatal(err)
			}
			for _, id := range tc.want {
				if !slices.Contains(spells, id) {
					t.Errorf("missing spell %d", id)
				}
			}
			for _, id := range tc.absent {
				if slices.Contains(spells, id) {
					t.Errorf("ineligible spell %d", id)
				}
			}
			t.Logf("%d eligible spells", len(spells))
		})
	}
}

// Opt-in integration test creates and drops only its own uniquely named schema.
// The live characters, inventories, and realm processes are never modified.
func TestTrainingRepairIsolated(t *testing.T) {
	if os.Getenv("LEEROY_TEST_TRAINING_REPAIR") != "1" {
		t.Skip("set LEEROY_TEST_TRAINING_REPAIR=1 for isolated database repair verification")
	}
	trainingAssets(t)
	name := fmt.Sprintf("leeroy_training_test_%d", time.Now().UnixNano())
	admin := world.DB(world.Admin, "mysql")
	if _, err := admin.Exec("CREATE DATABASE `" + name + "`"); err != nil {
		t.Fatal(err)
	}
	db := world.DB(world.Admin, name)
	t.Cleanup(func() {
		_ = db.Close()
		if _, err := admin.Exec("DROP DATABASE `" + name + "`"); err != nil {
			t.Errorf("cleanup %s: %v", name, err)
		}
	})
	exec := func(query string) {
		t.Helper()
		if _, err := db.Exec(query); err != nil {
			t.Fatal(err)
		}
	}
	scalar := func(query string) string {
		t.Helper()
		var s string
		if err := db.QueryRow(query).Scan(&s); err != nil {
			t.Fatal(err)
		}
		return s
	}
	exec(`CREATE TABLE characters (guid INT PRIMARY KEY, name VARCHAR(32) UNIQUE, class INT, race INT, level INT, online BOOL, xp INT, money INT, health INT, position_x FLOAT);
 CREATE TABLE character_spell (guid INT, spell INT, specMask INT, PRIMARY KEY(guid,spell));
 CREATE TABLE character_skills (guid INT, skill INT, value INT, max INT, PRIMARY KEY(guid,skill));
 CREATE TABLE character_inventory (guid INT, bag INT, slot INT, item INT);
 CREATE TABLE item_instance (guid INT, owner_guid INT, itemEntry INT, count INT, durability INT);
 CREATE TABLE character_talent (guid INT, spell INT, specMask INT);
 CREATE TABLE character_queststatus (guid INT, quest INT, status INT);
 CREATE TABLE character_pet (id INT, owner INT, level INT, exp INT);
 INSERT INTO characters VALUES (1,'Paladin',2,1,80,1,1234,45678,111,12.5),(2,'Druid',11,4,80,0,2345,56789,222,25.5);
 INSERT INTO character_spell VALUES (1,197,1);
 INSERT INTO character_skills VALUES (1,54,17,400);
 INSERT INTO character_inventory VALUES (1,0,0,123),(1,0,19,456),(1,456,0,789);
 INSERT INTO item_instance VALUES (123,1,100,1,17),(456,1,200,1,0),(789,1,300,20,0);
 INSERT INTO character_talent VALUES (1,123,1);
 INSERT INTO character_queststatus VALUES (1,123,1);
 INSERT INTO character_pet VALUES (123,1,80,555);`)
	before := scalar("SELECT GROUP_CONCAT(CONCAT_WS(':',guid,class,race,level,xp,money,health,position_x) ORDER BY guid) FROM characters")
	protected := map[string]string{
		"character_inventory":   "CONCAT_WS(':',guid,bag,slot,item)",
		"item_instance":         "CONCAT_WS(':',guid,owner_guid,itemEntry,count,durability)",
		"character_talent":      "CONCAT_WS(':',guid,spell,specMask)",
		"character_queststatus": "CONCAT_WS(':',guid,quest,status)",
		"character_pet":         "CONCAT_WS(':',id,owner,level,exp)",
	}
	preserved := map[string]string{}
	for table, row := range protected {
		preserved[table] = scalar("SELECT GROUP_CONCAT(" + row + " ORDER BY 1) FROM " + table)
	}
	ctx := context.Background()
	preview, err := trainCharacters(ctx, db, []string{"Paladin", "Druid"}, false)
	if err != nil || len(preview) != 2 {
		t.Fatalf("preview: %v %v", preview, err)
	}
	if scalar("SELECT COUNT(*) FROM character_spell") != "1" {
		t.Fatal("preview wrote spells")
	}
	if _, err := trainCharacters(ctx, db, []string{"Paladin", "Druid"}, true); err == nil || !strings.Contains(err.Error(), "online") {
		t.Fatalf("online roster accepted: %v", err)
	}
	if scalar("SELECT COUNT(*) FROM character_spell") != "1" {
		t.Fatal("online refusal partially wrote roster")
	}
	exec("UPDATE characters SET online=0 WHERE guid=1")
	if _, err := trainCharacters(ctx, db, []string{"Druid", "Missing"}, true); err == nil {
		t.Fatal("missing roster member was ignored")
	}
	if scalar("SELECT COUNT(*) FROM character_spell") != "1" {
		t.Fatal("missing member left partial training")
	}
	// A failure after some writes must roll back the entire roster.
	// Druid sorts before Paladin, so the second actor fails after the first's writes.
	exec(`CREATE TRIGGER reject_training BEFORE INSERT ON character_spell FOR EACH ROW BEGIN
 IF NEW.guid = 1 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'injected repair failure'; END IF; END`)
	if _, err := trainCharacters(ctx, db, []string{"Paladin", "Druid"}, true); err == nil {
		t.Fatal("injected failure was ignored")
	}
	if scalar("SELECT COUNT(*) FROM character_spell") != "1" || scalar("SELECT COUNT(*) FROM character_skills") != "1" {
		t.Fatal("failed repair left partial training")
	}
	exec("DROP TRIGGER reject_training")
	if _, err := trainCharacters(ctx, db, []string{"Paladin", "Druid"}, true); err != nil {
		t.Fatal(err)
	}
	for guid, spell := range map[int]int{1: 48782, 2: 48378} {
		if scalar(fmt.Sprintf("SELECT COUNT(*) FROM character_spell WHERE guid=%d AND spell=%d", guid, spell)) != "1" {
			t.Fatalf("missing high rank %d", spell)
		}
	}
	if scalar("SELECT value FROM character_skills WHERE guid=1 AND skill=54") != "17" {
		t.Fatal("existing weapon progress changed")
	}
	if scalar("SELECT specMask FROM character_spell WHERE guid=1 AND spell=197") != "1" {
		t.Fatal("existing spell specialization changed")
	}
	if got := scalar("SELECT GROUP_CONCAT(CONCAT_WS(':',guid,class,race,level,xp,money,health,position_x) ORDER BY guid) FROM characters"); got != before {
		t.Fatalf("character progression/state changed: %s -> %s", before, got)
	}
	for table, row := range protected {
		if got := scalar("SELECT GROUP_CONCAT(" + row + " ORDER BY 1) FROM " + table); got != preserved[table] {
			t.Errorf("%s changed: %s -> %s", table, preserved[table], got)
		}
	}
	second, err := trainCharacters(ctx, db, []string{"Paladin", "Druid"}, true)
	if err != nil {
		t.Fatal(err)
	}
	for _, p := range second {
		if len(p.AddSpells) != 0 || len(p.Skills) != 0 {
			t.Fatalf("repair not idempotent: %+v", p)
		}
	}
}

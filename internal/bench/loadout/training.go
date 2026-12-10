package loadout

import (
	"context"
	"database/sql"
	"encoding/binary"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"sync"

	"github.com/pthm/leeroy/world"
)

type trainingQuery interface {
	QueryContext(context.Context, string, ...any) (*sql.Rows, error)
}

// trainingRows also accepts a transaction, so an offline repair can validate the
// entire roster and add its training atomically.
func trainingRows(ctx context.Context, db trainingQuery, query string, args ...any) ([][]int, error) {
	rows, err := db.QueryContext(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	cols, err := rows.Columns()
	if err != nil {
		return nil, err
	}
	var out [][]int
	for rows.Next() {
		r := make([]int, len(cols))
		ptr := make([]any, len(r))
		for i := range r {
			ptr[i] = &r[i]
		}
		if err := rows.Scan(ptr...); err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, rows.Err()
}

type skillAbility struct {
	skill, spell, raceMask, classMask, minRank, superseded, acquire int
}

type skillIdentity struct{ skill, raceMask, classMask int }

type trainingDBCData struct {
	abilities  map[int][]skillAbility
	identities []skillIdentity
	learned    map[int][]int
}

// Reject missing or truncated assets instead of reporting successful training
// with a silently empty prerequisite graph.
func visitDBC(name string, fields int, visit func([]uint32)) error {
	path := filepath.Join(world.DataDir(), "dbc", name+".dbc")
	return visitDBCFile(path, fields, visit)
}

func visitDBCFile(path string, wantFields int, visit func([]uint32)) error {
	b, err := os.ReadFile(path)
	if err != nil {
		return fmt.Errorf("training: %w", err)
	}
	if len(b) < 20 || string(b[:4]) != "WDBC" {
		return fmt.Errorf("training: invalid DBC header: %s", path)
	}
	n, fields, size, stringBytes := binary.LittleEndian.Uint32(b[4:]), binary.LittleEndian.Uint32(b[8:]), binary.LittleEndian.Uint32(b[12:]), binary.LittleEndian.Uint32(b[16:])
	if fields != uint32(wantFields) {
		return fmt.Errorf("training: unsupported DBC layout: %s: expected %d fields, got %d", path, wantFields, fields)
	}
	if n == 0 || stringBytes == 0 || uint64(size) != uint64(fields)*4 || 20+uint64(n)*uint64(size)+uint64(stringBytes) > uint64(len(b)) {
		return fmt.Errorf("training: invalid or truncated DBC records: %s", path)
	}
	r := make([]uint32, int(fields))
	for i := range int(n) {
		base := 20 + i*int(size)
		for j := range r {
			r[j] = binary.LittleEndian.Uint32(b[base+j*4:])
		}
		visit(r)
	}
	return nil
}

var trainingDBC = sync.OnceValues(func() (*trainingDBCData, error) {
	d := &trainingDBCData{abilities: map[int][]skillAbility{}, learned: map[int][]int{}}
	if err := visitDBC("SkillLineAbility", 14, func(r []uint32) {
		a := skillAbility{int(r[1]), int(r[2]), int(r[3]), int(r[4]), int(r[7]), int(r[8]), int(r[9])}
		d.abilities[a.spell] = append(d.abilities[a.spell], a)
	}); err != nil {
		return nil, err
	}
	if err := visitDBC("SkillRaceClassInfo", 8, func(r []uint32) {
		d.identities = append(d.identities, skillIdentity{int(r[1]), int(r[2]), int(r[3])})
	}); err != nil {
		return nil, err
	}
	if err := visitDBC("Spell", 234, func(r []uint32) {
		for e := range 3 {
			if r[71+e] == 36 && r[116+e] != 0 { // SPELL_EFFECT_LEARN_SPELL
				d.learned[int(r[0])] = append(d.learned[int(r[0])], int(r[116+e]))
			}
		}
	}); err != nil {
		return nil, err
	}
	return d, nil
})

func masksFit(raceMask, classMask, race, class int) bool {
	return (raceMask == 0 || raceMask&(1<<(race-1)) != 0) && (classMask == 0 || classMask&(1<<(class-1)) != 0)
}

func (d *trainingDBCData) skillFits(skill, race, class int) bool {
	return slices.ContainsFunc(d.identities, func(s skillIdentity) bool {
		return s.skill == skill && masksFit(s.raceMask, s.classMask, race, class)
	})
}

// Match Player::IsSpellFitByClassAndRace, including the skill's race/class row.
func (d *trainingDBCData) spellFits(spell, race, class int) bool {
	abilities := d.abilities[spell]
	return len(abilities) == 0 || slices.ContainsFunc(abilities, func(a skillAbility) bool {
		return masksFit(a.raceMask, a.classMask, race, class) && d.skillFits(a.skill, race, class)
	})
}

// The server learns these from playercreateinfo_skills at login; they need not
// have character_spell rows. Trainer-only abilities (AcquireMethod 0) are not seeds.
func (d *trainingDBCData) starters(skills map[int]int, race, class int) []int {
	var spells []int
	for _, abilities := range d.abilities {
		for _, a := range abilities {
			rank := skills[a.skill]
			if rank == 0 || !masksFit(a.raceMask, a.classMask, race, class) || !d.skillFits(a.skill, race, class) || (a.acquire != 1 && a.acquire != 2) || (a.acquire == 1 && rank < a.minRank) {
				continue
			}
			// The core suppresses an auto-learned rank when its auto-learned successor applies.
			if a.acquire == 2 && slices.ContainsFunc(d.abilities[a.superseded], func(next skillAbility) bool { return next.acquire == 2 && rank >= next.minRank }) {
				continue
			}
			spells = append(spells, a.spell)
		}
	}
	return spells
}

type trainerSpell struct {
	spell, skill, rank int
	required           [3]int
}

// Expand learn effects and trainer prerequisites together, until neither adds a
// spell. This also lets quest rewards unlock trainer ranks, regardless of row order.
func trainingClosure(seeds []int, offers []trainerSpell, learned map[int][]int, skills map[int]int) []int {
	known := map[int]bool{}
	var spells []int
	add := func(spell int) {
		if spell > 0 && !known[spell] {
			known[spell] = true
			spells = append(spells, spell)
		}
	}
	for _, s := range seeds {
		add(s)
	}
	for previous := -1; previous != len(spells); {
		previous = len(spells)
		for i := 0; i < len(spells); i++ {
			for _, s := range learned[spells[i]] {
				add(s)
			}
		}
		for _, offer := range offers {
			rank := skills[offer.skill]
			if offer.skill == 762 {
				rank = max(rank, ridingSkill(spells))
			}
			if offer.skill != 0 && rank < offer.rank {
				continue
			}
			if !slices.ContainsFunc(offer.required[:], func(s int) bool { return s != 0 && !known[s] }) {
				add(offer.spell)
			}
		}
	}
	slices.Sort(spells)
	return spells
}

func trainedSpells(ctx context.Context, db trainingQuery, class, race, level int, seeds []int, skills map[int]int) ([]int, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if class < 1 || class > 32 || race < 1 || race > 32 || level < 1 || level > 80 {
		return nil, fmt.Errorf("training: invalid class/race/level: %d/%d/%d", class, race, level)
	}
	d, err := trainingDBC()
	if err != nil {
		return nil, err
	}
	defaults, err := trainingRows(ctx, db, `SELECT skill FROM acore_world.playercreateinfo_skills
 WHERE (raceMask = 0 OR raceMask & ?) AND (classMask = 0 OR classMask & ?)`, 1<<(race-1), 1<<(class-1))
	if err != nil {
		return nil, err
	}
	defaultSkills := map[int]int{}
	for _, r := range defaults {
		// One is the normal initial class skill value. Existing skill progression
		// can also unlock skill-value rewards during a training-only repair.
		defaultSkills[r[0]] = max(1, skills[r[0]])
	}
	all := append(slices.Clone(seeds), d.starters(defaultSkills, race, class)...)
	rows, err := trainingRows(ctx, db, `SELECT DISTINCT ts.SpellId, ts.ReqSkillLine, ts.ReqSkillRank, ts.ReqAbility1, ts.ReqAbility2, ts.ReqAbility3
 FROM acore_world.trainer_spell ts JOIN acore_world.trainer t ON t.Id = ts.TrainerId
 WHERE (t.Type = 0 AND t.Requirement = ? AND ts.ReqLevel <= ?) OR (t.Type = 1 AND ts.ReqLevel <= LEAST(?, 40))`, class, level, level)
	if err != nil {
		return nil, err
	}
	var offers []trainerSpell
	for _, r := range rows {
		if d.spellFits(r[0], race, class) {
			offers = append(offers, trainerSpell{r[0], r[1], r[2], [3]int{r[3], r[4], r[5]}})
		}
	}
	rows, err = trainingRows(ctx, db, `SELECT DISTINCT q.RewardSpell FROM acore_world.quest_template q JOIN acore_world.quest_template_addon a ON a.ID = q.ID
 WHERE a.AllowableClasses & ? AND q.MinLevel <= ? AND (q.AllowableRaces = 0 OR q.AllowableRaces & ?) AND q.RewardSpell > 0`, 1<<(class-1), level, 1<<(race-1))
	if err != nil {
		return nil, err
	}
	for _, r := range rows {
		all = append(all, d.learned[r[0]]...)
	}
	return trainingClosure(all, offers, d.learned, skills), nil
}

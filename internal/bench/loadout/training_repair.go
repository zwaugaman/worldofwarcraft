package loadout

import (
	"context"
	"database/sql"
	"fmt"
	"slices"
	"strings"
	"time"
)

type TrainingSkill struct {
	Skill int `json:"skill"`
	Value int `json:"value"`
	Max   int `json:"max"`
}

// TrainingPlan describes additions only. A repair does not replace spells,
// talents, items, money, XP, quests, position, health or existing weapon progress.
type TrainingPlan struct {
	Name      string          `json:"name"`
	GUID      int             `json:"guid"`
	Class     int             `json:"class"`
	Race      int             `json:"race"`
	Level     int             `json:"level"`
	Online    bool            `json:"online"`
	AddSpells []int           `json:"add_spells"`
	Skills    []TrainingSkill `json:"skills"`
}

// TrainCharacters previews class, class-quest and riding training at each
// character's CURRENT level. apply requires the entire named roster offline and
// commits only spell/skill additions in one transaction. Preview can inspect an
// online character, but cannot see its unsaved spellbook changes.
func TrainCharacters(names []string, apply bool) ([]TrainingPlan, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	return trainCharacters(ctx, chars(), names, apply)
}

func trainCharacters(ctx context.Context, db *sql.DB, names []string, apply bool) ([]TrainingPlan, error) {
	if len(names) == 0 {
		return nil, fmt.Errorf("training: name at least one character")
	}
	seen := map[string]bool{}
	for _, name := range names {
		key := strings.ToLower(strings.TrimSpace(name))
		if key == "" || key != strings.ToLower(name) || seen[key] {
			return nil, fmt.Errorf("training: empty, duplicate or padded character name %q", name)
		}
		seen[key] = true
	}
	// Stable lock order prevents two concurrent repairs of overlapping rosters
	// from taking their character locks in opposite orders.
	names = slices.Clone(names)
	slices.SortFunc(names, func(a, b string) int { return strings.Compare(strings.ToLower(a), strings.ToLower(b)) })
	tx, err := db.BeginTx(ctx, &sql.TxOptions{ReadOnly: !apply})
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	var plans []TrainingPlan
	for _, name := range names {
		p := TrainingPlan{Name: name, AddSpells: []int{}, Skills: []TrainingSkill{}}
		query := "SELECT guid, class, race, level, online FROM characters WHERE name = ?"
		if apply {
			query += " FOR UPDATE"
		}
		if err := tx.QueryRowContext(ctx, query, name).Scan(&p.GUID, &p.Class, &p.Race, &p.Level, &p.Online); err != nil {
			return nil, fmt.Errorf("training: %s: %w", name, err)
		}
		if apply && p.Online {
			return nil, fmt.Errorf("training: %s is online; log out the entire roster before applying", name)
		}
		rows, err := trainingRows(ctx, tx, "SELECT spell FROM character_spell WHERE guid = ?", p.GUID)
		if err != nil {
			return nil, err
		}
		var known []int
		for _, r := range rows {
			known = append(known, r[0])
		}
		rows, err = trainingRows(ctx, tx, "SELECT skill, value FROM character_skills WHERE guid = ?", p.GUID)
		if err != nil {
			return nil, err
		}
		skills := map[int]int{}
		for _, r := range rows {
			skills[r[0]] = r[1]
		}
		spells, err := trainedSpells(ctx, tx, p.Class, p.Race, p.Level, known, skills)
		if err != nil {
			return nil, fmt.Errorf("training: %s: %w", name, err)
		}
		for _, spell := range spells {
			if !slices.Contains(known, spell) {
				p.AddSpells = append(p.AddSpells, spell)
			}
			if sk, ok := spellSkill[spell]; ok && skills[sk[0]] == 0 {
				// A newly trained weapon starts at one; existing skill progress is
				// left alone. Armor proficiencies are 1/1.
				p.Skills = append(p.Skills, TrainingSkill{sk[0], 1, max(1, sk[1]*p.Level)})
				skills[sk[0]] = 1
			}
		}
		if rank := ridingSkill(spells); rank > skills[762] {
			p.Skills = append(p.Skills, TrainingSkill{762, rank, rank})
		}
		slices.SortFunc(p.Skills, func(a, b TrainingSkill) int { return a.Skill - b.Skill })
		plans = append(plans, p)
	}
	if !apply {
		return plans, nil
	}
	// No writes until every character has passed the offline/eligibility checks.
	for _, p := range plans {
		for _, spell := range p.AddSpells {
			if _, err := tx.ExecContext(ctx, "INSERT INTO character_spell (guid, spell, specMask) VALUES (?, ?, 255)", p.GUID, spell); err != nil {
				return nil, err
			}
		}
		for _, skill := range p.Skills {
			if _, err := tx.ExecContext(ctx, `INSERT INTO character_skills (guid, skill, value, max) VALUES (?, ?, ?, ?)
 ON DUPLICATE KEY UPDATE value = GREATEST(value, VALUES(value)), max = GREATEST(max, VALUES(max))`, p.GUID, skill.Skill, skill.Value, skill.Max); err != nil {
				return nil, err
			}
		}
	}
	if err := tx.Commit(); err != nil {
		return nil, err
	}
	return plans, nil
}

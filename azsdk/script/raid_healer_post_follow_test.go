package script

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

// Synthetic policy fixtures; native movement and healing require separate evidence.
func TestRaidHealerPostSwarmFollow(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("testdata", "raid_healer_post_follow.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Name    string `json:"name"`
		Fixture string `json:"fixture"`
		Check   string `json:"check"`
	}
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	for _, row := range cases {
		t.Run(row.Name, func(t *testing.T) {
			healerPolicy(t, row.Fixture+"\n"+row.Check)
		})
	}
}

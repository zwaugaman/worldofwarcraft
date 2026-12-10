package run

// Loadouts are shared with the native scenario setup tool.
import (
	"encoding/json"
	"os"
	"path/filepath"
	"strconv"

	"github.com/pthm/leeroy/internal/bench/config"
	"github.com/pthm/leeroy/internal/bench/loadout"
)

type Kit = loadout.Kit
type KitItem = loadout.KitItem
type KitSpell = loadout.KitSpell

func CharKit(char string) (*Kit, error)                        { return loadout.CharKit(char) }
func ApplyKit(k *config.Kit, char string) error                { return loadout.ApplyKit(k, char) }
func applyKit(k *config.Kit, char string, class int) error     { return loadout.ApplyKit(k, char) }
func SaveKit(char string) (*config.Kit, map[int]string, error) { return loadout.SaveKit(char) }
func atoi(s string) int                                        { n, _ := strconv.Atoi(s); return n }

func (p *player) saveKit() {
	k, err := CharKit(p.a.Char)
	if err != nil {
		p.logf("kit: %v", err)
		return
	}
	b, _ := json.Marshal(k)
	if err := os.WriteFile(filepath.Join(p.dir, "kit.json"), b, 0o644); err != nil {
		p.logf("kit: %v", err)
	}
}

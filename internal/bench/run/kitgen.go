package run

import (
	"github.com/pthm/leeroy/internal/bench/config"
	"github.com/pthm/leeroy/internal/bench/loadout"
)

func GenKit(class, race int, spec string, level, quality, maxIlvl, notFrom int) (*config.Kit, map[int]string, error) {
	return loadout.GenKit(class, race, spec, level, quality, maxIlvl, notFrom)
}
func KitYAML(k *config.Kit, notes map[int]string, header string) string {
	return loadout.KitYAML(k, notes, header)
}

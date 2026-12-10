package loadout

import (
	"context"
	"testing"
	"time"

	"github.com/pthm/leeroy/world"
)

// These queries only read world data: no character, inventory, or pet rows are changed.
// Running against the actual schema catches raw creature.id references on AzerothCore's id1 schema.
func TestGenKitWorldSchema(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := world.World().PingContext(ctx); err != nil {
		t.Skipf("world database not reachable: %v", err)
	}
	for _, tc := range []struct {
		name, spec  string
		class, race int
	}{
		{"warrior", "protwarrior", 1, 1},
		{"hunter", "beastmastery", 3, 2},
	} {
		t.Run(tc.name, func(t *testing.T) {
			kit, _, err := GenKit(tc.class, tc.race, tc.spec, 20, 2, 30, 0)
			if err != nil {
				t.Fatal(err)
			}
			if len(kit.Gear) < 8 || len(kit.Bags) != 4 {
				t.Fatalf("incomplete kit: %d gear slots, %d bags", len(kit.Gear), len(kit.Bags))
			}
			if tc.class == 3 && (kit.Pet == nil || kit.Pet.Entry == 0) {
				t.Fatal("hunter kit has no tamed pet")
			}
		})
	}
}

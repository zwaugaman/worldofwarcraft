package session

import (
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"
)

func TestSpecialCastTimeDoesNotBecomeHugeDuration(t *testing.T) {
	dir, _ := filepath.Abs("../../data")
	if _, err := os.Stat(filepath.Join(dir, "dbc", "Spell.dbc")); err != nil {
		t.Skip("no game data in ../../data")
	}
	previous := spellsDir
	t.Cleanup(func() { spellsDir, spellsOnce = previous, sync.Once{}; spells, openLock = nil, nil })
	spellsDir, spellsOnce = dir, sync.Once{}
	shot := spellInfo(75)
	if shot == nil || shot.CastMS != 0 {
		t.Fatalf("Auto Shot cast_ms=%v; a negative DBC sentinel is not a positive duration", shot)
	}
	if shot.CastTimeRawMS != -1000000 || !autoRepeat(75) {
		t.Fatalf("special/repeat metadata lost: %+v", shot)
	}
	view := testBot().spellOf(75)
	if view == nil || view.CastMS != 0 || view.CastTimeRawMS != -1000000 || !view.CastTimeSpecial {
		t.Fatalf("API lost signed metadata: %+v", view)
	}
	if fireball := spellInfo(133); fireball == nil || fireball.CastMS != 1500 || fireball.CastTimeRawMS != 1500 {
		t.Fatalf("ordinary cast changed: %+v", fireball)
	}
	if timeout := castTimeout(75); timeout != 5*time.Second {
		t.Fatalf("Auto Shot timeout=%v", timeout)
	}
}

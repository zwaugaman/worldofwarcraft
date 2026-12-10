package session

import "testing"

func TestTalentRankUsesAllocationAfterTrainerUpgrade(t *testing.T) {
	talent := talentEntry{id: 1666, ranks: []uint32{20243}}
	knowsUpgraded := func(id uint32) bool { return id == 47498 }
	if got := observedTalentRank(talent, 1, true, knowsUpgraded); got != 1 {
		t.Fatalf("upgraded Devastate lost allocated rank: %d", got)
	}
	if got := observedTalentRank(talent, 0, true, func(uint32) bool { return true }); got != 0 {
		t.Fatal("native respec overridden by old spellbook", got)
	}
	if got := observedTalentRank(talent, 0, false, func(id uint32) bool { return id == 20243 }); got != 1 {
		t.Fatal("pre-snapshot spellbook fallback lost", got)
	}
}

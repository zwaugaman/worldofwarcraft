package session

import (
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/script"
	"github.com/pthm/leeroy/azsdk/types"
)

func TestRepairWaitsForLateDurabilityObservation(t *testing.T) {
	bus := script.NewBus("")
	t.Cleanup(func() { _ = bus.Close() })
	requests := script.NewRequests(bus)
	elapsed, remaining, money := time.Duration(0), 2, uint32(100)
	handle := requests.Start(script.Spec{
		Op: "vendor.repair", Timeout: time.Minute,
		Check: func() *script.Outcome {
			return repairObservation(2, remaining, 100, money, elapsed)
		},
	})
	id := handle["id"].(int)
	for _, at := range []time.Duration{0, 1500 * time.Millisecond, 3 * time.Second, 4700 * time.Millisecond} {
		elapsed = at
		requests.Poll()
		if result := requests.Result(id); result["pending"] != true {
			t.Fatalf("repair prematurely resolved at %v: %+v", elapsed, result)
		}
	}
	// One submitted repair can still succeed after the old 1.5-second cutoff.
	elapsed, remaining, money = 4900*time.Millisecond, 0, 83
	requests.Poll()
	result := requests.Result(id)
	if result["ok"] != true || result["data"] != (types.Repaired{Fixed: 2, Cost: 17}) {
		t.Fatalf("late native repair not retained: %+v", result)
	}
	// A resolved request is immutable even when later state changes again.
	elapsed, remaining, money = 6*time.Second, 2, 80
	requests.Poll()
	if requests.Result(id)["ok"] != true {
		t.Fatal("later observation replaced terminal success")
	}
}

func TestRepairSettlingDeadline(t *testing.T) {
	if got := repairObservation(2, 0, 100, 83, 1499*time.Millisecond); got != nil {
		t.Fatalf("discarded initial update settling interval: %+v", got)
	}
	if got := repairObservation(2, 0, 100, 83, 1500*time.Millisecond); got == nil || !got.OK {
		t.Fatalf("complete repair should resolve after settling: %+v", got)
	}
	for _, remaining := range []int{1, 2} {
		got := repairObservation(2, remaining, 100, 83, 5*time.Second)
		if got == nil || got.OK || got.Code != "not_repaired" || got.Data.(types.Repaired).StillDamaged != remaining {
			t.Fatalf("unresolved/partial repair must fail at the original deadline: %+v", got)
		}
	}
}

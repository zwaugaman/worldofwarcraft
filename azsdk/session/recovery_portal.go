package session

import (
	"sync"
	"time"

	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/simtime"
)

// Worldport acknowledgement clears the object cache before destination objects
// arrive. Cached Health can still be 1, while a missing self object makes
// IsGhost false. Recovery needs a completed destination update, not that pair of
// observations. Keep only one bounded ticket; this never controls the character.
type portalRecoveryReadiness struct {
	mu          sync.Mutex
	ticket      int
	afterSeq    uint64
	targetMap   uint32
	expires     time.Time
	observedSeq uint64
	observed    bool
}

func (p *portalRecoveryReadiness) begin(seq uint64, targetMap uint32, expires time.Time) int {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.ticket++
	p.afterSeq, p.targetMap, p.expires = seq, targetMap, expires
	p.observed = false
	return p.ticket
}

// Called at the end of a self/item values update, on the packet reader. Sampling
// here avoids mistaking a partially parsed self CREATE for a naked character.
func (p *portalRecoveryReadiness) observe(seq uint64, mapID uint32, now time.Time, snapshot func() bool) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if !now.Before(p.expires) || seq <= p.afterSeq || mapID != p.targetMap {
		return
	}
	p.observedSeq, p.observed = seq, snapshot()
}

func (p *portalRecoveryReadiness) ready(ticket int, seq uint64, mapID uint32, phase client.SessionPhase, moving, locked bool, now time.Time) bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	if ticket != p.ticket || !now.Before(p.expires) || !p.observed || seq != p.observedSeq ||
		seq <= p.afterSeq || mapID != p.targetMap || phase != client.PhaseInWorld || moving || locked {
		return false
	}
	p.expires = time.Time{} // stop inspecting inventory after this ticket succeeds
	return true
}

func portalRecoveryInventoryObserved(self *client.WorldObject, object func(uint64) *client.WorldObject) bool {
	if self == nil || self.TypeID != client.ObjectTypePlayer || self.Value(client.UnitFieldMaxHealth) == 0 ||
		self.Value(client.UnitFieldHealth) == 0 || self.Value(fieldPlayerFlags)&0x10 != 0 || self.Value(client.UnitFieldBytes0) == 0 {
		return false
	}
	itemObserved := func(guid uint64) bool {
		if guid == 0 {
			return true // an actually empty slot is valid
		}
		it := object(guid)
		return it != nil && (it.TypeID == client.ObjectTypeItem || it.TypeID == client.ObjectTypeContainer) && it.Value(client.UnitFieldEntry) != 0
	}
	for slot := uint16(0); slot < 39; slot++ {
		if !itemObserved(guidAt(self, fieldInvSlots+slot*2)) {
			return false
		}
	}
	for slot := uint16(19); slot < 23; slot++ {
		guid := guidAt(self, fieldInvSlots+slot*2)
		if guid == 0 {
			continue
		}
		bag := object(guid)
		if bag == nil || bag.TypeID != client.ObjectTypeContainer {
			return false
		}
		slots := bag.Value(fieldContainerSize)
		if slots == 0 || slots > 36 {
			return false
		}
		for i := uint16(0); uint32(i) < slots; i++ {
			if !itemObserved(guidAt(bag, fieldContainerSlot+i*2)) {
				return false
			}
		}
	}
	return true
}

func (b *Bot) setupPortalRecoveryReadiness() {
	w, e := b.world, b.lua
	p := &portalRecoveryReadiness{}
	previous := w.OnObjectUpdate
	w.OnObjectUpdate = func(guid uint64, object *client.WorldObject) {
		if previous != nil {
			previous(guid, object)
		}
		if guid != w.CharGUID() && object.TypeID != client.ObjectTypeItem && object.TypeID != client.ObjectTypeContainer {
			return
		}
		_, _, _, _, mapID := w.Position()
		p.observe(w.TeleportSeq(), mapID, simtime.Now(), func() bool {
			return portalRecoveryInventoryObserved(w.GetObject(w.CharGUID()), w.GetObject)
		})
	}
	e.InternalFunc("death._portal_begin", "(map, seconds) → number", func(mapID uint32, seconds float64) int {
		return p.begin(w.TeleportSeq(), mapID, simtime.Now().Add(time.Duration(seconds*float64(time.Second))))
	})
	e.InternalFunc("death._portal_ready", "(ticket) → bool", func(ticket int) bool {
		_, _, _, _, mapID := w.Position()
		_, _, spline := w.SelfSplineDestination()
		return p.ready(ticket, w.TeleportSeq(), mapID, w.SessionPhase(), b.IsMoving() || spline, w.MovementLock() != "", simtime.Now())
	})
}

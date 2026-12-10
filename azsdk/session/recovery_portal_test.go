package session

import (
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/client"
)

func TestPortalRecoveryRequiresObservedSelfAndInventory(t *testing.T) {
	self := func() *client.WorldObject {
		return &client.WorldObject{GUID: 7, TypeID: client.ObjectTypePlayer, Values: map[uint16]uint32{
			client.UnitFieldHealth: 1, client.UnitFieldMaxHealth: 641, client.UnitFieldBytes0: 1 | 5<<8,
		}}
	}
	item := func(guid uint64) *client.WorldObject {
		return &client.WorldObject{GUID: guid, TypeID: client.ObjectTypeItem, Values: map[uint16]uint32{client.UnitFieldEntry: 3491}}
	}
	for _, tc := range []struct {
		name  string
		setup func(*client.WorldObject, map[uint64]*client.WorldObject) *client.WorldObject
		ready bool
	}{
		{"self absent despite cached health", func(_ *client.WorldObject, _ map[uint64]*client.WorldObject) *client.WorldObject { return nil }, false},
		{"self create not parsed", func(s *client.WorldObject, _ map[uint64]*client.WorldObject) *client.WorldObject {
			s.Values = nil
			return s
		}, false},
		{"self stub only", func(s *client.WorldObject, _ map[uint64]*client.WorldObject) *client.WorldObject {
			s.TypeID = 0
			return s
		}, false},
		{"still a ghost", func(s *client.WorldObject, _ map[uint64]*client.WorldObject) *client.WorldObject {
			s.Values[fieldPlayerFlags] = 0x10
			return s
		}, false},
		{"dead again", func(s *client.WorldObject, _ map[uint64]*client.WorldObject) *client.WorldObject {
			s.Values[client.UnitFieldHealth] = 0
			return s
		}, false},
		{"legitimate one health and no gear", func(s *client.WorldObject, _ map[uint64]*client.WorldObject) *client.WorldObject { return s }, true},
		{"equipped item not yet created", func(s *client.WorldObject, _ map[uint64]*client.WorldObject) *client.WorldObject {
			s.Values[fieldInvSlots+15*2] = 8
			return s
		}, false},
		{"equipped item loaded", func(s *client.WorldObject, items map[uint64]*client.WorldObject) *client.WorldObject {
			s.Values[fieldInvSlots+15*2] = 8
			items[8] = item(8)
			return s
		}, true},
		{"item stub not enough", func(s *client.WorldObject, items map[uint64]*client.WorldObject) *client.WorldObject {
			s.Values[fieldInvSlots+15*2] = 8
			items[8] = &client.WorldObject{GUID: 8}
			return s
		}, false},
		{"bag contents pending", func(s *client.WorldObject, items map[uint64]*client.WorldObject) *client.WorldObject {
			s.Values[fieldInvSlots+19*2] = 8
			items[8] = &client.WorldObject{GUID: 8, TypeID: client.ObjectTypeContainer, Values: map[uint16]uint32{
				client.UnitFieldEntry: 4496, fieldContainerSize: 6, fieldContainerSlot: 9,
			}}
			return s
		}, false},
		{"bag and contents loaded", func(s *client.WorldObject, items map[uint64]*client.WorldObject) *client.WorldObject {
			s.Values[fieldInvSlots+19*2] = 8
			items[8] = &client.WorldObject{GUID: 8, TypeID: client.ObjectTypeContainer, Values: map[uint16]uint32{
				client.UnitFieldEntry: 4496, fieldContainerSize: 6, fieldContainerSlot: 9,
			}}
			items[9] = item(9)
			return s
		}, true},
		{"bag capacity not observed", func(s *client.WorldObject, items map[uint64]*client.WorldObject) *client.WorldObject {
			s.Values[fieldInvSlots+19*2] = 8
			items[8] = &client.WorldObject{GUID: 8, TypeID: client.ObjectTypeContainer, Values: map[uint16]uint32{client.UnitFieldEntry: 4496}}
			return s
		}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			items := map[uint64]*client.WorldObject{}
			s := tc.setup(self(), items)
			if got := portalRecoveryInventoryObserved(s, func(guid uint64) *client.WorldObject { return items[guid] }); got != tc.ready {
				t.Fatalf("readiness=%v, want %v", got, tc.ready)
			}
		})
	}
}

func TestPortalRecoveryReadinessIsBoundToTransferAndTicket(t *testing.T) {
	var p portalRecoveryReadiness
	current := time.Now()
	ticket := p.begin(4, 36, current.Add(time.Minute))
	snapshots := 0
	observed := func() bool { snapshots++; return true }
	p.observe(4, 36, current, observed) // old-map self, before the worldport
	p.observe(5, 0, current, observed)  // a different destination
	if snapshots != 0 {
		t.Fatal("inspected inventory without the expected transfer")
	}
	p.observe(5, 36, current, func() bool { return false }) // worldport, but no destination self/items yet
	if p.ready(ticket, 5, 36, client.PhaseInWorld, false, false, current) {
		t.Fatal("worldport acknowledgement alone established readiness")
	}
	p.observe(5, 36, current, observed) // completed destination self/item updates
	for _, tc := range []struct {
		name           string
		ticket         int
		seq            uint64
		mapID          uint32
		phase          client.SessionPhase
		moving, locked bool
		at             time.Time
	}{
		{"different ticket", ticket + 1, 5, 36, client.PhaseInWorld, false, false, current},
		{"next teleport", ticket, 6, 36, client.PhaseInWorld, false, false, current},
		{"different map", ticket, 5, 533, client.PhaseInWorld, false, false, current},
		{"transfer in progress", ticket, 5, 36, client.PhaseFarTransfer, false, false, current},
		{"movement pending", ticket, 5, 36, client.PhaseInWorld, true, false, current},
		{"server controls movement", ticket, 5, 36, client.PhaseInWorld, false, true, current},
		{"deadline", ticket, 5, 36, client.PhaseInWorld, false, false, current.Add(time.Minute)},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if p.ready(tc.ticket, tc.seq, tc.mapID, tc.phase, tc.moving, tc.locked, tc.at) {
				t.Fatal("accepted stale or unsettled destination state")
			}
		})
	}
	if !p.ready(ticket, 5, 36, client.PhaseInWorld, false, false, current) {
		t.Fatal("completed destination update did not establish readiness")
	}
	p.observe(5, 36, current, observed)
	if snapshots != 1 || p.ready(ticket, 5, 36, client.PhaseInWorld, false, false, current) {
		t.Fatal("completed ticket kept inspecting or reused its observation")
	}
	newTicket := p.begin(5, 36, current.Add(time.Minute))
	if p.ready(newTicket, 6, 36, client.PhaseInWorld, false, false, current) {
		t.Fatal("new recovery reused the previous destination observation")
	}
	p.observe(6, 36, current, observed)
	if p.ready(ticket, 6, 36, client.PhaseInWorld, false, false, current) || !p.ready(newTicket, 6, 36, client.PhaseInWorld, false, false, current) {
		t.Fatal("recovery tickets interfered")
	}
}

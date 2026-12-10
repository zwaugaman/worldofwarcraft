package client

import (
	"bytes"
	"encoding/binary"
	"testing"
)

// Object::BuildMovementUpdate carries the vehicle entry and orientation after other movement fields.
func TestVehicleMetadataFromMovementUpdate(t *testing.T) {
	w, _ := moveTestClient()
	obj := &WorldObject{GUID: 0xF150000001000001, TypeID: ObjectTypeUnit}
	r := bytes.NewReader(le(
		uint16(0xA0),                       // UPDATEFLAG_LIVING | UPDATEFLAG_VEHICLE
		uint32(0), uint16(0), uint32(1234), // movement flags, extra flags, timestamp
		[4]float32{10, 20, 30, 1.5}, uint32(0), // position and fall time
		[9]float32{2.5, 7, 4.5, 4.7, 2.5, 7, 4.5, 3.14, 3.14},
		uint32(42), float32(1.5), uint32(0xCAFE),
	))
	w.readMovementUpdate(r, obj)
	var sentinel uint32
	if err := binary.Read(r, binary.LittleEndian, &sentinel); err != nil || sentinel != 0xCAFE {
		t.Fatalf("vehicle movement update desynchronized: sentinel=%#x err=%v", sentinel, err)
	}
	w.PutObjectForTest(obj)
	if got := w.GetObject(obj.GUID).VehicleID; got != 42 {
		t.Fatalf("vehicle metadata lost in snapshot: %d", got)
	}
	w.readMovementUpdate(bytes.NewReader(le(uint16(0x80), uint32(99))), obj) // missing orientation
	if got := w.GetObject(obj.GUID).VehicleID; got != 42 {
		t.Fatalf("truncated movement update changed vehicle entry to %d", got)
	}
}

// Ordinary passengers get MOVEMENTFLAG_ONTRANSPORT without a driver control GUID or UNIT_FIELD_CHARM.
func TestVehiclePassengerState(t *testing.T) {
	for _, tc := range []struct {
		name      string
		guid      uint64
		vehicleID uint32
		typeID    uint8
	}{
		{"creature vehicle", 0xF150000001000001, 42, ObjectTypeUnit},
		{"player vehicle", 0x55, 42, ObjectTypePlayer},
		{"boat", 0x1FC0000000000001, 0, ObjectTypeGameObj},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w, _ := moveTestClient()
			w.PutObjectForTest(&WorldObject{GUID: tc.guid, TypeID: tc.typeID, VehicleID: tc.vehicleID})
			w.teleportedTo(movementInfo{flags: moveFlagOnTransport, transGUID: tc.guid, transSeat: 1})
			want := uint64(0)
			if tc.vehicleID != 0 {
				want = tc.guid
			}
			if got := w.VehicleGUID(); got != want || w.IsOnVehicle() != (want != 0) {
				t.Fatalf("passenger vehicle=%#x on_vehicle=%v, want %#x", got, w.IsOnVehicle(), want)
			}
			w.teleportedTo(movementInfo{})
			if w.IsOnVehicle() {
				t.Fatal("passenger still on vehicle after leaving transport")
			}
		})
	}
}

func TestPlayerVehicleAnnouncements(t *testing.T) {
	w, _ := moveTestClient()
	const player = uint64(0x55)
	w.teleportedTo(movementInfo{flags: moveFlagOnTransport, transGUID: player, transSeat: 1})
	for _, id := range []uint32{42, 0} {
		w.handlePacket(SmsgPlayerVehicleData, append(packGUIDForTest(player), le(id)...))
		if obj := w.GetObject(player); obj == nil || obj.VehicleID != id {
			t.Fatalf("announcement lost: %+v", obj)
		}
		w.handlePacket(SmsgPlayerVehicleData, packGUIDForTest(player)) // truncated: preserve the cached entry
		if got := w.GetObject(player).VehicleID; got != id {
			t.Fatalf("truncated announcement changed entry to %d, want %d", got, id)
		}
		if w.IsOnVehicle() != (id != 0) {
			t.Fatalf("player vehicle entry=%d, on_vehicle=%v", id, w.IsOnVehicle())
		}
	}
}

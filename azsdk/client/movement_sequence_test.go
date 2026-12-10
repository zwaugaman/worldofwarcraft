package client

import (
	"bytes"
	"math"
	"testing"
	"time"
)

// MoveSplineInit::Launch prefixes the common spline body with packed mover GUID,
// and, for transport-local paths, a packed transport GUID and signed seat.
func sequenceSplinePacket(guid, transport uint64, id, flags, duration uint32, destination [3]float32) []byte {
	buf := new(bytes.Buffer)
	writePackedGUID(buf, guid)
	if transport != 0 {
		writePackedGUID(buf, transport)
		buf.WriteByte(2)
	}
	buf.Write(le(uint8(0), [3]float32{10, 20, 100}, id, uint8(4), float32(0.25), flags, duration, uint32(1), destination))
	return buf.Bytes()
}

func splineAcks(sent []sentPkt) []sentPkt {
	var acks []sentPkt
	for _, packet := range sent {
		if packet.op == CmsgMoveSplineDone {
			acks = append(acks, packet)
		}
	}
	return acks
}

func requireSplineAck(t *testing.T, sent []sentPkt, id uint32) movementInfo {
	t.Helper()
	acks := splineAcks(sent)
	if len(acks) != 1 {
		t.Fatalf("sent %d spline completions, want one", len(acks))
	}
	_, mi, rest := readSent(t, acks[0], false)
	if !bytes.Equal(rest, le(id)) {
		t.Fatalf("spline ID must follow MovementInfo: got %x, want %x", rest, le(id))
	}
	return mi
}

func TestTaxiSplineCompletion(t *testing.T) {
	w, sent := moveTestClient()
	w.setPhase(PhaseInWorld, "test")
	destination := [3]float32{50, 60, 80}
	w.handlePacket(SmsgMonsterMove, sequenceSplinePacket(7, 0, 42, splineFlying, 2000, destination))
	pending := w.splineDone
	if pending == nil {
		t.Fatal("taxi segment never scheduled its completion")
	}
	// The values update carrying TAXI_FLIGHT can arrive after the spline packet.
	w.getOrCreateObject(7).setValue(UnitFieldFlags, UnitFlagTaxiFlight)
	w.finishSplineDone(pending, pending.due.Add(-time.Millisecond))
	if len(*sent) != 0 {
		t.Fatal("taxi completed before reaching the endpoint")
	}
	w.finishSplineDone(pending, pending.due)
	mi := requireSplineAck(t, *sent, 42)
	if got := [3]float32{mi.pos[0], mi.pos[1], mi.pos[2]}; got != destination || mi.flags&moveFlagOnTransport != 0 {
		t.Fatalf("taxi completion position=%v flags=%#x", mi.pos, mi.flags)
	}
	if _, _, active := w.SelfSplineDestination(); active {
		t.Fatal("completed flight remains active")
	}
	w.finishSplineDone(pending, pending.due.Add(time.Second))
	requireSplineAck(t, *sent, 42) // exactly once
}

func TestSplineCompletionTimer(t *testing.T) {
	w, _ := moveTestClient()
	w.stopChan = make(chan struct{})
	defer close(w.stopChan)
	packets := make(chan sentPkt, 1)
	w.OnPacketSend = func(op uint16, data []byte) {
		packets <- sentPkt{op, append([]byte(nil), data...)}
	}
	w.setPhase(PhaseInWorld, "test")
	w.getOrCreateObject(7).setValue(UnitFieldFlags, UnitFlagTaxiFlight)
	w.handlePacket(SmsgMonsterMove, sequenceSplinePacket(7, 0, 42, splineFlying, 20, [3]float32{50, 60, 80}))
	select {
	case packet := <-packets:
		requireSplineAck(t, []sentPkt{packet}, 42)
	case <-time.After(2 * time.Second):
		t.Fatal("spline timer never sent its completion")
	}
}

func TestSplineCompletionScope(t *testing.T) {
	for _, tc := range []struct {
		name  string
		guid  uint64
		flags uint32
		taxi  bool
	}{
		{"another unit", 8, splineFlying, true},
		{"ordinary forced move", 7, 0, true},
		{"non taxi flight", 7, splineFlying, false},
		{"cyclic flight", 7, splineFlying | splineCyclic, true},
		{"frozen flight", 7, splineFlying | splineFrozen, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w, sent := moveTestClient()
			w.setPhase(PhaseInWorld, "test")
			if tc.taxi {
				w.getOrCreateObject(7).setValue(UnitFieldFlags, UnitFlagTaxiFlight)
			}
			w.handlePacket(SmsgMonsterMove, sequenceSplinePacket(tc.guid, 0, 42, tc.flags, 2000, [3]float32{50, 60, 80}))
			if pending := w.splineDone; pending != nil {
				w.finishSplineDone(pending, pending.due)
			}
			if len(*sent) != 0 || w.splineDone != nil {
				t.Fatalf("unrelated movement generated completion: sent=%v pending=%v", *sent, w.splineDone)
			}
		})
	}
}

func TestSplineCompletionCancellation(t *testing.T) {
	for _, replacement := range []string{"path", "stop", "empty", "near teleport", "far teleport", "logout"} {
		t.Run(replacement, func(t *testing.T) {
			w, sent := moveTestClient()
			w.setPhase(PhaseInWorld, "test")
			w.getOrCreateObject(7).setValue(UnitFieldFlags, UnitFlagTaxiFlight)
			w.handlePacket(SmsgMonsterMove, sequenceSplinePacket(7, 0, 42, splineFlying, 2000, [3]float32{50, 60, 80}))
			pending := w.splineDone
			if pending == nil {
				t.Fatal("missing initial completion")
			}
			switch replacement {
			case "path":
				w.handlePacket(SmsgMonsterMove, sequenceSplinePacket(7, 0, 43, 0, 100, [3]float32{100, 200, 50}))
			case "stop":
				w.handlePacket(SmsgMonsterMove, append(packGUIDForTest(7), le(uint8(0), [3]float32{10, 20, 100}, uint32(43), uint8(1))...))
			case "empty":
				w.handlePacket(SmsgMonsterMove, append(packGUIDForTest(7), le(uint8(0), [3]float32{10, 20, 100}, uint32(43), uint8(0), uint32(0), uint32(0), uint32(0))...))
			case "near teleport":
				w.handlePacket(MsgMoveTeleportAck, append(packGUIDForTest(7), le(uint32(43), uint32(0), uint16(0), uint32(123), [4]float32{1000, 2000, 50, 1.5}, uint32(0))...))
			case "far teleport":
				w.handlePacket(SmsgNewWorld, le(uint32(1), [4]float32{1000, 2000, 50, 1.5}))
			case "logout":
				w.setPhase(PhaseLogout, "test")
			}
			w.finishSplineDone(pending, pending.due)
			if acks := splineAcks(*sent); len(acks) != 0 || w.splineDone != nil {
				t.Fatalf("stale spline completion survived %s: acks=%v pending=%v", replacement, acks, w.splineDone)
			}
		})
	}
}

func TestVehicleBoardingAndExitSequence(t *testing.T) {
	w, sent := moveTestClient()
	w.setPhase(PhaseInWorld, "test")
	const transport = uint64(0xF150000001000001)
	w.PutObjectForTest(&WorldObject{GUID: transport, TypeID: ObjectTypeUnit, VehicleID: 42, PosX: 100, PosY: 200, PosZ: 30, Orientation: math.Pi / 2})
	w.rooted = true // the root acknowledgment can precede boarding's completion
	w.handlePacket(SmsgMonsterMoveTransport, sequenceSplinePacket(7, transport, 51, splineTransportEnter, 500, [3]float32{2, 3, 4}))
	if guid, local := w.Transport(); guid != transport || local != [4]float32{2, 3, 4, 0.25} || w.VehicleGUID() != transport {
		t.Fatalf("boarding lost passenger state: guid=%#x local=%v vehicle=%#x", guid, local, w.VehicleGUID())
	}
	assertPosition := func(want [4]float32) {
		t.Helper()
		x, y, z, o, _ := w.Position()
		got := [4]float32{x, y, z, o}
		for i := range got {
			if math.Abs(float64(got[i]-want[i])) > 0.001 {
				t.Fatalf("passenger position=%v, want %v", got, want)
			}
		}
	}
	assertPosition([4]float32{97, 202, 34, math.Pi/2 + 0.25})
	w.TransportPose = func(uint64) (float32, float32, float32, float32, bool) { return 300, 400, 50, 0, true }
	assertPosition([4]float32{302, 403, 54, 0.25})
	// A timetable callback need not know a vehicle: fall back to its cached pose.
	w.TransportPose = func(uint64) (float32, float32, float32, float32, bool) { return 0, 0, 0, 0, false }
	w.PutObjectForTest(&WorldObject{GUID: transport, TypeID: ObjectTypeUnit, VehicleID: 42, PosX: 150, PosY: 250, PosZ: 40, Orientation: math.Pi / 2})
	assertPosition([4]float32{147, 252, 44, math.Pi/2 + 0.25})
	pending := w.splineDone
	if pending == nil {
		t.Fatal("boarding never scheduled completion")
	}
	w.finishSplineDone(pending, pending.due)
	mi := requireSplineAck(t, *sent, 51)
	if mi.flags&moveFlagOnTransport == 0 || mi.transGUID != transport || mi.transSeat != 2 || mi.transPos != [4]float32{2, 3, 4, 0.25} || math.Abs(float64(mi.pos[0]-147)) > 0.001 {
		t.Fatalf("boarding acknowledgment lost transport data: %+v", mi)
	}
	*sent = nil
	destination := [3]float32{160, 260, 40}
	w.handlePacket(SmsgMonsterMove, sequenceSplinePacket(7, 0, 52, splineTransportExit, 500, destination))
	if guid, _ := w.Transport(); guid != 0 || w.IsOnVehicle() {
		t.Fatal("exit left us attached to the vehicle")
	}
	pending = w.splineDone
	if pending == nil {
		t.Fatal("exit never scheduled completion")
	}
	w.finishSplineDone(pending, pending.due)
	mi = requireSplineAck(t, *sent, 52)
	if mi.flags&moveFlagOnTransport != 0 || [3]float32{mi.pos[0], mi.pos[1], mi.pos[2]} != destination {
		t.Fatalf("exit acknowledgment retained boarding data: %+v", mi)
	}
}

func TestTruncatedSplineDoesNotArmCompletion(t *testing.T) {
	for _, transport := range []uint64{0, 0xF150000001000001} {
		w, sent := moveTestClient()
		flags, op := uint32(splineFlying), uint16(SmsgMonsterMove)
		if transport != 0 {
			flags, op = splineTransportEnter, SmsgMonsterMoveTransport
		}
		packet := sequenceSplinePacket(7, transport, 42, flags, 2000, [3]float32{50, 60, 80})
		w.handlePacket(op, packet[:len(packet)-1])
		if guid, _ := w.Transport(); guid != 0 || w.splineDone != nil || len(*sent) != 0 {
			t.Fatalf("truncated path changed transport/completion: guid=%#x pending=%v sent=%v", guid, w.splineDone, *sent)
		}
	}
}

func TestTeleportDropsPreviousSpline(t *testing.T) {
	for _, near := range []bool{true, false} {
		name := "far"
		if near {
			name = "near"
		}
		t.Run(name, func(t *testing.T) {
			w, _ := moveTestClient()
			w.setPhase(PhaseInWorld, "test")
			w.spline.set([][3]float32{{10, 20, 100}, {50, 60, 100}}, time.Hour)
			position := [4]float32{1000, 2000, 50, 1.5}
			if near {
				packet := append(packGUIDForTest(7), le(uint32(42), uint32(0), uint16(0), uint32(123), position, uint32(0))...)
				w.handlePacket(MsgMoveTeleportAck, packet)
			} else {
				w.handlePacket(SmsgNewWorld, le(uint32(1), position))
			}
			x, y, z, o, _ := w.Position()
			if got := [4]float32{x, y, z, o}; got != position {
				t.Fatalf("old spline overwrote teleport: %v, want %v", got, position)
			}
			if _, _, active := w.SelfSplineDestination(); active {
				t.Fatal("previous map's spline remains active")
			}
		})
	}
}

func TestTruncatedTeleportDoesNotChangePhase(t *testing.T) {
	w, _ := moveTestClient()
	w.setPhase(PhaseInWorld, "test")
	w.handlePacket(MsgMoveTeleportAck, append(packGUIDForTest(7), le(uint32(42), uint32(0))...))
	if phase := w.SessionPhase(); phase != PhaseInWorld {
		t.Fatalf("truncated teleport left phase %s", phase)
	}
}

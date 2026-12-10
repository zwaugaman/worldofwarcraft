package client

import (
	"bytes"
	"encoding/binary"
	"errors"
	"github.com/pthm/leeroy/azsdk/simtime"
	"testing"
	"time"
)

func controlledWorld(t *testing.T) (*WorldClient, *sdk011Conn, PetControl) {
	t.Helper()
	conn := &sdk011Conn{}
	w := sdk011World(conn)
	w.charGUID = 7
	w.UpdatePosition(10, 20, 100, 1.2)
	w.setPhase(PhaseInWorld, "fixture")
	const g uint64 = 0xF1300041A3000008
	controlSelf(w, g, 0)
	w.PutObjectForTest(&WorldObject{GUID: g, TypeID: ObjectTypeUnit, PosX: 20, PosY: 30, PosZ: 1, LastPosUpdate: simtime.Now(), ObservedRunSpeed: 4, Values: map[uint16]uint32{UnitFieldHealth: 100, UnitFieldMaxHealth: 100}})
	w.handlePacket(SmsgClientControlUpdate, controlPacket(g, 1))
	p, e := w.ControlledPosition()
	if e != nil {
		t.Fatal(e)
	}
	t.Cleanup(func() { w.Close() })
	return w, conn, p.Control
}
func TestControlledMovementPacketKeepsPlayerBodyAndIdleFlags(t *testing.T) {
	w, _, s := controlledWorld(t)
	x, y, z, o, m := w.Position()
	sent := []sentPkt{}
	w.OnPacketSend = func(op uint16, d []byte) { sent = append(sent, sentPkt{op, append([]byte(nil), d...)}) }
	p := [4]float32{21, 30, 1, 0}
	if e := w.SendControlledMovement(s, MsgMoveStartForward, p, simtime.Now(), nil); e != nil {
		t.Fatal(e)
	}
	if e := w.SendHeartbeat(); e != nil {
		t.Fatal(e)
	}
	p[0] = 24
	if e := w.SendControlledMovement(s, MsgMoveStop, p, simtime.Now(), nil); e != nil {
		t.Fatal(e)
	}
	if xx, yy, zz, oo, mm := w.Position(); xx != x || yy != y || zz != z || oo != o || mm != m {
		t.Fatal("controlled movement replaced player body", xx, yy, zz, oo)
	}
	for i, packet := range sent {
		r := bytes.NewReader(packet.data)
		g, e := readPackedGUID(r)
		if e != nil || g != s.GUID {
			t.Fatal("wrong native mover", g, e)
		}
		mi, e := readMovementInfo(r)
		if e != nil || r.Len() != 0 {
			t.Fatal("invalid movement layout", e, r.Len())
		}
		if (i < 2 && mi.flags != MoveFlagForward) || (i == 2 && mi.flags != 0) {
			t.Fatal("idle keepalive interrupted controlled walking", i, mi.flags)
		}
	}
	got, e := w.ControlledPosition()
	if e != nil || got.Position != p || got.Source != "client_movement_sent" {
		t.Fatal(got, e)
	}
	if w.MovementLock() != "possessing" {
		t.Fatal("body movement not fenced")
	}
	if e = w.sendPacket(MsgMoveStartForward, []byte{0}); !errors.Is(e, ErrServerDriven) {
		t.Fatal("ordinary body sender bypassed grant", e)
	}
}
func TestControlledMovementRevocationAndCancellationFenceWrite(t *testing.T) {
	for _, mode := range []string{"revoked", "regrant", "cancelled"} {
		t.Run(mode, func(t *testing.T) {
			w, conn, s := controlledWorld(t)
			valid := true
			w.OnPacketSend = func(uint16, []byte) {
				if mode == "cancelled" {
					valid = false
				} else {
					w.handlePacket(SmsgClientControlUpdate, controlPacket(s.GUID, 0))
					if mode == "regrant" {
						w.handlePacket(SmsgClientControlUpdate, controlPacket(s.GUID, 1))
					}
				}
			}
			e := w.SendControlledMovement(s, MsgMoveStartForward, [4]float32{21, 30, 1, 0}, time.Time{}, func() bool { return valid })
			if !errors.Is(e, ErrControlledLost) || conn.bytes.Len() != 0 {
				t.Fatal("stale packet reached socket", e, conn.bytes.Len())
			}
		})
	}
}
func TestControlledMovementRequiresObservedNativeState(t *testing.T) {
	for _, mode := range []string{"speed", "position", "health", "root", "transport", "vehicle"} {
		t.Run(mode, func(t *testing.T) {
			w, _, s := controlledWorld(t)
			o := w.GetObject(s.GUID)
			switch mode {
			case "speed":
				o.ObservedRunSpeed = 0
			case "position":
				o.LastPosUpdate = time.Time{}
				o.PosX, o.PosY, o.PosZ = 0, 0, 0
			case "health":
				delete(o.Values, UnitFieldHealth)
			case "root":
				o.ObservedMoveFlags = moveFlagRoot
			case "transport":
				o.OnTransport = 10
			case "vehicle":
				o.VehicleID = 12
			}
			w.PutObjectForTest(o)
			if _, e := w.ControlledPosition(); e == nil {
				t.Fatal("missing/unsupported state authorized movement")
			}
		})
	}
}
func TestControlledNativeSpeedCreateAndUpdatesDoNotUsePlayerSpeed(t *testing.T) {
	w, _, s := controlledWorld(t)
	obj := w.GetObject(s.GUID)
	var sp [9]float32
	sp[0], sp[1] = 2.5, 3.25
	b := new(bytes.Buffer)
	binary.Write(b, binary.LittleEndian, uint16(0x20))
	binary.Write(b, binary.LittleEndian, uint32(0))
	binary.Write(b, binary.LittleEndian, uint16(0))
	binary.Write(b, binary.LittleEndian, uint32(1))
	binary.Write(b, binary.LittleEndian, [4]float32{20, 30, 1, 0})
	binary.Write(b, binary.LittleEndian, uint32(0))
	binary.Write(b, binary.LittleEndian, sp)
	w.readMovementUpdate(bytes.NewReader(b.Bytes()), obj)
	w.PutObjectForTest(obj)
	if p, e := w.ControlledPosition(); e != nil || p.Speed != 3.25 || w.MoveSpeed() != BaseSpeedRun {
		t.Fatal(p, e, w.MoveSpeed())
	}
	payload := append(packGUIDForTest(s.GUID), le(uint32(4), uint8(0), float32(5.5))...)
	w.handleForceSpeedChange(moveRun, payload)
	if p, e := w.ControlledPosition(); e != nil || p.Speed != 5.5 || w.MoveSpeed() != BaseSpeedRun {
		t.Fatal(p, e, w.MoveSpeed())
	}
}

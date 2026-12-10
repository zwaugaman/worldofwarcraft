package client

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"
	"math"
	"time"
)

var ErrControlledLost = errors.New("controlled mover grant changed")

type ControlledPose struct {
	Control  PetControl
	Position [4]float32
	Map      uint32
	Speed    float32
	Flags    uint32
	Source   string
}
type controlledMotion struct {
	control  PetControl
	position [4]float32
	flags    uint32
	observed time.Time
	sent     bool
}

func sameControl(a, b PetControl) bool {
	return a.Granted && b.Granted && a.Kind == "possessed" && b.Kind == a.Kind && a.GUID == b.GUID && a.Generation == b.Generation
}

// ControlledPosition never aliases or updates the player body's movement state.
// After a send it is a local transmitted pose, not a server acknowledgement.
func (w *WorldClient) ControlledPosition() (ControlledPose, error) {
	s := w.PetControlSnapshot()
	if !s.Granted || s.Kind != "possessed" {
		return ControlledPose{}, ErrControlledLost
	}
	o := w.GetObject(s.GUID)
	if o == nil || !o.HasKnownPosition() {
		return ControlledPose{}, fmt.Errorf("controlled position unavailable")
	}
	if o.TypeID != ObjectTypeUnit || o.VehicleID != 0 || o.OnTransport != 0 {
		return ControlledPose{}, fmt.Errorf("only a grounded possessed creature is supported")
	}
	health, known := o.Values[UnitFieldHealth]
	if !known || health == 0 || o.Value(UnitFieldFlags)&(unitFlagStunned|unitFlagConfused|unitFlagFleeing|UnitFlagTaxiFlight) != 0 || o.ObservedMoveFlags&(moveFlagRoot|MoveFlagFalling|MoveFlagSwimming|MoveFlagFlying|moveFlagOnTransport) != 0 {
		return ControlledPose{}, fmt.Errorf("controlled movement blocked or health unknown")
	}
	if o.ObservedRunSpeed <= 0 || math.IsNaN(float64(o.ObservedRunSpeed)) || math.IsInf(float64(o.ObservedRunSpeed), 0) {
		return ControlledPose{}, fmt.Errorf("controlled native speed unavailable")
	}
	_, _, _, _, m := w.Position()
	w.controlledMu.Lock()
	defer w.controlledMu.Unlock()
	c := &w.controlledMotion
	if !sameControl(c.control, s) || o.LastPosUpdate.After(c.observed) {
		*c = controlledMotion{control: s, position: [4]float32{o.PosX, o.PosY, o.PosZ, o.Orientation}, observed: o.LastPosUpdate}
	}
	source := "cached_server_pose"
	if c.sent {
		source = "client_movement_sent"
	}
	return ControlledPose{Control: s, Position: c.position, Map: m, Speed: o.ObservedRunSpeed, Flags: c.flags, Source: source}, nil
}

func (w *WorldClient) SendControlledMovement(s PetControl, op uint16, p [4]float32, at time.Time, valid func() bool) error {
	switch op {
	case MsgMoveStartForward, MsgMoveStop, MsgMoveHeartbeat, MsgMoveSetFacing:
	default:
		return fmt.Errorf("unsupported controlled walking opcode")
	}
	for _, v := range p {
		if math.IsNaN(float64(v)) || math.IsInf(float64(v), 0) {
			return fmt.Errorf("nonfinite controlled pose")
		}
	}
	if !sameControl(s, w.PetControlSnapshot()) {
		return ErrControlledLost
	}
	w.controlledSendMu.Lock()
	defer w.controlledSendMu.Unlock()
	return w.sendControlledMovementLocked(s, op, p, at, valid)
}

func (w *WorldClient) sendControlledMovementLocked(s PetControl, op uint16, p [4]float32, at time.Time, valid func() bool) error {
	// Serialize writers separately; observation never waits for a socket write.
	w.controlledMu.Lock()
	snapshot := w.controlledMotion
	w.controlledMu.Unlock()
	c := &snapshot
	if !sameControl(c.control, s) {
		return ErrControlledLost
	}
	flags := c.flags
	if op == MsgMoveStartForward {
		flags = MoveFlagForward
	}
	if op == MsgMoveStop {
		flags = 0
	}
	b := new(bytes.Buffer)
	writePackedGUID(b, s.GUID)
	binary.Write(b, binary.LittleEndian, flags)
	binary.Write(b, binary.LittleEndian, uint16(0))
	binary.Write(b, binary.LittleEndian, movementMSTime(at))
	binary.Write(b, binary.LittleEndian, p)
	binary.Write(b, binary.LittleEndian, uint32(0))
	guard := func() bool {
		return sameControl(s, w.PetControlSnapshot()) && w.IsInWorld() && (valid == nil || valid())
	}
	if err := w.sendPacketGuarded(op, b.Bytes(), guard, true); err != nil {
		return err
	}
	w.controlledMu.Lock()
	defer w.controlledMu.Unlock()
	current := &w.controlledMotion
	if !sameControl(current.control, s) || current.observed != snapshot.observed {
		return ErrControlledLost
	}
	current.position, current.flags, current.sent = p, flags, true
	return nil
}

func (w *WorldClient) controlledHeartbeat() error {
	p, err := w.ControlledPosition()
	if err != nil {
		return err
	}
	w.controlledSendMu.Lock()
	defer w.controlledSendMu.Unlock()
	w.controlledMu.Lock()
	position := w.controlledMotion.position
	w.controlledMu.Unlock()
	return w.sendControlledMovementLocked(p.Control, MsgMoveHeartbeat, position, time.Time{}, nil)
}

func (o *WorldObject) setObservedLocomotion(flags uint32, speed float32) {
	o.valuesMu.Lock()
	defer o.valuesMu.Unlock()
	o.ObservedMoveFlags = flags
	if speed > 0 {
		o.ObservedRunSpeed = speed
	}
}

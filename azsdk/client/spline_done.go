package client

import (
	"bytes"
	"encoding/binary"
	"math"
	"time"

	"github.com/pthm/leeroy/azsdk/simtime"
)

// CmsgMoveSplineDone completes a taxi segment or a vehicle transport change.
const (
	CmsgMoveSplineDone uint16 = 0x02C9
)

type splineCompletion struct {
	id          uint32
	mapID       uint32
	due         time.Time
	destination [3]float32
	transport   uint64
	taxiOnly    bool
	cancel      chan struct{}
}

// Caller holds moveMu. Replacing a spline or teleporting invalidates its pending acknowledgment.
func (w *WorldClient) cancelSplineDoneLocked() {
	if w.splineDone != nil {
		close(w.splineDone.cancel)
		w.splineDone = nil
	}
}

func (w *WorldClient) scheduleSplineDone(id, duration uint32, destination [3]float32, transport uint64, taxiOnly bool) {
	w.moveMu.Lock()
	w.cancelSplineDoneLocked()
	pending := &splineCompletion{
		id: id, mapID: w.mapID, due: simtime.Now().Add(time.Duration(duration) * time.Millisecond),
		destination: destination, transport: transport, taxiOnly: taxiOnly, cancel: make(chan struct{}),
	}
	w.splineDone = pending
	w.moveMu.Unlock()
	go func() {
		timer := simtime.NewTimer(simtime.Until(pending.due))
		defer timer.Stop()
		select {
		case <-w.stopChan:
		case <-pending.cancel:
		case <-timer.C:
			w.finishSplineDone(pending, simtime.Now())
		}
	}()
}

func (w *WorldClient) finishSplineDone(pending *splineCompletion, now time.Time) {
	w.moveMu.Lock()
	defer w.moveMu.Unlock()
	if w.splineDone != pending || now.Before(pending.due) {
		return
	}
	phase := w.SessionPhase()
	if w.mapID != pending.mapID || w.transport.guid != pending.transport ||
		phase == PhaseFarTransfer || phase == PhaseNearTeleport || phase == PhaseLogout {
		w.cancelSplineDoneLocked()
		return
	}
	if pending.taxiOnly {
		me := w.GetObject(w.charGUID)
		if me == nil || me.Value(UnitFieldFlags)&UnitFlagTaxiFlight == 0 {
			w.cancelSplineDoneLocked()
			return
		}
	}
	if pending.transport == 0 {
		p := pending.destination
		w.setPositionLocked(p[0], p[1], p[2], w.orientation)
	} else {
		w.refreshTransportPositionLocked()
	}
	w.spline.clear()
	buf := new(bytes.Buffer)
	writePackedGUID(buf, w.charGUID)
	w.writeSelfMovement(buf, 0, movementMSTime(now))
	binary.Write(buf, binary.LittleEndian, pending.id) // after MovementInfo, unlike movement-force acknowledgments
	w.cancelSplineDoneLocked()
	if err := w.sendPacket(CmsgMoveSplineDone, buf.Bytes()); err != nil {
		w.logAt(LogDebug, "CMSG_MOVE_SPLINE_DONE send: %v", err)
	}
}

// Caller holds moveMu. Vehicle poses can come from their object update when no timetable callback handles them.
func (w *WorldClient) refreshTransportPositionLocked() {
	if w.transport.guid == 0 {
		return
	}
	var x, y, z, o float32
	var ok bool
	if w.TransportPose != nil {
		x, y, z, o, ok = w.TransportPose(w.transport.guid)
	}
	if !ok {
		if base := w.GetObject(w.transport.guid); base != nil && base.HasKnownPosition() {
			x, y, z, o, ok = base.PosX, base.PosY, base.PosZ, base.Orientation, true
		}
	}
	if ok {
		p := w.transport.pos
		s, c := math.Sincos(float64(o))
		w.setPositionLocked(x+p[0]*float32(c)-p[1]*float32(s), y+p[1]*float32(c)+p[0]*float32(s), z+p[2], o+p[3])
	}
}

// The reader starts at PacketBuilder::WriteCommonMonsterMovePart, after the unit, transport and seat.
func (w *WorldClient) handleSelfTransportMove(transport uint64, seat int8, r *bytes.Reader) {
	var head struct {
		Unknown uint8
		Start   [3]float32
		ID      uint32
		Type    uint8
	}
	if binary.Read(r, binary.LittleEndian, &head) != nil || head.Type > 4 || transport == 0 {
		return
	}
	var orientation float32
	switch head.Type {
	case 2:
		r.Seek(12, 1) // facing point
	case 3:
		r.Seek(8, 1) // facing target
	case 4:
		if binary.Read(r, binary.LittleEndian, &orientation) != nil {
			return
		}
	}
	destination := head.Start
	var flags, duration uint32
	if head.Type != 1 {
		if binary.Read(r, binary.LittleEndian, &flags) != nil {
			return
		}
		if flags&splineAnimation != 0 {
			r.Seek(5, 1)
		}
		if binary.Read(r, binary.LittleEndian, &duration) != nil {
			return
		}
		if flags&splineParabolic != 0 {
			r.Seek(8, 1)
		}
		var count uint32
		if binary.Read(r, binary.LittleEndian, &count) != nil || count == 0 {
			return
		}
		if !splinePathFits(r, flags, count) {
			return
		}
		path := readSplinePath(r, flags, count, head.Start)
		destination = path[len(path)-1]
	}
	w.moveMu.Lock()
	w.cancelSplineDoneLocked()
	w.spline.clear()
	w.fall = nil
	w.currentMoveFlags = 0
	w.transport = selfTransport{guid: transport, seat: seat, pos: [4]float32{destination[0], destination[1], destination[2], orientation}}
	w.refreshTransportPositionLocked()
	x, y, z := w.posX, w.posY, w.posZ
	w.moveMu.Unlock()
	w.applySelfServerRelocate(x, y, z, "monster_move_transport")
	if flags&splineTransportEnter != 0 && flags&(splineCyclic|splineFrozen) == 0 {
		w.scheduleSplineDone(head.ID, duration, destination, transport, false)
	}
}

// Validate the advertised path before decoding it or acknowledging its completion.
func splinePathFits(r *bytes.Reader, flags, count uint32) bool {
	if count == 0 {
		return false
	}
	need := int64(12) + int64(count-1)*4
	if flags&splineMaskCatmullRom != 0 {
		need = int64(count) * 12
	}
	return need <= int64(r.Len())
}

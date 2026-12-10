package client

import (
	"bytes"
	"encoding/binary"
	"math"
)

func (w *WorldClient) observeRunSpeed(g uint64, s float32) {
	if s < 0 || math.IsNaN(float64(s)) || math.IsInf(float64(s), 0) {
		return
	}
	w.objectsMu.RLock()
	o := w.objects[g]
	w.objectsMu.RUnlock()
	if o != nil {
		o.valuesMu.Lock()
		o.ObservedRunSpeed = s
		o.valuesMu.Unlock()
	}
}
func (w *WorldClient) controlledRunSpeed(data []byte) {
	r := bytes.NewReader(data)
	g, err := readPackedGUID(r)
	if err != nil {
		return
	}
	s := w.PetControlSnapshot()
	if !s.Granted || s.Kind != "possessed" || s.GUID != g {
		return
	}
	var count uint32
	var speed float32
	if binary.Read(r, binary.LittleEndian, &count) != nil {
		return
	}
	if _, err = r.ReadByte(); err != nil {
		return
	}
	if binary.Read(r, binary.LittleEndian, &speed) != nil || speed <= 0 || math.IsNaN(float64(speed)) || math.IsInf(float64(speed), 0) {
		return
	}
	w.observeRunSpeed(g, speed)
	p, err := w.ControlledPosition()
	if err != nil {
		return
	}
	w.controlledSendMu.Lock()
	defer w.controlledSendMu.Unlock()
	w.controlledMu.Lock()
	snapshot := w.controlledMotion
	w.controlledMu.Unlock()
	c := &snapshot
	if !sameControl(c.control, s) {
		return
	}
	b := new(bytes.Buffer)
	writePackedGUID(b, g)
	binary.Write(b, binary.LittleEndian, count)
	binary.Write(b, binary.LittleEndian, c.flags)
	binary.Write(b, binary.LittleEndian, uint16(0))
	binary.Write(b, binary.LittleEndian, getMSTime())
	binary.Write(b, binary.LittleEndian, c.position)
	binary.Write(b, binary.LittleEndian, uint32(0))
	binary.Write(b, binary.LittleEndian, p.Speed)
	_ = w.sendPacketGuarded(CmsgForceRunSpeedChangeAck, b.Bytes(), func() bool { return sameControl(s, w.PetControlSnapshot()) && w.IsInWorld() }, true)
}

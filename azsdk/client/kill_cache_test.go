package client

import (
	"bytes"
	"testing"
)

func TestConfirmedDeathAllowsFreshHealthValues(t *testing.T) {
	w := NewWorldClient("u", nil, func(string, ...interface{}) {})
	const guid = 0xF130000000000042
	w.PutObjectForTest(&WorldObject{GUID: guid, TypeID: ObjectTypeUnit,
		Values: map[uint16]uint32{UnitFieldHealth: 100, UnitFieldMaxHealth: 200}})
	w.MarkObjectDead(guid)
	if w.GetObject(guid).IsAlive() {
		t.Fatal("confirmed death is still alive")
	}
	w.readValuesUpdate(bytes.NewReader(le(uint8(1), uint32(1)<<UnitFieldHealth, uint32(75))), guid)
	if o := w.GetObject(guid); !o.IsAlive() || o.Health() != 75 || o.MaxHealth() != 200 {
		t.Fatal("a later native health update did not supersede the kill")
	}
}

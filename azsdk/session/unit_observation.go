package session

import (
	"math"
	"sort"

	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/types"
)

func observedUnitValue(o *client.WorldObject, field uint16) *uint32 {
	if v, ok := o.Values[field]; ok {
		return &v
	}
	return nil
}

func cachedUnitPosition(o *client.WorldObject) *types.UnitObservationPosition {
	if o == nil || !o.HasKnownPosition() {
		return nil
	}
	return finiteUnitPosition(o.PosX, o.PosY, o.PosZ)
}

func finiteUnitPosition(x, y, z float32) *types.UnitObservationPosition {
	for _, v := range []float32{x, y, z} {
		if math.IsNaN(float64(v)) || math.IsInf(float64(v), 0) {
			return nil
		}
	}
	return &types.UnitObservationPosition{X: float64(x), Y: float64(y), Z: float64(z)}
}

func (b *Bot) unitObservationOrigin() *types.UnitObservationPosition {
	if b.world == nil || cachedUnitPosition(b.world.GetObject(b.world.CharGUID())) == nil {
		return nil
	}
	x, y, z, _, _ := b.world.Position()
	return finiteUnitPosition(x, y, z)
}

// o is a private cache clone. Do not route this through the rich model builders:
// even a single units.get can do metadata and geometry work through newReach.
func cachedUnitObservation(o *client.WorldObject, origin *types.UnitObservationPosition) *types.UnitObservation {
	if o == nil || o.GUID == 0 || !o.IsUnit() || o.Values[client.UnitFieldFlags]&client.UnitFlagNotSelectable != 0 {
		return nil
	}
	kind := "creature"
	if o.TypeID == client.ObjectTypePlayer {
		kind = "player"
	}
	u := &types.UnitObservation{
		GUID: types.GUID(o.GUID), Kind: kind, Name: o.Name,
		Entry: observedUnitValue(o, client.UnitFieldEntry), Level: observedUnitValue(o, client.UnitFieldLevel),
		Health: observedUnitValue(o, client.UnitFieldHealth), MaxHealth: observedUnitValue(o, client.UnitFieldMaxHealth),
		UnitFlags: observedUnitValue(o, client.UnitFieldFlags), DynamicFlags: observedUnitValue(o, client.UnitDynamicFlags),
		Position: cachedUnitPosition(o),
	}
	if u.Entry == nil && o.Entry != 0 {
		entry := o.Entry
		u.Entry = &entry
	}
	if kind == "player" {
		u.PlayerFlags = observedUnitValue(o, fieldPlayerFlags)
	}
	low, hasLow := o.Values[client.UnitFieldTarget]
	high, hasHigh := o.Values[client.UnitFieldTarget+1]
	if hasLow && hasHigh {
		u.TargetObserved = true
		u.Target = types.GUID(uint64(low) | uint64(high)<<32)
	}
	if origin != nil && u.Position != nil {
		dx, dy, dz := u.Position.X-origin.X, u.Position.Y-origin.Y, u.Position.Z-origin.Z
		distance := math.Sqrt(dx*dx + dy*dy + dz*dz)
		u.Distance = &distance
	}
	return u
}

func (b *Bot) observeUnit(guid uint64) *types.UnitObservation {
	if b.world == nil || guid == 0 {
		return nil
	}
	return cachedUnitObservation(b.world.GetObject(guid), b.unitObservationOrigin())
}

func (b *Bot) scanUnits(dist float32) []types.UnitObservation {
	if math.IsNaN(float64(dist)) || math.IsInf(float64(dist), 0) {
		panic("units.scan: dist must be finite")
	}
	if dist <= 0 {
		dist = 30
	}
	origin := b.unitObservationOrigin()
	if origin == nil {
		return nil // unknown origin is distinct from an observed empty cache scan
	}
	out := []types.UnitObservation{}
	for _, o := range b.world.GetNearbyUnits(dist) {
		u := cachedUnitObservation(o, origin)
		if u != nil && u.Distance != nil && *u.Distance <= float64(dist) {
			out = append(out, *u)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if *out[i].Distance == *out[j].Distance {
			return out[i].GUID < out[j].GUID
		}
		return *out[i].Distance < *out[j].Distance
	})
	return out
}

func (b *Bot) setupUnitObservation() {
	b.lua.Func("units.observe", "(guid) → UnitObservation?", "cached creature/player fields only; nil for missing, non-unit or hidden-trigger objects. No geometry, metadata lookup, name request or action; absent fields stay nil", b.observeUnit)
	b.lua.Func("units.scan", "([dist = 30]) → UnitObservation[]?", "cached positioned creatures within straight-line 3D dist, nearest first (GUID breaks ties); nil if observer position is unknown, empty array if no matches. dist<=0 uses 30. Excludes hidden triggers; no geometry, metadata lookup, name request or action", b.scanUnits)
}

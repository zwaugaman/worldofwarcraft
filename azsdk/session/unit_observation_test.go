package session

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"strconv"
	"sync/atomic"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/navigation"
	"github.com/pthm/leeroy/azsdk/script"
)

func observationBot(t *testing.T) *Bot {
	t.Helper()
	b := testBot()
	t.Cleanup(b.lua.Close)
	b.setupUnitObservation()
	return b
}

func observationOrigin(b *Bot) {
	// Zero is this unconnected test client's synthetic self GUID. The API still
	// refuses observe("0"); only the origin cache uses this fixture object.
	b.world.PutObjectForTest(&client.WorldObject{GUID: b.world.CharGUID(), TypeID: client.ObjectTypePlayer, LastPosUpdate: time.Now()})
	b.world.UpdatePosition(0, 0, 0, 0)
}

func observedCreature(guid uint64, x, y, z float32) *client.WorldObject {
	return &client.WorldObject{GUID: guid, TypeID: client.ObjectTypeUnit, PosX: x, PosY: y, PosZ: z, LastPosUpdate: time.Now()}
}

func observationLua(t *testing.T, b *Bot, code string) {
	t.Helper()
	if _, err := b.lua.Eval(code); err != nil {
		t.Fatal(err)
	}
}

func TestUnitObservationRawFieldsAndGUIDPrecision(t *testing.T) {
	b := observationBot(t)
	observationOrigin(b)
	const guid uint64 = 0xF130000000000042
	o := observedCreature(guid, 3, 4, 0)
	o.Name = "Already cached"
	o.Values = map[uint16]uint32{client.UnitFieldEntry: 29213, client.UnitFieldHealth: 0, client.UnitFieldMaxHealth: 3000, client.UnitFieldLevel: 80, client.UnitFieldFlags: 0, client.UnitDynamicFlags: 1}
	b.world.PutObjectForTest(o)
	g := strconv.FormatUint(guid, 10)
	observationLua(t, b, fmt.Sprintf(`
    saved=units.observe(%q)
    assert(type(saved.guid)=="string" and saved.guid==%q and saved.kind=="creature")
    assert(saved.entry==29213 and saved.name=="Already cached" and saved.level==80)
    assert(saved.health==0 and saved.max_health==3000 and saved.unit_flags==0 and saved.dynamic_flags==1)
    assert(saved.position.x==3 and saved.position.y==4 and saved.position.z==0 and saved.distance==5)
    assert(saved.alive==nil and saved.reaction==nil and saved.attackable==nil and saved.in_sight==nil and saved.reachable==nil)
    assert(saved.player_flags==nil)
  `, g, g))
	v, err := b.lua.Eval(`return json.encode(saved)`)
	if err != nil {
		t.Fatal(err)
	}
	var raw map[string]any
	if err := json.Unmarshal([]byte(v.(string)), &raw); err != nil || raw["guid"] != g || raw["health"] != float64(0) || raw["unit_flags"] != float64(0) {
		t.Fatalf("JSON lost exact GUID/zero: %v, %v", v, err)
	}
	observationLua(t, b, `saved.health=999`)
	if b.world.GetObject(guid).Value(client.UnitFieldHealth) != 0 {
		t.Fatal("Lua observation mutated the object cache")
	}
}

func TestUnitObservationMissingValuesAndPose(t *testing.T) {
	b := observationBot(t)
	b.world.PutObjectForTest(&client.WorldObject{GUID: 42, TypeID: client.ObjectTypeUnit, Entry: 55})
	observationLua(t, b, `
    local u=units.observe("42")
    assert(u.guid=="42" and u.entry==55 and u.kind=="creature")
    assert(u.health==nil and u.max_health==nil and u.level==nil and u.name==nil)
    assert(u.unit_flags==nil and u.dynamic_flags==nil and u.position==nil and u.distance==nil)
    assert(units.scan()==nil)
  `)
	observationOrigin(b)
	observationLua(t, b, `assert(json.encode(units.scan())=="[]");assert(units.observe("42").position==nil)`)
	b.world.PutObjectForTest(observedCreature(42, 0, 0, 0))
	observationLua(t, b, `local u=units.observe("42");assert(u.position.x==0 and u.position.y==0 and u.position.z==0 and u.distance==0)`)
	bad := observedCreature(43, float32(math.NaN()), 2, 3)
	b.world.PutObjectForTest(bad)
	observationLua(t, b, `local u=units.observe("43");assert(u.position==nil and u.distance==nil);assert(#units.scan()==1)`)
	b.world.PutObjectForTest(&client.WorldObject{GUID: b.world.CharGUID(), TypeID: client.ObjectTypePlayer})
	observationLua(t, b, `local u=units.observe("42");assert(u.position.x==0 and u.distance==nil and units.scan()==nil)`)
}

func TestUnitObservationTargetWordsPreserveUnknownAndZero(t *testing.T) {
	const target uint64 = 0xF1300001ABCDEF01
	for _, tc := range []struct {
		name     string
		fields   map[uint16]uint32
		observed bool
		target   uint64
	}{
		{"missing", nil, false, 0},
		{"low word only", map[uint16]uint32{client.UnitFieldTarget: uint32(target & 0xffffffff)}, false, 0},
		{"high word only", map[uint16]uint32{client.UnitFieldTarget + 1: uint32(target >> 32)}, false, 0},
		{"explicit zero pair", map[uint16]uint32{client.UnitFieldTarget: 0, client.UnitFieldTarget + 1: 0}, true, 0},
		{"large complete target", map[uint16]uint32{client.UnitFieldTarget: uint32(target & 0xffffffff), client.UnitFieldTarget + 1: uint32(target >> 32)}, true, target},
		{"explicit zero high word", map[uint16]uint32{client.UnitFieldTarget: 7, client.UnitFieldTarget + 1: 0}, true, 7},
	} {
		t.Run(tc.name, func(t *testing.T) {
			b := observationBot(t)
			b.world.PutObjectForTest(&client.WorldObject{GUID: 42, TypeID: client.ObjectTypeUnit, Values: tc.fields})
			want := "nil"
			if tc.target != 0 {
				want = strconv.Quote(strconv.FormatUint(tc.target, 10))
			}
			observationLua(t, b, fmt.Sprintf(`local u=units.observe("42");assert(u.target_observed==%t and u.target==%s)`, tc.observed, want))
			v, err := b.lua.Eval(`return json.encode(units.observe("42"))`)
			if err != nil {
				t.Fatal(err)
			}
			var raw map[string]any
			if err := json.Unmarshal([]byte(v.(string)), &raw); err != nil || raw["target_observed"] != tc.observed {
				t.Fatalf("target observation flag: %v, %v", raw, err)
			}
			if tc.target == 0 && raw["target"] != nil || tc.target != 0 && raw["target"] != strconv.FormatUint(tc.target, 10) {
				t.Fatalf("target GUID lost precision or missing-state semantics: %v", raw)
			}
		})
	}
}

func TestUnitObservationFiltersAndScanOrdering(t *testing.T) {
	b := observationBot(t)
	observationOrigin(b)
	const big uint64 = 0xF130000000000042
	for _, o := range []*client.WorldObject{
		observedCreature(3, 0, 0, 0), observedCreature(2, 3, 4, 0), observedCreature(big, 0, 0, 5),
		observedCreature(4, 30, 0, 0), observedCreature(5, 31, 0, 0), observedCreature(6, 0, 0, 31),
		{GUID: 7, TypeID: client.ObjectTypePlayer, PosX: 1, Values: map[uint16]uint32{fieldPlayerFlags: 0x10, client.UnitFieldHealth: 1}},
		{GUID: 8, TypeID: client.ObjectTypeGameObj, PosX: 1},
		{GUID: 9, TypeID: client.ObjectTypeUnit}, // pose not observed
		{GUID: 10, TypeID: client.ObjectTypeUnit, PosX: 1, Values: map[uint16]uint32{client.UnitFieldFlags: client.UnitFlagNotSelectable}},
		{GUID: 11, TypeID: client.ObjectTypePlayer, PosX: 1, Values: map[uint16]uint32{client.UnitFieldFlags: client.UnitFlagNotSelectable}},
		{GUID: 12, TypeID: client.ObjectTypeItem, PosX: 1},
		{GUID: 13, PosX: 1}, // GUID/position alone do not establish unit type
	} {
		b.world.PutObjectForTest(o)
	}
	observationLua(t, b, fmt.Sprintf(`
    local a=units.scan()
    assert(#a==4 and a[1].guid=="3" and a[2].guid=="2" and a[3].guid==%q and a[4].guid=="4")
    assert(a[4].distance==30 and #units.scan(29)==3 and #units.scan(31)==6)
    assert(#units.scan(0)==4 and #units.scan(-1)==4)
    local p=units.observe("7")
    assert(p.kind=="player" and p.player_flags==16 and p.health==1 and p.alive==nil)
    for _,g in ipairs({"0","8","10","11","12","13","999"}) do assert(units.observe(g)==nil) end
    assert(units.observe("9").position==nil)
    for _,d in ipairs({0/0,math.huge,-math.huge}) do assert(not pcall(units.scan,d)) end
    assert(not pcall(units.observe,42))
  `, strconv.FormatUint(big, 10)))
}

type observationGeometryTrap struct{ navigation.Navigator }

func (*observationGeometryTrap) FindPathContext(context.Context, uint32, navigation.Point3D, navigation.Point3D) (*navigation.PathResult, error) {
	panic("cache observation entered pathfinding")
}

func (*observationGeometryTrap) InLineOfSight(uint32, navigation.Point3D, navigation.Point3D) (bool, bool) {
	panic("cache observation entered line of sight")
}

func (*observationGeometryTrap) GetHeight(uint32, float32, float32, float32) (float32, bool) {
	panic("cache observation entered ground geometry")
}

func (*observationGeometryTrap) GetTerrainHeight(uint32, float32, float32) (float32, bool) {
	panic("cache observation entered terrain geometry")
}

func TestUnitObservationRealLuaAvoidsGeometryMetadataAndActions(t *testing.T) {
	b := testBot()
	t.Cleanup(b.lua.Close)
	b.nav = &observationGeometryTrap{}
	b.playerName = func(uint64) string { panic("cache observation requested a player name") }
	var sent atomic.Int32
	b.world.OnPacketSend = func(uint16, []byte) { sent.Add(1) }
	b.setupCoreAPI() // exercises the single production setup registration
	observationOrigin(b)
	for i := uint64(1); i <= 256; i++ {
		o := observedCreature(i, float32(i%20), float32(i/20), 0)
		o.Values = map[uint16]uint32{client.UnitFieldEntry: 29213, client.UnitFieldHealth: 100, client.UnitFieldMaxHealth: 100}
		b.world.PutObjectForTest(o)
	}
	b.world.PutObjectForTest(&client.WorldObject{GUID: 500, TypeID: client.ObjectTypePlayer, PosX: 1})
	observationLua(t, b, `
    local a=units.scan(120)
    assert(#a==256)
    for _,u in ipairs(a) do
      local one=units.observe(u.guid)
      assert(one.entry==29213 and one.name==nil and one.health==100 and one.reaction==nil)
    end
    local p=units.observe("500");assert(p.kind=="player" and p.name==nil)
  `)
	if sent.Load() != 0 {
		t.Fatalf("cache observations sent %d packets", sent.Load())
	}
	if err := script.ValidateDocs(b.lua.Docs()); err != nil {
		t.Fatal(err)
	}
}

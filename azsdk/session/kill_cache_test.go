package session

import (
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"strconv"
	"testing"

	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/script"
	"github.com/pthm/leeroy/azsdk/types"
)

func killCacheBot(t *testing.T) *Bot {
	t.Helper()
	b := observationBot(t)
	b.clog = &combatLog{}
	observationOrigin(b)
	return b
}

func killCacheObject(guid uint64) *client.WorldObject {
	o := observedCreature(guid, 3, 4, 0)
	o.Name, o.Entry = "Observed creature", 16573
	o.Values = map[uint16]uint32{client.UnitFieldHealth: 100, client.UnitFieldMaxHealth: 200,
		client.UnitFieldFlags: 0x80000, client.UnitDynamicFlags: 0}
	return o
}

func killCachePacket(credited, victim uint64) []byte {
	return binary.LittleEndian.AppendUint64(binary.LittleEndian.AppendUint64(nil, credited), victim)
}

func assertKillCacheDead(t *testing.T, b *Bot, guid uint64) {
	t.Helper()
	o := b.world.GetObject(guid)
	if o == nil {
		t.Fatalf("native target %d disappeared from the fixture cache", guid)
	}
	if o.IsAlive() || o.Health() != 0 {
		t.Fatalf("native kill left target %d alive=%t health=%d", guid, o.IsAlive(), o.Health())
	}
	if u := b.GetUnitInfo(guid); u == nil || u.IsAlive || u.Health != 0 {
		t.Fatalf("rich observation did not see native death: %#v", u)
	}
	observationLua(t, b, fmt.Sprintf(`local u=units.observe(%q);assert(u and u.health==0)`, strconv.FormatUint(guid, 10)))
}

func TestPartyKillCacheFacts(t *testing.T) {
	const victim uint64 = 0xF1300000ABCDEF01
	const neighbor uint64 = 0xF1300001ABCDEF01 // same low word; never the killed unit
	for _, credited := range []uint64{0, 42} {
		t.Run(fmt.Sprintf("credit_%d", credited), func(t *testing.T) {
			b := killCacheBot(t)
			b.world.PutObjectForTest(killCacheObject(victim))
			b.world.PutObjectForTest(killCacheObject(neighbor))
			var emitted []script.Event
			b.lua.Bus.Listen(func(event script.Event) {
				emitted = append(emitted, event)
				if b.world.GetObject(victim).IsAlive() {
					t.Error("kill was published before the cache reflected death")
				}
			})
			b.handlePartyKillLog(killCachePacket(credited, victim))
			assertKillCacheDead(t, b, victim)
			if o := b.world.GetObject(neighbor); !o.IsAlive() || o.Health() != 100 {
				t.Fatal("kill changed a different full GUID")
			}
			if len(emitted) != 1 || emitted[0].Data.(types.Kill).Victim.GUID != types.GUID(victim) {
				t.Fatalf("lost native kill identity: %#v", emitted)
			}
			// An unconnected fixture's own GUID is zero. Attribution and counters
			// retain the old behavior independently of the new cache fact.
			wantType, wantKills := "party_kill", 0
			if credited == b.world.CharGUID() {
				wantType, wantKills = "kill", 1
			}
			if emitted[0].Type != wantType || b.kills != wantKills {
				t.Fatal("cache correction changed kill attribution")
			}
			if b.isKnownDead(victim) {
				t.Fatal("native death became a persistent GUID blacklist")
			}
			observationLua(t, b, fmt.Sprintf(`local u=units.observe(%q);assert(u.max_health==200 and u.dynamic_flags==0 and u.unit_flags==524288)`, strconv.FormatUint(victim, 10)))
		})
	}
}

func TestPartyKillCacheSparseAndMissingObjects(t *testing.T) {
	const victim uint64 = 0xF130000000000042
	t.Run("sparse", func(t *testing.T) {
		b := killCacheBot(t)
		o := killCacheObject(victim)
		o.Values = nil
		b.world.PutObjectForTest(o)
		b.handlePartyKillLog(killCachePacket(42, victim))
		assertKillCacheDead(t, b, victim)
		observationLua(t, b, fmt.Sprintf(`local u=units.observe(%q);assert(u.max_health==nil and u.unit_flags==nil and u.dynamic_flags==nil)`, strconv.FormatUint(victim, 10)))
	})
	t.Run("missing", func(t *testing.T) {
		b := killCacheBot(t)
		b.handlePartyKillLog(killCachePacket(42, victim))
		if b.world.GetObject(victim) != nil || b.lua.Bus.Seq() != 1 {
			t.Fatal("kill invented an object or lost the native event")
		}
	})
}

func TestPartyKillCacheAcceptsFreshLife(t *testing.T) {
	for _, kind := range []uint8{client.ObjectTypeUnit, client.ObjectTypePlayer} {
		t.Run(fmt.Sprintf("kind_%d", kind), func(t *testing.T) {
			b := killCacheBot(t)
			const victim uint64 = 42
			o := killCacheObject(victim)
			o.TypeID = kind
			o.IsPlayer = kind == client.ObjectTypePlayer
			b.world.PutObjectForTest(o)
			b.handlePartyKillLog(killCachePacket(99, victim))
			b.handlePartyKillLog(killCachePacket(99, victim))
			assertKillCacheDead(t, b, victim)
			// A later native object snapshot supersedes the earlier kill. No
			// timer, permanent exclusion or predicted resurrection is needed.
			o = b.world.GetObject(victim)
			o.Values[client.UnitFieldHealth] = 75
			b.world.PutObjectForTest(o)
			if u := b.GetUnitInfo(victim); !u.IsAlive || u.Health != 75 || b.isKnownDead(victim) {
				t.Fatal("fresh living state was blocked by an earlier kill")
			}
			observationLua(t, b, `assert(units.observe("42").health==75)`)
		})
	}
}

func TestPartyKillCacheRejectsMalformedPackets(t *testing.T) {
	const victim uint64 = 0xF130000000000042
	packet := killCachePacket(0, victim)
	for length := 0; length < len(packet); length++ {
		t.Run(fmt.Sprintf("truncated_%d", length), func(t *testing.T) {
			b := killCacheBot(t)
			b.world.PutObjectForTest(killCacheObject(victim))
			b.clog.onPacket(smsgPartyKillLog, packet[:length])
			b.handlePartyKillLog(packet[:length])
			if !b.world.GetObject(victim).IsAlive() || b.lua.Bus.Seq() != 0 || b.kills != 0 || len(b.clog.evs) != 0 {
				t.Fatal("truncated packet changed state or invented a kill")
			}
		})
	}
	t.Run("zero_victim", func(t *testing.T) {
		b := killCacheBot(t)
		b.clog.onPacket(smsgPartyKillLog, killCachePacket(0, 0))
		b.handlePartyKillLog(killCachePacket(0, 0))
		if b.lua.Bus.Seq() != 0 || b.kills != 0 || len(b.clog.evs) != 0 {
			t.Fatal("zero victim invented a kill")
		}
	})
}

// Native typed events and refusal fields are retained verbatim in the fixture.
// Packet credit and the earlier positive health are synthetic, not wire captures.
func TestNativeRaidKillCacheReplay(t *testing.T) {
	raw, err := os.ReadFile("testdata/native_raid_dead_targets.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Source  struct{ SHA256 string }
		Summary struct {
			Matched int `json:"preceded_by_same_actor_native_kill_for_exact_target"`
			Cases   int `json:"distinct_kill_witnesses"`
		}
		Cases []struct {
			Actor     string
			ActorGUID types.GUID `json:"actor_guid"`
			Started   int64      `json:"controller_started_ms"`
			Kill      struct {
				Seq   uint64
				GameT int64 `json:"game_t"`
				Type  string
				Data  types.Kill
			} `json:"kill_event"`
			Refusals []struct {
				At      int64 `json:"at_ms"`
				Target  types.GUID
				Outcome struct {
					OK    *bool
					Error struct{ Code string }
				}
			}
		}
	}
	if err := json.Unmarshal(raw, &fixture); err != nil {
		t.Fatal(err)
	}
	if hash, err := hex.DecodeString(fixture.Source.SHA256); err != nil || len(hash) != 32 || len(fixture.Cases) == 0 || len(fixture.Cases) != fixture.Summary.Cases {
		t.Fatal("missing provenance or inconsistent native case count")
	}
	matched := 0
	for _, row := range fixture.Cases {
		matched += len(row.Refusals)
		t.Run(fmt.Sprintf("%s_seq_%d", row.Actor, row.Kill.Seq), func(t *testing.T) {
			victim := uint64(row.Kill.Data.Victim.GUID)
			if row.Actor == "" || row.ActorGUID == 0 || victim == 0 || row.Kill.Seq == 0 || row.Kill.GameT < row.Started || len(row.Refusals) == 0 ||
				(row.Kill.Type != "kill" && row.Kill.Type != "party_kill") {
				t.Fatal("invalid native kill witness")
			}
			for _, refusal := range row.Refusals {
				if refusal.At < row.Kill.GameT || refusal.Target != row.Kill.Data.Victim.GUID || refusal.Outcome.OK == nil || *refusal.Outcome.OK || refusal.Outcome.Error.Code != "bad_targets" {
					t.Fatal("refusal lost its exact target, timestamp or native failure")
				}
			}
			b := killCacheBot(t)
			o := killCacheObject(victim)
			o.Entry = row.Kill.Data.Victim.Entry
			b.world.PutObjectForTest(o)
			packet := killCachePacket(uint64(row.ActorGUID), victim)
			b.clog.onPacket(smsgPartyKillLog, packet)
			b.handlePartyKillLog(packet)
			assertKillCacheDead(t, b, victim)
			if len(b.clog.evs) != 1 || b.clog.evs[0].Dst != victim || b.clog.evs[0].Kind != "kill" {
				t.Fatal("combat meter lost the exact native victim")
			}
		})
	}
	if matched != fixture.Summary.Matched {
		t.Fatal("native refusal count does not match the preserved cases")
	}
}

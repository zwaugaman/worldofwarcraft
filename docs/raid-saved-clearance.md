# Saved entrance-clearance verification

After a client reconnect, local kill history and corpses can be absent while
the entrance remains cleared in the saved raid instance. The read-only
`scripts/raid_saved_clearance.py` checks that persisted state for the normal
map-533 Anub'Rekhan fixture. It does not attribute new kills or treat absent
creature health as zero.

The existing realm owner can call:

```python
from raid_saved_clearance import verify_saved_clearance, audit_saved_clearance

report = verify_saved_clearance(raid, minimum_remaining_seconds=180)
# Persist the report before the runner decides what to do next.
replay = audit_saved_clearance(report["observations"], minimum_remaining_seconds=180)
```

`verify_saved_clearance` returns one structured dictionary. `passed` requires
all `actors_passed`, `bindings_passed`, `clock_passed`, `spawns_passed`,
`scan_passed` and `observation_passed` flags. Errors retain their area, code and
details. The report includes realm-qualified identities, `bound_instance`,
per-spawn remaining times, scan contradictions, source/query/process provenance
and replayable raw `observations`. The pure `audit_saved_clearance` labels its
result `source.kind=saved_snapshot`; it never establishes current clearance.

The check requires:

- All ten expected native character GUIDs, alive, out of combat and on map 533.
  Names select database rows, then GUIDs must match; realm identity comes from
  immutable routing and verified process/listener ownership.
- Exactly ten online character rows bound to the same positive instance ID,
  with character map and instance map 533, at normal difficulty 0. Missing,
  duplicate, mismatched or unknown bindings fail.
- Exactly these four static entrance spawns, with matching entries/map/entrance
  positions and respawn records for that bound instance:

| Spawn ID | Creature entry |
| --- | --- |
| 127838 | 15974 |
| 127855 | 15975 |
| 127856 | 15975 |
| 127869 | 15976 |

- A successful 140-yard native leader scan covering the 45-yard entrance
  region centered at `(3218.37, -3476.17, 287.077)`. A positive-health matching
  creature in that region contradicts clearance. Unknown health or position
  fails as unknown; observed zero health is recorded but cannot replace the
  saved respawn evidence. Matching species outside that region are other packs.
- A native `now()` sample after the scan, at or after all ten actor timestamps.
  Each saved respawn time must be **strictly greater than** that sample in game
  seconds plus `minimum_remaining_seconds`. An equal, expired, stale, missing
  or invalid time fails. The default horizon extension is zero. The argument
  must be a finite nonnegative number; bool, NaN and infinity are rejected
  before capture. No host wall time is substituted for game time.

The installed core's
[`Creature::LoadCreatureFromDB`](../server/azerothcore/src/server/game/Entities/Creature/Creature.cpp#L1755)
sets `DeathState::Dead` when a saved creature respawn time is present.
[`Map::LoadRespawnTimes`](../server/azerothcore/src/server/game/Maps/Map.cpp#L2578)
loads rows for the selected map and instance;
[`Map::ProcessRespawns`](../server/azerothcore/src/server/game/Maps/Map.cpp#L2796)
defers future queue entries using `GameTime::GetGameTime()`. The SDK's Lua
`now()` follows that world's simulation clock. This is why future saved times
and the exact instance binding supply evidence after local history is lost.
The source contract is documented evidence, not a claim that this utility
verifies the running executable against every installed source change.

Capture uses the existing `Raid` object's `name`, `directory`, `port` and
`ports["mysql"]`; it never calls `windows_lab.select_instance`. Both SELECTs
verify that the listener belongs to the recorded owned MySQL process. SQL
parameters are fixed IDs or validated native names/instance integers. The
hidden client receives SELECT text on stdin. Captures have a 45-second real-time
budget, preserve an earlier caller deadline, restore it on exit and reject
process-identity changes. Query failures stay in `observation_errors`.

These are separate sequential observations, not an atomic barrier. Select a
game-time margin covering the intended continuation and verify again after
movement, combat, reset or reconnect. Use the separate raid readiness check
for Lua task idleness, equipment, health/mana, group visibility and boss state.
This module does not alter actors, start controllers, write SQL or restore a
realm. The runner owns any next action.

The retained v9 proof in
`var/local/raid-improvements/v9-saved-clearance-proof.json` supplies real binding,
spawn and scan evidence. It recorded the earlier actor-clock watermark rather
than a post-scan timestamp. The private legacy replay preserves that gap as
unknown; it does not invent a later timestamp. The new capture records it.

Run the focused source-only tests with:

```powershell
python -m unittest discover -s scripts -p test_raid_saved_clearance.py -v
```

All runtime and SQL calls are mocked in these tests. Private replay and native
source excerpts/hashes are retained under
`var/local/workstreams/raid-readiness/saved-clearance/`.

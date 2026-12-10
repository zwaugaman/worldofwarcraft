# Cached unit observations

`units.observe(guid)` returns one cached creature or player, or nil for a missing,
non-unit or hidden-trigger object. `units.scan([dist = 30])` returns positioned
cached creatures within a straight-line 3D radius, ordered by distance and then
GUID. Players are available through `observe`, and are excluded from `scan`, as
they are from `units.nearby`. A finite distance at or below zero uses 30 yards.

These queries read the client cache. They perform no pathfinding, collision or
line-of-sight work, spell/faction/tooltip lookup, name request or actor action.
The existing rich `units.get`, `units.nearby` and `units.players` queries retain
their behavior.

```lua
local observations = units.scan(120)
if observations then
  for _, u in ipairs(observations) do
    log(u.guid, u.entry, u.health, u.distance)
  end
end
```

Each `UnitObservation` contains a decimal-string `guid`, `kind` (`creature` or
`player`), and these optional fields:

| Field | Cached observation |
| --- | --- |
| `entry`, `name`, `level` | Existing template entry, name and raw level; no lookup fills gaps. |
| `health`, `max_health` | Raw cached values. An explicit zero stays zero. |
| `unit_flags`, `dynamic_flags` | Raw update fields, when present. |
| `player_flags` | Raw player flags for a player, when present. |
| `target`, `target_observed` | Exact target GUID only when both raw words are cached. `target_observed=true` with nil target means an explicit zero pair (no target); false means missing or partial evidence. |
| `position` | Cached `{x,y,z}` estimate; ordinary client movement interpolation may apply. |
| `distance` | Straight-line 3D yards from the cached observer position. |

Absent raw fields remain nil (omitted in JSON). Sparse creates can omit zero
fields; this API does not turn an absent health field into zero, an alive state,
or any other inferred value. GUIDs remain strings to preserve all 64 bits.

`observe` can return a unit without a known position; its `position` and
`distance` will then be absent. Its distance is also absent when the observer's
position is unknown. `scan` returns nil when that observer position is unknown,
and an empty array when the position is known but no cached creature matches.
It excludes units without a usable position and units carrying the same
not-selectable hidden-trigger flag excluded by `units.nearby`.

The cache can be incomplete, stale or partially updated. A scan is not an atomic
world snapshot. Distance does not prove a route or the correct floor. These
records make no claims about hostility, attack or cast eligibility, readiness,
line of sight, reachability or controller ownership. Use richer queries or a
native action outcome when the decision needs those observations.

Use `me.position()` for your current client position estimate. The stored pose
returned by `units.observe(me.guid())` can remain older after local movement,
so observing yourself can produce a nonzero `distance`.

The motivating raid report observed a rich `units.nearby(120)` call reaching the
Lua execution watchdog while many scarabs were present. The source also shows
that rich queries can perform metadata and geometry work. This API isolates a
cache-only path; it does not establish the original timeout's CPU root cause or
promise a fixed execution time for an arbitrary cache size.

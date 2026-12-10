# Raid preparation, recovery and pacing

The aim is more time making useful raid progress, shorter preparation breaks
and fewer interruptions requiring manual repair. Clear speed includes recovery,
loot, travel and preparation as well as damage during a pull. A fast failed
pull followed by a long repair is not necessarily an improvement.

## Lessons from shared runs

- The retained Naxxramas records include a 48.22-second rest phase alongside an
  8.20-second buff phase in `var/local/naxxramas/20261207-003013/`. These are
  recorded phase durations, not proof of their individual causes. Inspection of
  the harness found serial actor starts, full-roster polling and serial cleanup.
  That administrative cost grows with the roster even when most actors finish
  promptly.
- Obsidian Sanctum's retained `iteration-delivery.json` distinguishes a native
  Vesperon kill from the subsequent trash wipe. The Naxxramas progression notes
  also retain three trash deaths after Faerlina's kill. A kill is a progression
  checkpoint; defensive coverage and a safe departure still need their own
  completion conditions.
- The MC iteration owner reported a battle-resurrection offer that the SDK tank
  did not accept after a startup callback was removed. Reconnecting a process
  does not by itself prove that its required capabilities and handlers are
  active. That consumer repair belongs to its owner; it is not a new global
  resurrection or movement exception.
- Late repair, buff and resource observations show why a failed request and a
  later observed effect must stay separate. Reobserve the requested state before
  deciding what remains necessary. A timeout does not authorize replaying a
  mutating request, and a clean shutdown does not establish successful gameplay.

The shared notes and original run records retain the encounter-specific details:
[workstreams](workstreams.md), [Naxxramas progression](naxxramas-progression.md),
`runfiles/obsidian-sanctum-80-root/iteration-delivery.json`, and
`var/local/workstreams/claims/mc-jev-iterations.json`. These records overlap and
include reported findings; they are not independent controlled experiments.

## Preparation scheduling

`raid_tactics.prepare_phase` now reuses `Raid.actor_workers()` for the complete
phase. Its existing pool allows at most ten concurrent actor callbacks, including
with forty actors. Starts, observations and independently owned cleanup use that
pool, with each batch drained before the next operation begins.

Polling follows observed unfinished tasks. A finished actor's reply is retained
while the remaining tasks run, then sampled again before phase completion.
Changed ownership, a failed task, changed speed, expired budgets or a regressed
completion state prevent success. Final readiness and pull checks still inspect
the actual player, buff, pet and encounter state.

The remote claim is recorded before a start can lose its reply. Cleanup includes
every dispatched actor, even when its local task ID was never acknowledged.
One stop failure does not prevent other stops. An interrupted cleanup dispatch
finishes stops that never entered a worker; an already submitted request is not
replayed. Original failures and individual cleanup outcomes remain separate.

The game-time ceiling, real-time watchdog and exact owner tokens retain their
roles. Progress determines when the phase advances; ceilings contain hangs.
The scheduler adds no boss-specific distance, item or spell exceptions.

The Python coordinator now shares the Go backend's phase-owned helper cache.
A successful start installs the unchanged ownership helper with its owner token
and source hash; subsequent samples send a short checked lookup. Cleanup always
includes the full helper, so a lost start reply or missing cache cannot remove
its ability to retire the token and stop only captured tasks. Missing/changed
caches fail explicitly; a foreign claim/cache is preserved. Driver replies,
readiness rules, polling, budgets and RPC mutation retry behavior stay the same.

## Measure the pauses

New `*-cleanup.json` receipts record an explicit phase outcome, the original
phase failure, separate cleanup errors, RPC counts and wall cost, skipped polls,
final rechecks and observed task completion timestamps. A successful cleanup can
accompany a failed phase. Completion timestamps include observation delay and
must not be described as native cast completion times.

New Python receipts also retain `scheduling.lua_request_code_bytes` by start,
sample and stop. The pacing report exposes these counts when available and
keeps historical/invalid counts unknown. They count UTF-8 Lua code prepared for
attempted evaluations, including requests whose preflight or transport fails;
they are not transmitted HTTP-byte counts or proof that a request executed.

Read either new or historical receipts with:

```powershell
python -X utf8 scripts/raid_pacing.py var/local/naxxramas/20261207-003013
python -X utf8 scripts/raid_pacing.py var/local/naxxramas/20261207-003013 --json
```

The report keeps unavailable historical outcomes and costs unknown, separates
game time from wall time, and does not sum potentially overlapping phases. The
last actor observed done is a useful investigation target, not a diagnosis.

Compare subsequent runs with their encounter, roster, simulation speed and
source revision. Address the largest measured delay first. Existing idempotent
buff and pet checks can reuse current readiness; their native postconditions
remain required. Changes to encounter tactics or timeout forecasts need their
own evidence instead of accumulating a special case after every failure.

## Offline scheduling comparison

A comparison against the captured previous implementation used emulated actor
RPCs, one actor requiring six observations and all others completing on the
first observation. Both versions started and cleaned up every actor.

| Actors | Previous RPCs | Revised RPCs | Reduction |
| --- | ---: | ---: | ---: |
| 10 | 80 | 44 | 45.0% |
| 40 | 320 | 164 | 48.8% |

The comparison uses a two-millisecond emulated transport cost and omits polling
delays in both versions. It measures harness overhead, not native clear time,
raid survival or encounter acceptance. Regression tests also exercise lost
replies, interrupted cleanup, changed ownership, task progress and joined
workers. Existing live processes retain their loaded controller; normal owned
adoption and a native run are needed to measure the viewing experience.

## Cached Python request comparison

Comparisons against commit `12974cf` use the actual production Python request
construction and current Lua driver sources with emulated replies. One actor
requires six observations; all other actors complete on the first observation.
All eight profiles retain their completed outcomes and 44/164 RPC counts.
Profiles use empty configs and one fixed owner token; real config sizes and
poll counts can change the proportions.

| Driver | Actors | Before code bytes | Cached code bytes | Reduction |
| --- | ---: | ---: | ---: | ---: |
| Build/buff/rest | 10 | 301,624 | 211,862 | 29.76% |
| Build/buff/rest | 40 | 1,155,124 | 842,792 | 27.04% |
| Pet preparation | 10 | 270,394 | 180,632 | 33.20% |
| Pet preparation | 40 | 1,030,204 | 717,872 | 30.32% |
| Entrance clearing | 10 | 193,714 | 103,952 | 46.34% |
| Entrance clearing | 40 | 723,484 | 411,152 | 43.17% |
| Consumables | 10 | 210,984 | 121,222 | 42.54% |
| Consumables | 40 | 792,564 | 480,232 | 39.41% |

The corresponding request-code fixture is captured by production Python and
executed in the real SDK Lua engine. It covers completion, a lost start reply,
partial builders, missing/changed/foreign caches, foreign claims and late starts.
Python-generated and Go-generated protocol calls also interoperate for the same
owner and helper source. This tests protocol compatibility, without handing a
running actor between controllers. Full driver evidence remains in samples.

`BenchmarkPythonCachedLuaSampling` measures just SDK Lua evaluation against one
owned fixture task, with no ticks, HTTP or realm. On this host, three single-CPU
100 ms samples had median times of 524,540 ns uncached and 69,993 ns cached;
allocations fell from 3,147 to 405 per sample. This is local evaluation cost,
not network latency, native cast timing or a measured faster raid clear.

```powershell
./var/local/tools/go/bin/go.exe test ./internal/raidphase -run '^TestProductionPythonCachedLua$' -v
./var/local/tools/go/bin/go.exe test ./internal/raidphase -run '^$' -bench '^BenchmarkPythonCachedLuaSampling$' -benchtime=100ms -count=3 -cpu=1
python -X utf8 -m unittest discover -s scripts -p 'test_raid_preparation_cache.py'
```

New controller invocations use the Python change. An already loaded controller
needs its owner's verified quiet checkpoint and replacement; the world remains
running. This work adopted no running actor or controller.

## Go migration and replay

`internal/raidphase` now provides the typed Go executor and `azphase replay`
compares its behavior with bounded control-protocol traces recorded by Python.
The live Python transport and ownership checks remain in place. Shared 10/40-
actor profiles retain the same RPC counts, while real Lua-engine tests exercise
the existing preparation claim and retirement helper. See
[Go preparation and trace replay](go-preparation.md) for commands, cancellation
contracts, unsupported historical evidence and the remaining adoption boundary.

The candidate Go Lua backend caches the unchanged preparation helper after a
successful owner-token start. Samples send short ownership/version checks;
cleanup retains the full helper for lost starts and missing caches. In real Lua
engine fixtures this cuts request code bytes by 45–48% across 10/40 actors with
the same 44/164 RPCs. The RPC adapter requires process/listener verifier callbacks,
refuses redirects and never automatically retries mutations. Default Python
routing stays in place; these checks do not establish native raid improvement.

`NewOwnedRPC` now supplies that verifier on Windows, using the exact recorded
creation FILETIME and executable plus native IPv4/IPv6 listener ownership.
The selected identity stays pinned across requests, preventing a replaced SDK
from being silently adopted. Permission/sharing retries apply only to reads
within the verification deadline. `azphase verify` checks an explicit endpoint
without RPC traffic; passing it does not authorize a controller handoff.

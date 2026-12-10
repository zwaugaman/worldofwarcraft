# AzerothCore compatibility — December 5, 2026

Checked the interfaces LEEROY uses across 376 AzerothCore commits since the last upstream LEEROY update:

| Revision | Commit |
|---|---|
| Last LEEROY update, November 5 at 08:00:57 UTC | [`e3d7b70`](https://github.com/pthm/leeroy/commit/e3d7b70c3e14e65fafc5fa02c6f8e7a8d8a46d90) |
| Last AzerothCore commit before that update | [`b704af4`](https://github.com/azerothcore/azerothcore-wotlk/commit/b704af465112832706b2c389b5cc9b9f5aad61cb) |
| Initial December 5 audit | [`efba19a`](https://github.com/azerothcore/azerothcore-wotlk/commit/efba19a23defff35ba21758ad8f43f63f9accc42) |
| Follow-up master checked, December 5 | [`76099d2`](https://github.com/azerothcore/azerothcore-wotlk/commit/76099d23b3b55e79ff9bb4c9c8d0301e9971ba2b) |

The baseline is a date boundary; LEEROY does not pin an AzerothCore revision. The
[upstream comparison](https://github.com/azerothcore/azerothcore-wotlk/compare/b704af465112832706b2c389b5cc9b9f5aad61cb...76099d23b3b55e79ff9bb4c9c8d0301e9971ba2b)
covers packet layouts, handlers, database migrations, authentication, server configuration, Docker, and navigation
data formats. The fixes live in LEEROY's SDK, so they survive replacing the gitignored AzerothCore checkout.

## Latest upstream follow-up

Four more commits landed after the initial audit. They change addon authentication validation, commentator chat
tags, friend notes/status replies and end-to-end tests. The stricter addon parser accepts the SDK's complete
four-byte zero-size header; a private test through its real payload builder confirms that mode. Chat framing is
unchanged, and the SDK has no typed friends/ignore interface consuming the social changes. No additional breaking
change was found for its implemented interfaces in this follow-up.

All five contract headers are byte-identical to the initial audit. The new isolated source checkout and full SDK
release check identify `76099d2` directly. Comparison patches, review notes and header hashes are retained under
`var/local/compatibility/latest-upstream/`; no running core was updated.

## Movement completion and transport keepalive candidate

`move.to` could finish a still-active prepared route as soon as it entered the endpoint projection allowance.
An old-source control reproduces a four-yard walk ending after 0.6 yard with 3.4 yards left, and a curved route
being cut short near its destination. Completion now waits for the prepared controller to stop, then applies
the existing horizontal gap below 3.5 yards and vertical gap at most 3 yards. The result retains the rounded
remaining 3D distance. The API descriptions agree with these bounds; projected arrival does not guarantee
sub-yard placement.

An independent joined worker now services idle heartbeats and pings while AI observations block. Heartbeats
keep their five-game-second cadence and pings keep their thirty-wall-second cadence. Serialized packet writes
complete the entire frame under one three-second wall deadline; write failures close and signal the stream.
Partial-write regressions preserve framing and cipher ordering. This does not cancel an arbitrary blocked AI
callback or establish the cause of a native EOF or delayed event.

The exact combined source gate passed 649 test events, including subtests, with zero failures and three existing
optional skips. All four pinned-core contracts, vet/build, the API generator check and separate Windows/Linux
builds passed. All 306 frozen inputs and five pinned headers stayed unchanged. SDK-011's original blocked-AI
failure, corrected cadence and write controls, and both old/fixed movement controls are retained separately.

The separately staged executable and exact hashes are in
[`movement-heartbeat/candidate-manifest.json`](../var/local/compatibility/movement-heartbeat/candidate-manifest.json).
Its source fingerprint is `56428fcd8ae6974ffe875f5fa5ce26e9672e48b9e63010b0a51e1043926ebd6a`.
The runtime owner's exact Windows candidate passed two ordinary four-yard legs (out and back), with zero
reported residual and stopped movement, plus all ten self GUID/health/max-health cache comparisons. This idle
acceptance was at 1x; encounter behavior remains under test. Cached self-object pose parity is not claimed.
The SDK workstream preserved existing v1/v2/v3 binaries and manifests, shared build selection and runtime
ownership. Recovery geometry timing, portal box-volume handling, event-history and cast-correlation follow-ups
remain outside this candidate. Native evidence is sealed in
[`movement-heartbeat/native-validation.json`](../var/local/compatibility/movement-heartbeat/native-validation.json).

## Boss movement capture audit

The later original boss-movement capture was checked independently against packet framing, clocks and
installed solid/liquid/navigation data. All 66 low explicit destinations match underlying MAP terrain
exactly; raw spline starts also descend. This is not explained by a pure SDK interpolation error. The
inspected native height functions are unchanged across the audit boundary, and native height/path selection
remains to be reproduced before assigning a cause or changing core behavior. The qualified evidence is in
[`boss-movement-20261206-072405/README.md`](../var/local/compatibility/boss-movement-20261206-072405/README.md).

## Running the compatibility check

From the repository root, on Windows or Linux:

```sh
python scripts/check_azerothcore_compatibility.py
```

The command reads the existing `server/azerothcore` checkout and runs the complete client and session suites,
SDK vet, and a standalone SDK build. It requires the server headers, so an absent or incomplete checkout fails
the check. Use `--source "/path/to/azerothcore"` for another checkout, `--go "/path/to/go"` for another Go executable,
or `--output "/path/to/report"` for another report directory. It also discovers the local portable Go toolchain.

The latest result is written atomically to `var/local/compatibility/check/report.json`, with the server revision,
header hashes, Go version and individual logs. Every run retains its own report and logs under `runs/<run-id>/`,
so repeated or concurrent checks cannot overwrite another run's evidence. `run_report` links the latest result
to its retained report; log paths are relative to the report containing them.

Reports also fingerprint the actual SDK Go/Lua sources, module files and embedded JSON/HTML assets, including
uncommitted files, plus the optional Deadmines and duo controller sources executed by the SDK regression suite.
The checker rechecks these hashes and the five server headers after every step; changes
make the result fail with the affected paths so it can be rerun against stable inputs.

The checks now cover 331 distinct opcodes, 57 update-field definitions plus the
visible-item stride, five combat-rating indices, 188 spell-cast results, 88 inventory errors and 34 short spell-error names. Go declarations
are parsed through the Go AST, including multiline declarations and decimal values. Missing names and unsupported
enum changes produce failures. The checker clears inherited `GOFLAGS`, runs Go's JSON test stream, and requires
both suites and all four source-contract tests to complete successfully. A zero exit status with filtered-out
tests or a skipped source contract fails verification. The report includes the observed pass/skip counts.

The `AzerothCore compatibility` workflow runs these checks on Windows and Linux against both the audited
`76099d2` revision and upstream `master`. It runs for relevant pushes, pull requests and manual dispatches,
and retains reports and logs for 14 days. It also tests training prerequisite logic and DBC validation and compiles the repair tool
without a database or game assets. The server checkout contains only the five required headers.

The full native Windows check passed without test exclusions, including `TestLoginDeathOnce`, whose cleanup is
now fixed in the current workspace. Tests of the command cover missing source, failed tests, failed builds,
timeouts, paths containing spaces, inherited test filters, absent contract execution, skipped contracts, inputs
changing during a check (including the external controller), retained run evidence and overlapping runs.
All 14 command tests pass.
Deliberately changing an opcode, update-field offset, spell-error code or
inventory-error code in isolated header copies makes the corresponding contract check fail. An explicitly
requested source that is absent also fails. This verification used source copies; the live server was not changed.

The check also passed against a fresh sparse checkout of `efba19a`, with an inherited `GOFLAGS=-run=^$` deliberately
set to reproduce the former false-pass condition. It recorded 140 passing client tests and 315 passing session
tests (two existing optional skips), including all source contracts, followed by successful SDK vet and build.

## Training compatibility

Raid testing exposed missing high-rank heals on existing level-80 scenario characters. AzerothCore learns starter
spells such as Holy Light 635 and Healing Touch 5185 through default class skills; those spells need not appear in
`character_spell`. The kit builder previously started its trainer search from explicit kit spells alone, then
added class-quest rewards and learn effects after the search had finished.

The shared training calculation now seeds eligible implicit starters and class-quest spells, then expands trainer
prerequisites and learn effects together until no more spells can be learned. It retains level, class, race,
skill and riding restrictions, including AzerothCore's `SkillRaceClassInfo` eligibility. Missing or truncated DBC
assets fail clearly. Empty tables and unexpected field counts also fail: these readers require the 3.3.5 layouts
of SkillLineAbility (14 fields), SkillRaceClassInfo (8) and Spell (234), rather than interpreting a shifted layout.
New kits and the training-only repair use the same calculation.

Read-only world-data regressions verify Holy Light 48782, Healing Touch 48378 and Greater Heal 48063 at level 80,
while level-1 characters cannot receive higher ranks. Warrior quest abilities are included. Current Wrath data
uses rankless, percentage-based Sunder Armor 7386; obsolete 47467 is absent from its trainer/rank chain and is
deliberately excluded.

`cmd/aztrain` provides a JSON preview by default and an explicit `--apply` mode for an entirely offline named
roster. It adds only missing spells and necessary skills, in one transaction at each character's current level.
It preserves inventory, talents and progression; existing weapon-skill progress is retained. The isolated database
test verifies preview, online refusal, rollback on an injected write failure, the missing healing ranks and
idempotent reapplication. The repair's 30-second context now reaches every database read as well as its writes.
A read-only cancellation regression that previously returned success after two seconds now stops at its 50 ms
query deadline. See [training-only repair commands](local-scenarios.md#repairing-training-without-replacing-a-kit).

The raid workstream subsequently applied the verified candidate to both saved offline ten-character rosters.
Each received 656 missing spell rows. Its independent before/after audit confirmed preservation of character
state, inventory/items, quests, talents, pets, reputation and existing non-riding skill progress. Repeated previews
were empty, and both worldserver PIDs remained unchanged. No live application was performed by this workstream.

## Friendly cast compatibility

A focused live reproduction showed `spells.cast(635, friend)` succeeding while facing away, but `act.cast` failing
before its first spell attempt because it always called `move.face`. The helper now turns when readiness or the
server reports `unit_not_infront`; friendly heals and buffs can proceed without that extra precondition. A server
facing refusal still permits one bounded correction and retry, under the existing movement lease and deadline.

Regression cases cover a friendly heal behind the caster, required facing, a failed required turn, and repeated
server facing refusals. The existing idle-route facing fix and its arrival/stop regressions also pass; that source
fix was newer than the in-use scenario executable. The raid workstream's subsequent native retest passed in both
realms: six turn/face actions per paladin, highest known Holy Light 48782 rank 13, and a one-attempt helper heal
with the friendly target behind the caster. The next 45-game-second dual combat run had no `not_facing` failures.

After the helper correction, the fresh-upstream check passed again with 140 client and 318 session tests,
two existing optional skips, all source contracts, SDK vet and standalone build. The complete loadout suite,
including the isolated repair test, passed, and the repair command also cross-built for Linux.

## Raid status timeout investigation

One restore failed while collecting read-only scenario status. Its query requested `talents.list().points`, which
still constructs every talent tree and spell description before returning the count. Later isolated queries
succeeded; the original timeout is not independently attributed to one function.

`talents.points()` now returns the observed player field directly, without loading talent or spell metadata.
It returns zero before player data arrives, matching the existing count behavior. A regression verifies changing
71/70/0 observations while the talent caches remain unloaded. `talents.list()` retains its full tree data for
talent selection. Existing running clients can use `talents.points and talents.points() or talents.list().points`
until their next owned reconnect with an updated SDK. Scenario status retry/staging behavior belongs to the raid
workstream; active candidates and running encounters are left alone.

The final native follow-up used normal staged build `20261205-210211-300edec13bb2` in both realms.
`talents.points()` returned 71 for all 20 characters. The next 45-game-second dual combat run passed damage
isolation, simultaneous-combat and both automatic restore checks, with no cleanup or report errors. All 20
characters were healthy and restaged, both bosses were fresh, and the original worldserver PIDs were unchanged.
Both simple scripted raids wiped; no boss kill was recorded.

The retained local evidence is `var/local/concurrency/20261205-210325-e2d0e57d/report.json` and
`var/local/raid-followup/20261205-202051/{summary,final-readiness,training-repair-audit}.json`.

## Tank and ranged stat observability

`me.stats()` now exposes observed defense skill-95 components and raw defense rating, block chance/value/rating,
melee/ranged/spell hit ratings, and ranged auto-attack damage, interval, sheet DPS and crit percentage. Each added
metric includes its native field or arithmetic in `sources`. Missing field words remain absent with an `unknown`
reason; an explicitly transmitted zero remains a known zero. Non-finite or inconsistent ranged damage is rejected,
and a zero attack interval never produces a DPS estimate.

Defense skill bonuses are signed 16-bit halves of the skill bonus word. `defense_skill_with_bonuses` adds these to
the base skill and clamps at zero, excluding the separate level/class-dependent defense-rating conversion.
`effective_defense_skill` and total hit percentages remain explicitly unknown. These values make no boss-specific
cap or critical-immunity claim. Existing attack-power fields are documented as replicated base values.

The six new field offsets and five rating indices are compared with `UpdateFields.h` and `Unit.h` in the required
source contracts. Regression cases cover signed bonuses, the last skill slot, missing versus zero words, Lua/JSON
serialization, invalid ranged inputs and preservation of existing melee/scaling behavior. The detailed combat
audit is built for `me.stats()` only; spell tooltip scaling retains the lighter existing path.

## Talent allocation after trained ability upgrades

Raid preparation found an allocated Devastate talent disappearing from `talents.list()` after training Devastate
rank 5. The spellbook correctly contained 47498 instead of the talent's original 20243, while the allocated point
was still saved. Talent rank observation now prefers `SMSG_TALENTS_INFO`, whose active-spec talent IDs and ranks
are independent of the visible spellbook. The packet is cached by the world client even before session hooks exist.

`talents.list().rank_source` identifies `server_talent_info` or the pre-snapshot `known_spellbook` fallback.
The native cache replaces allocations on spec changes/respec, ignores pet or malformed packets, returns independent
snapshots and resets on a new character login. The regression verifies allocated Devastate with only its upgraded
spell known, active/alternate specs, respec, truncation and preservation of spellbook state.

## Signed and special cast-time metadata

Auto Shot's DBC base cast time is signed `-1000000`; interpreting it as `uint32` exposed 4293967296 milliseconds
and inflated request timeouts. `cast_ms` now uses the nonnegative base duration, matching the signed clamp in
`SpellInfo::CalcCastTime`. `cast_time_raw_ms` retains the original signed entry and `cast_time_special` marks a
negative base value. These fields do not infer an instant, queued or auto-repeat mode; existing behavior flags
remain unchanged. The real-data regression verifies Auto Shot's raw value, a five-second base request timeout,
unchanged auto-repeat classification and Fireball's ordinary 1500 ms base cast.

An independent synthetic DBC regression also checks signed boundaries without game assets, with auto-repeat flags
varied separately. The read-only `scripts/probe_cast_metadata.py` checks the public spell fields against the exact
running executable and listener identity. It rejects an expected-executable mismatch before querying and leaves
actors/runtime alone. The separate `azworld spell` response now uses the same normalized/raw/special representation
while preserving the signed database column.

## Portal recovery destination readiness

The Deadmines exercise reproduced a far-transfer race: clearing the object cache left cached ghost health at 1,
while a missing self object made the ghost query return false. Recovery could therefore observe "alive" before
destination self/items arrived, then fail rest as moving or publish stale health and empty gear.

The recovery workstream added a bounded read-only destination ticket. Portal recovery now requires a completed
self/item values update after the expected transfer, the destination map, observed referenced inventory, in-world
protocol phase and settled movement. It accepts an actually naked character or legitimate 1 HP, honors the shared
deadline/cancellation, and prevents spirit fallback from turning an alive-but-unready result into success.
No character commands or saved state were changed by the fix or its scoped tests.

## First combined candidate verification

The combined SDK passed 168 client tests and 372 session tests, with three optional skips, all four source
contracts, SDK vet and standalone build. Windows and Linux candidates were built from the unchanged verified
source. The final portal source matches the recovery owner's delivered hash. The retained report and candidate
manifest are under `var/local/compatibility/combat-stats/`; the native raid and Deadmines workstreams own adoption
and controlled retesting.

The raid independently confirmed the exact Windows candidate natively: its active-spec talent snapshot reports
71 spent points and Devastate rank 1, Auto Shot exposes the normalized/raw/special cast-time fields, and observed
combat stats carry their sources and unknowns. The reported defense value 519 is a rating; effective defense skill
is not inferred. Evidence is retained in `var/local/raid-improvements/verified-sdk-native.json`.

## Friendly range and bounded cast correction

The raid's focused Holy Shock reproduction confirmed another helper mismatch: a friendly target 31.79 yards away
was within the spell's 40-yard friendly range, but the SDK used its 20-yard hostile range. With approach enabled,
the helper failed at zero attempts with `move_limit`; a direct native cast succeeded.

Spell metadata now retains both DBC maxima, and `spells.check` selects the shared/hostile/non-hostile branch using
observed group or faction-template evidence, following `Unit::GetSpellMaxRangeForTarget`. `range_variant` and
`range_source` describe that selection. Missing relationship evidence stays unknown, and dynamic reaction/range
modifiers remain outside the nominal estimate. Shared ranges need no relationship or faction metadata lookup.

The next casting helper tries a usable cast before advisory range can force movement. Explicit approach permits
one bounded correction after a native range/LOS refusal, under the existing deadline and movement lease. Required
facing is preserved; no competing movement owner is stopped. This change is verified in the separate v2 candidate;
the v1 executable and manifest remain unchanged.

## Auto-repeat target correlation

The packet audit separates the raid's pending waits from a reproduced false-success bug. Two original count-zero
shots completed their matching requests, and all twelve observed shots preceded the old Crypt Guard's death;
no later shot/start/refusal packet was present in that attempt. AzerothCore ignores a duplicate activation of the
same installed auto-repeat spell even when a different target is requested. That behavior is consistent with the
later waits, but the saved trace does not establish their exact outgoing request targets or executable hash.
Controllers must cancel the old auto-repeat before intentionally activating it on another target, and a pending
wait remains pending rather than proving that shooting failed.

Separately, the SDK discarded parsed hit GUIDs and could acknowledge a new-target request using an old-target
count-zero shot. Cast events now retain authoritative `hit_targets`, and the unit-targeted repeat matcher requires
the requested unit among packet hits or misses. An unrelated hit cannot hide the requested target's miss; packets
without matching target evidence leave the request pending. Regular count correlation and native refusals retain
their existing behavior. Packet-to-event, registered-request, mixed hit/miss and GUID-precision regressions pass.
The reproduction, source fingerprints and original native timeline are retained under
`var/local/workstreams/autorepeat-request-audit/`; this correction belongs to the separate v2 candidate.

## Second candidate verification

The frozen v2 source passed 168 client tests and 419 session tests, with three optional skips, all four
AzerothCore contracts, SDK vet/build and API-generator tests. Separate Windows and Linux binaries were built
from those unchanged inputs. The report, 274-input source fingerprint, preserved source snapshot and candidate
manifest are under `var/local/compatibility/friendly-range/`. Native adoption and retesting belong to the runtime
owners; a source/build pass does not claim a live spell outcome.

The raid owner then adopted the exact Windows candidate (`ec31d685…69390998`) and repeated Holy Shock at
31.66 yards. `spells.check` selected the 40-yard friendly branch from observed group membership, and `act.cast`
succeeded in one attempt with no corrections or position change. The native evidence is
`var/local/raid-improvements/holy-shock-friendly-range-v2.json`. The distinct auto-repeat target-correlation
correction has source/packet regressions; this friendly-heal probe does not verify it natively.

The raid-b owner subsequently recorded four Auto Shot requests across boss/guard targets on the exact v2
candidate. Each completed request has a matching authoritative hit GUID in its native cast event. One initial
wait timed out before the same pending request later succeeded. This verifies ordinary retarget behavior and
pending-wait handling; the adversarial old-target rejection remains covered by the isolated packet regression.
Evidence is `var/local/raid-iterations/continue-20261205-234708/auto-shot-audit-final.json`.

The first v2 run remains retained as failed: its Deadmines controller inputs changed during testing and a route
test assumed its first query would enter the fake navigator before a ten-millisecond deadline. A private overlay
reproduced the same failure by expiring that budget before entry. The fixture now explicitly covers both pre-entry
expiry and a backend deadline error, followed by healthy cache recovery. Production routing was unchanged, and
the existing real cancellation and 0.1x/10x wall-budget tests also pass.

## Fixes

### Cache-only unit observation

The long raid exercise reported rich nearby-unit queries reaching the Lua watchdog as scarabs accumulated.
Source review confirms that `units.nearby` eagerly builds rich records and annotates geometry; even `units.get`
performs a reach observation. Its LoS work precedes the shared route-budget check. This establishes eager work
in the query path, without assigning a CPU root cause to the native timeout.

The separate observation API adds `units.observe(guid)` and `units.scan(dist)` for cached identity, raw update
fields, estimated position and straight-line distance. It performs no geometry, metadata lookup, demand name
request or actor action. Missing fields remain absent; exact target GUIDs require both observed words, with
`target_observed` distinguishing explicit no-target from incomplete evidence. A scan with unknown observer
position returns nil rather than claiming an empty result. Existing rich queries retain their behavior.
See [Cached unit observations](unit-observation.md) for the field contract and examples.

The new regressions exercise real Lua, including GUID precision, sparse/zero fields, unknown poses, 3D radius
filtering, deterministic ties and a 256-unit scan isolated from geometry, metadata and network actions.

The immutable v3 release passed 168 client and 446 session tests, with three optional skips, all four contracts,
SDK vet/build and API-generator checks. Both Windows and Linux candidates were built from unchanged verified
inputs. The source fingerprint, frozen module/controllers and candidate manifest are under
`var/local/compatibility/unit-observation/`. It includes the duo fixture rather than skipping its repository
regression. Existing v1/v2 binaries are unchanged.

The run owners then verified the exact v3 Windows executable natively in both default raid and Deadmines
sessions. Three ten-actor raid batches took 39.5, 27.2 and 32.4 wall milliseconds, with matching self GUID/health
fields and nonempty, distance-sorted creature scans. The five Deadmines actor probes took 9.6–20.1 wall
milliseconds each, preserved missing player flags and returned known empty scans at the cleared entrance.
These are separate observations, not a controlled performance comparison or evidence of a latency root cause.

The raid data also demonstrates the cache contract: the stored self pose differed from `me.position()` by up
to 2.81 yards after local movement. In the stationary Deadmines samples each coordinate differed by less than
0.05 yard from the rounded typed pose. Use `me.position()` for the current client position estimate; cached
unit observations do not establish complete pose parity. Preserved receipts and validation are in
`var/local/compatibility/unit-observation/native-verification.json` and its `native-evidence/` directory.

Two scheduler-sensitive fixtures were corrected without changing runtime clock or cooldown behavior. Movement
queries are checked against their own time brackets, and packet timestamps use one captured instant. Cooldown
assertions account for observed elapsed game time while retaining exact sentinel checks and the original maximum
duration. Controlled pauses reproduce the old failures; the corrected fixtures pass those pauses and still reject
deliberate wrong-clock, timestamp and duration mutations. All failed broad runs and private overlays are retained.

### Native confirmation-delay investigation

Separate prepared-raid calls still produced terminal request timeouts followed by late native cast outcomes. The
18-call audit shows that strict sequence matching correctly prevented an old outcome acknowledging a retry.
Isolated warm calls can remain prompt, so this does not establish a universal transport delay or a v2 regression.
Event timestamps mark SDK bus emission, not server execution or wire arrival. Original failures, later observed
effects and the investigation limits are retained under `var/local/workstreams/buff-latency-audit/`.

Available host memory was measured as low as 26 MiB during follow-up. That is a recorded confounder, not a proven
cause. V3 packaging used one worker and a 128 MiB Go soft memory limit, then released all verification workers.
This release makes no claim to resolve the separate confirmation-delay or unresponsive-VM observations, and
does not increase timeouts or relabel late effects as acknowledgments.

### Event-history startup audit

The separate SDK-012 startup-history audit applies to the verified V3 bus source. Its loader decodes payloads
before excluding sequence-zero records and bounds retained history by event count. It also ignores scanner errors
before reopening for append; an overlong line can leave a prefix-only sequence maximum. A private proof scope now
covers that path, a smaller-record control and a valid final record without a newline. This remains a source
finding until the controlled Go fixtures run. No native archive contents were scanned,
and archive file sizes do not establish overlong lines, heap cost or a native failure cause. Source/metadata and
the scope acknowledgment are under `var/local/compatibility/event-history-audit/` and
`var/local/workstreams/coordination/sdk-012-scope-ack.json`.

### Upstream packet corrections

| Upstream change | LEEROY correction |
|---|---|
| [Resurrection request layout, #28638](https://github.com/azerothcore/azerothcore-wotlk/pull/28638) | Read the sickness byte immediately after the name's single NUL, independently of the following reclaim-timer byte. Validate the declared name length before accepting the offer. Previously a normal player resurrection with a reclaim timer appeared to cause sickness. |
| [Party aura flags, #28637](https://github.com/azerothcore/azerothcore-wotlk/pull/28637) | Apply actual flags in incremental party updates, including changes to an existing aura. Harmful auras are recognized immediately. Retain the full-refresh fallback for older servers' placeholder flag `1`. |
| [SpellHistory cooldown migration, #28578](https://github.com/azerothcore/azerothcore-wotlk/pull/28578) | Restore the spell and category timers independently at login, using the transmitted category for on-hold cooldowns too. A spell with 120 seconds remaining and a category with 30 seconds remaining now blocks its category siblings for 30 seconds. |
| [32-bit item destruction count, #28635](https://github.com/azerothcore/azerothcore-wotlk/pull/28635) | Send the complete little-endian `uint32` count instead of clamping partial stacks to 255. Zero continues to mean the whole stack. |

Regression coverage is in `azsdk/session/events_test.go`, `group_chat_test.go`, `cooldown_test.go`, and `items_test.go`.
Restoring the four previous behaviors through a temporary Go source overlay makes all four regression groups fail;
the corrected implementations pass. No AzerothCore sources or historical SQL files were changed for these fixes.

## Other interface changes checked

- The cooldown migration renames persisted category columns, adds category expiry times, and removes `needSend`.
  LEEROY's SQL does not reference those columns. The added temporary-pet autocast table also requires no SQL change.
- Trade update sequence values changed, while field widths and the offered-item layout stayed the same.
  LEEROY already skips the sequence fields, and the server's accept handler still accepts its existing payload.
- Environmental damage swaps the absorbed/resisted tail fields. LEEROY consumes only victim, type, and amount;
  its layout comment is corrected. Dispel flags and quest item-drop quantities now carry real values without moving
  subsequent fields.
- Item-read failures, calendar complaints, world-teleport requests, auction result extensions, and LFG packet fixes
  do not change the fields used by existing SDK features. Cyclic movement still uses an advertised point count that
  the spline decoder reads; the new synchronization opcode does not change that packet's layout.
- Authentication opcodes and update-field offsets did not change. The map, vmap, mmap, and vendored Detour formats
  did not change in this range. The Warden and player-save settings used by `server/override.yml` remain valid;
  Docker's database-image setting is an optional override with the existing MySQL default.

## Verification

Using Go 1.27.4 on Windows:

- Passed: the four regression groups, existing cooldown and Hearthstone-login tests, and the complete client and
  session suites, including the corrected `TestLoginDeathOnce` cleanup.
- Passed: SDK `go vet ./...` and standalone `GOWORK=off go build ./...`.
- Passed: native tests for `world`, `gamelog`, and `internal/bench/{account,config,diagnostics}`. Tests that need an
  unavailable live database or optional game assets retain their existing skips.
- Passed: Linux cross-build of both modules and Linux-targeted root `go vet`, with `CGO_ENABLED=0`. The complete
  benchmark harness uses Unix process and filesystem APIs and cannot run natively on Windows.
- The broader SDK run passed its session package, but Windows Application Control blocked the pathfinding test
  executable, and the script workspace test could not create a symlink without the required Windows privilege.

Local logs and regression overlays are under `var/local/compatibility/`. A local, gitignored `var/go.mod` keeps the
downloaded toolchains and validation copies out of the root module's `./...` package discovery.

## Additional compatibility checks

A broader second pass found and fixed two more mismatches:

| Issue | Correction |
|---|---|
| Generated starting kits still queried `creature.id`, although the installed database uses `id1`. Both warrior and hunter generation failed with MySQL error 1054; the hunter-pet query also retained the obsolete field. | Use the existing normalized `wowbench.creature_spawn` table in all three queries in `internal/bench/loadout/kitgen.go`. This keeps the generator independent of the raw creature schema's column name. |
| The exported SDK constant `SmsgQuestupdateComplete` was `0x01A8`, while AzerothCore defines `SMSG_QUESTUPDATE_COMPLETE` as `0x0198`. | Correct the public constant. Downstream code using it can now identify the correct packet. The SDK's internal quest handling did not use this constant. |

Verification for this pass:

- `TestGenKitWorldSchema` failed for both classes before the SQL correction and passed afterward against the actual
  `id1` database. It checks generated gear and bags, plus a hunter's pet, using read-only queries. It does not apply
  the kit or change any character.
- `TestAzerothCoreOpcodeValues` detected the incorrect opcode before the correction. The full client suite then
  passed, including comparison of 294 distinct named opcode constants against AzerothCore's `Opcodes.h`. This test
  skips when the optional server checkout is absent.
- A separate comparison of 48 literal SDK field offsets against `UpdateFields.h` found no mismatches.
- World-query tests passed with the local database available. SDK vet and vet for `loadout` and `world` passed.

The upstream head remains `2700ef3`; no newer commits appeared between the two passes. The second pass also traced
the updated trainer, trade, teleport, vehicle, cooldown and transport handlers without finding another confirmed
breaking change. Second-pass logs are in `var/local/compatibility/second-pass/`.

## Vehicle and SQL follow-up

The third pass confirmed another client mismatch: `VehicleGUID()` and `IsOnVehicle()` only considered charm and
control GUIDs. AzerothCore gives ordinary passengers transport state without granting control of the vehicle, so
these helpers could report no vehicle while the character occupied a passenger seat.

The client now preserves the vehicle entry from `UPDATEFLAG_VEHICLE`, handles `SMSG_PLAYER_VEHICLE_DATA` announcements
and their zero-entry removal, and carries that metadata through object snapshots. Vehicle detection also checks
the reported transport against this metadata. Boats remain ordinary transports. This includes the announcements
added for player vehicles after map transfers in
[AzerothCore #28590](https://github.com/azerothcore/azerothcore-wotlk/pull/28590).

Packet and state regressions in `azsdk/client/vehicle_test.go` cover creature and player passenger seats, boat
classification, disembarking, vehicle-kit removal, truncated announcements, and movement-block alignment.
The client suite and SDK vet passed, as did the session suite with the previously noted Windows cleanup test
excluded. The Linux cross-build of the SDK and affected root libraries also passed.

The database audit also prepared 58 complete SQL statements against the installed world, character, auth and
derived schemas. All were accepted; none of the prepared statements were executed. This checks schema and SQL
compatibility without modifying character data. Twenty incomplete SQL fragments or UI example strings were
excluded from that count. No additional schema mismatch was confirmed. The upstream head remains `2700ef3`.

Third-pass logs and the SQL preparation report are under `var/local/compatibility/third-pass/`.

## Movement and session follow-up

The fourth pass traced complete movement exchanges and fixed these additional mismatches:

| Issue | Correction |
|---|---|
| The SDK never sent `CMSG_MOVE_SPLINE_DONE`. AzerothCore consumes this acknowledgment at taxi map boundaries and when finishing vehicle entry or exit. Its root relay after a transport change also depends on this exchange, including [#28661](https://github.com/azerothcore/azerothcore-wotlk/pull/28661). | Send the packed mover GUID, complete MovementInfo, then the server's spline ID after the advertised duration. Use the shared game clock. Require taxi state for ordinary flying paths; exclude unrelated units, cyclic paths and frozen paths. Cancel superseded completions and send each completion once. |
| Self `SMSG_MONSTER_MOVE_TRANSPORT` packets did not update the client's passenger state. Vehicle recognition alone could therefore miss an actual boarding exchange, and passenger coordinates only followed transports supported by a timetable callback. | Record the transport GUID, signed seat, local position and facing from the boarding spline. Transform those offsets using the callback or the cached vehicle pose. Clear passenger state on the exit spline and acknowledge both transitions. |
| Near and far teleports retained a previous self spline. A subsequent `Position()` call could replace the destination with coordinates from the old path. | Clear self movement and pending completion acknowledgments when a teleport applies. |
| A truncated direct near-teleport packet changed the session phase before its MovementInfo was validated, leaving the client in `near_teleport`. | Validate the counter and complete MovementInfo before changing phase. Truncated spline paths also cannot arm completion acknowledgments. |

`azsdk/client/movement_sequence_test.go` checks acknowledgment timing and field order, duplicate suppression,
replacement paths, stops, empty paths, teleports, logout, rotated vehicle coordinates, transport callback fallback,
boarding and exit, and truncated packets. A timer test exercises automatic packet emission. Restoring the previous
world-client implementation through a temporary overlay makes the taxi, boarding and teleport regression groups
fail; the corrected implementation passes.

Verification passed for the full client suite, the session suite with the previously documented
`TestLoginDeathOnce` Windows cleanup failure excluded, SDK vet, a standalone Linux SDK cross-build, and Linux
cross-builds of the benchmark libraries, world and gamelog packages. Native world, account, config and diagnostics
tests also passed. The opcode contract test now compares 295 distinct definitions with AzerothCore, including the
new completion opcode.

These are source and packet-sequence checks; no live taxi journey or vehicle encounter was run for this pass.
Fourth-pass logs and the regression overlay are under `var/local/compatibility/fourth-pass/`.

## Pet and remaining interface follow-up

The fifth pass found an existing pet-control mismatch. `Player::PetSpellInitialize` only includes a separate spell
list for permanent pets. Temporary pets still receive their abilities through the action bar. LEEROY discarded
bar abilities absent from the separate list, so a temporary water elemental's Waterbolt and Freeze were missing
from `pet.info`, and `pet.cast`, `pet.cast_at` and `pet.autocast` could reject them as unknown.

`azsdk/session/pet.go` now merges nonempty spell buttons into the known abilities, including cast-only buttons
marked `ACT_PASSIVE`. The bar supplies the current autocast state. Commands, reactions and blank slots remain
excluded, duplicate buttons produce one ability, and a new pet or removal replaces the previous bar.

Both packet regression groups in `azsdk/session/pet_spells_test.go` failed before the change and passed afterward.
The complete client suite and session suite passed, with the previously documented `TestLoginDeathOnce` Windows
cleanup test excluded. SDK vet, a standalone Linux SDK cross-build, and a Linux cross-build of the entire root
module also passed.

The audit compared all 188 generated spell-cast results, 34 short spell-error names and 88 inventory-error codes
with the server definitions. They matched; duplicate inventory enum names retain the SDK's existing canonical
name. Source review of the loot-roll, guild-bank, petition, trade and trainer layouts found no further mismatch.

Upstream advanced by one commit to `efba19a` at 19:25:58 UTC on December 5. Its
[Dire Maul encounter and tribute-loot fix, #28683](https://github.com/azerothcore/azerothcore-wotlk/pull/28683)
requires no LEEROY packet or database-schema change. Fifth-pass logs, the original pet parser and the enum audit
are under `var/local/compatibility/fifth-pass/`.

## Authentication and protocol follow-up

The sixth pass found a realm-list parsing mismatch. AzerothCore's `AuthSession::HandleRealmList` appends five
version bytes (major, minor, patch and a 16-bit build) to each realm with `REALM_FLAG_SPECIFYBUILD`. LEEROY skipped
the flag and those bytes, so the next realm's name and address were corrupted. The server uses this flag for
realms with a different client build, and it can also be configured on an otherwise compatible realm.

`azsdk/client/auth.go` now consumes that optional version block before reading another entry and checks the
complete list header, entries and footer. Truncated lists return errors instead of partially decoded realms.
`auth_realm_test.go` exercises the request and reply over an in-memory connection, including ordinary entries,
mixed flag combinations, multiple realms, an empty list and truncation. Both regression groups failed before
the correction and passed afterward.

The opcode contract test also maps the SDK's abbreviated names to their canonical server names and includes
single-line constant declarations. It now checks 330 distinct named opcodes, and new unmapped names fail the
check. All definitions matched. Combat-log and threat packet layouts, inventory splitting's 32-bit count,
talent spell snapshots, and logout replies also matched the server interfaces checked in this pass.

The client and session suites passed, excluding the previously documented `TestLoginDeathOnce` Windows cleanup
failure, and SDK vet passed. Standalone SDK and complete root-module Linux cross-builds also passed. Upstream
remains `efba19a`. Sixth-pass evidence is under `var/local/compatibility/sixth-pass/`.

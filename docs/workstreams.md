# Workstreams and shared lessons

This note connects the local leveling evidence with the other chats working in
this checkout. Chat findings below were reviewed on 2026-12-05; reports from a
different chat are identified as reported results, not as new tests by this one.

| Chat | Active scope and evidence |
| --- | --- |
| Leveling \| Duo combat & progression | Both original actors are20, healthy and normally saved in Goldshire at1x; relevant class ranks and earned talents5/5/1 are verified, with no unspent points. The final matching-source Westfall sample covers323 engagements with every recorded target dead and both actors surviving; no deaths were recorded in those state samples. Earlier Redridge wipes, raw native refusals and the late drink-use timeout remain preserved.191 Python,45 combat Lua,39 material Lua,24 talent Lua and20 durable Go/Lua subcases pass (overlapping coverage). Final native/save proof: `var/local/duo-leveling/level20-checkpoint.json`; audit: `var/local/duo-leveling/level20-final-route-audit.json`; current status: `var/local/duo-leveling/level20-continuation-state.json`. Headless clients remain idle in town; shared services and foreign actors were preserved. Read-only Anub V23 audit remains at `var/local/anub-followthrough/delivery.json`; no raid gameplay ownership adopted. |
| Raids \| Anub'Rekhan setup & tactics | Separate raid rosters and the `Garwin` leveling scenario. Plans and ownership are under each realm's `scenarios/`. A later reported 60-second tactical pull kept 10/10 alive and dealt 439,079 total damage, including 212,719 to the boss; no boss kill. Evidence: `var/local/raid-attempts/20261205-214142/report.json`. Preparation and tactics changed together, so individual causes are not isolated. |
| Runtime \| Concurrent worlds & request deadlines | Named realms, readiness deadlines, exact process identity, independent cleanup and shared port allocation. Reported verification: `var/local/instance-checks/hardening-20261205-201502/delivery.json`. |
| SDK \| AzerothCore compatibility | Server compatibility, cast readiness, spell ranks and native retests. The chat reported successful turn/heal checks in both raid realms; its status-timeout investigation is active. |
| Runtime \| Simulation speed controls | [Speed controls for every local chat](simulation-speed.md), shared game-clock semantics, slow/fast native tests and immutable Windows tool builds. Per-action game budgets and wall watchdogs serve different purposes. |
| Viewer \| Command center & game assets | Viewer, capture-job state, cancellation and file freshness. Capture-control changes and tests are active in `cmd/azview/`. |
| Client \| Join bots & screenshot controls | The graphical observer and manual screenshots. Automatic capture was disabled for the current session and future launches. Current source: `scripts/observer-addon/LeeroyObserver.lua`. |
| Playerbots \| Jev integration & native build | Jev/native-controller design and a separate Playerbots integration checkout at `C:/Users/zwaug/.codex/worktrees/leeroy-playerbots/worldofwarcraft`. Controller attribution, confirmed handoffs and spending controls are design requirements; a plan is not evidence of a live handoff. |

## Lessons carried into the leveling controller

- **Turn ownership:** a completed movement route used to restore its old facing
  over later turns. `azsdk/session/movement_idle_test.go` reproduces arrival and
  explicit-stop cases. The fix in `Bot.updateMovement` keeps the final walking
  tick and preserves subsequent idle turns. The first leveling checkpoint
  recorded 52 later engagements with no `not_facing` error.
- **Time units:** Lua `now()` and `wait()` follow game time. RPC waits,
  filesystem retries and process readiness need bounded wall time. The raid
  coordinator's `GameDeadline` is a useful reference. Changing the viewer's
  replay speed does not change the live world.
- **Evidence before success:** NPC interaction, quest reward, loot, training,
  resurrection and arrival require their own observations. A failed three-yard
  walk can leave an NPC in interaction range; a fresh acknowledged interaction
  can succeed without relabeling that walk.
- **Threat and floor boundaries:** a defensive threat sample can become stale
  before the next full snapshot. Defense must not fall back to a new pull after
  that threat clears. The extended leveling run caught this near Fargodeep:
  unrelated underground miners received no damage while approach timed out.
  New pulls now require observed reachability and sight, while defensive target
  selection is restricted to the party's observed engaged set. Both cases have
  regression coverage in `scripts/test_windows_duo_leveling.py`.
- **Long journeys and rare spawns:** a connected native query can hit its8192
  output-point limit even with fewer than64 requested stops. The original
  Goldshire/Lakeshire proposal was retained as a failure and never walked.
  Stage the real journey at a safe observed stop, then verify the complete next
  section from that captured origin. Native connectivity alone does not prove
  hostile clearance: the direct Eastvale path crossed possible Ribchaser spawns.
  A separately queried detour cleared the existing spawn/patrol exclusions with
  4732 native vertices; those exclusions stayed unchanged. Query evidence is
  `var/local/duo-leveling/level20-eastvale-detour-queries.json`. Each later walk
  still requires a fresh complete route check.
- **Quest races:** an `already_on` server refusal does not by itself establish
  controller success. The Milly chain exposed a race between acceptance and the
  log update; a fresh matching log entry now verifies the requested state.
- **Ambushes and recovery:** the normal pull level cap must not leave actors
  passive when a stronger creature attacks first. A level-9 roaming bear killed
  the level-6 duo on a direct farm route. Their normal corpse runs subsequently
  confirmed both alive at full health in one recovery attempt each; evidence is
  `var/local/duo-leveling/recovery-result.json`. Farm travel now passes through
  Stonefield, and defensive selection has a separate bounded level allowance.
- **Independent cleanup:** one actor's cleanup failure must not prevent the
  other actor's cleanup. Preserve the primary failure and each cleanup outcome.
  Actor/process ownership belongs to an exact run and process identity.
- **Observation cost:** use explicit character fields for frequent health/XP
  samples. Full status, path annotation and spatial lookups can consume a Lua
  execution budget. The raid status timeout is still under investigation.
- **Loot and equipment:** ranged actors must approach their eligible corpses.
  Verify bag capacity, equip usable improvements before selling gray loot, and
  evaluate quest choices with each character's loaded item/proficiency data.
- **Object approaches:** validating terrain and limiting new combat pulls did
  not prevent an object helper walking into a social pack. The duo now checks
  both actors' views, uses a guarded path to one exact object GUID, and separates
  activation acknowledgement from observed quest progress.140 focused Python
  checks and11 isolated Lua cases pass, and one healthy native oat pickup is
  verified. Consumers can
  review `scripts/duo-gather.lua` and the owned level16 receipt without adopting
  another chat's actors or runtime.
- **Capture freshness:** a screenshot's filename, target setting and last file
  do not prove the current camera location. Keep its timestamp and request
  context. Capture is manual unless the user changes that preference.

The original party's status is available with
`python scripts/duo_leveling.py status`; its cooperative stop command is
`python scripts/duo_leveling.py stop`. The private inventory snapshot is
`var/local/workstreams/snapshot.json`. It is an observation, not an ownership
transfer. Native test scopes, raid rosters and the graphical camera keep their
existing owners.

## Preparation pacing and failure isolation

Shared preparation now uses the bounded actor pool for start, observation and
independent cleanup. It polls unfinished tasks and performs a fresh final group
check. New receipts distinguish phase failure from cleanup success and retain
RPC costs and observed completion times. See [raid harness reliability and
pacing](raid-harness-reliability.md) for shared failure lessons, offline
comparisons and the read-only `scripts/raid_pacing.py` command. Source checks do
not establish a faster native clear or transfer ownership of a running raid.

The first Go migration slice is in `internal/raidphase`, with typed game clocks,
bounded and drained actor workers, independent cleanup and read-only replay of
Python's new control-protocol traces. Eight shared failure/progress profiles
exercise both implementations. The live transport remains Python; see
[Go preparation and trace replay](go-preparation.md) for the measured scope and
the explicit process/realm verification boundary before live adoption. The
next slice adds a Go Lua backend and bounded RPC client with mandatory verifier
callbacks. Its phase-owned helper cache reduces request code bytes by 45–48%
in offline 10/40-actor fixtures while preserving RPC counts and cleanup. Python
remains the default live coordinator; no running actor is adopted by this work.

The Go transport now also provides `NewOwnedRPC` with native Windows process and
IPv4/IPv6 listener verification, pinning the exact selected registry owner for
the client's lifetime. `azphase verify` exposes the same read-only check without
contacting RPC or adopting a controller. Test-process/listener checks establish
the OS boundary; native raid pacing and live adoption remain separate evidence.

Default Python preparation now uses the same phase-owned helper cache as Go.
Eight production-source request profiles preserve 44/164 RPC counts while
reducing prepared Lua code bytes by 27–46%. New receipts and the pacing report
retain those byte counts. Captured Python requests execute in the real SDK Lua
engine, including failure cleanup and Python/Go protocol compatibility. A local
sampling benchmark shows lower evaluation/allocation cost; native clear-speed
and survival gains remain unmeasured. Existing controller owners adopt at their
quiet checkpoints, keeping worlds running.

## Gameplay learning from retained runs

Recorded gameplay lessons and the v26 raid policy are documented in
[the WoW playbook](wow-playbook.md). The hunter retains pet pressure on a close
priority add while selecting a usable, already-engaged peer of the same creature
type for ranged fire. Healers reselect patients and reread health and mana after
ordinary follow movement using the existing triage rules. Saved native hunter
refusals and captured earlier policies provide regression controls; synthetic
policy checks do not establish a faster native clear.

The SDK now updates the exact known victim's cached health when its native
party-kill packet arrives, before publishing the kill event. Thirty-six saved
actor/event witnesses overlap 90 later retained target refusals. Replays and
fresh-life controls cover the correction without a permanent GUID exclusion;
compiled SDK adoption needs the owned client's verified checkpoint and
replacement, while its world stays running. See the playbook and
[cached unit observations](unit-observation.md) for evidence and limits.

V26 also makes the rogue's anchored-Swarm attack policy use its existing contact
distance: defer out-of-contact targeted attacks and cooldowns, retain nearby
area attacks, and reopen the normal path on fresh contact or phase end. The 29
saved refusals bracketed by active-cycle samples and 25 synthetic cases
verify the change in the SDK Lua engine; native performance remains unmeasured.

## Chat references

The titles in the table are the app's chat titles. Their local IDs, in table
order, are `01a24768-cf28-7410-9946-276ab015b066`,
`01a24780-25b9-7953-838a-aea0b6db6c78`,
`01a24785-efd1-7853-8428-6dcb36049953`,
`01a24778-6b5e-79d3-a408-467c11c0c3c0`,
`01a2476f-23b5-7ca0-9eb9-0830c39a93db`,
`01a2477b-799f-70f0-be48-e8c24e28d7f6`,
`01a247e0-4018-7bb3-8f6a-ddcebbeb69a4`, and
`01a24772-fa86-7623-906f-9ccbd8e20381`.

## Request routing

The **Coordination | Workstream hub** chat
(`01a2481a-cca2-74c2-a9b7-a58fefb7bf4d`) maintains the local request record at
`var/local/workstreams/coordination/requests.json`. It connects reproductions,
acknowledged implementation owners, the next action and completion evidence.
Claims under `var/local/workstreams/claims/` and `coordination/` describe each
peer's exact scope. They do not transfer control of a running game.

The hub's standing intake is recorded in
`var/local/workstreams/coordination/availability.json`. Its existing same-chat
follow-up checks shared records hourly. Incoming requests and shared-file
coordination remain available between implementation tasks; independent work
does not wait for the hub.

Read requests, next actions, claim ages, possible path overlaps and missing
evidence references together with:

```powershell
python scripts/workstream_status.py
python scripts/workstream_status.py --json
```

This [status command](workstream-status.md) reads the shared records. It does not
verify their evidence, chat activity or live game state.

Resolve configured actors and endpoints directly with the read-only inventory:

```powershell
python scripts/workstream_inventory.py
python scripts/workstream_inventory.py --actor Garwin --instance raid-b --json
```

An unqualified `--actor Garwin` reports ambiguity and exits 2 because that name
belongs to both raid realms. Qualify it with `--instance`; the utility verifies
recorded process identity and listener ownership without contacting game RPC.
Check the endpoint's `state` as well as the actor resolution: `unique` counts
configured matches. An explicit roster/listener conflict is
`configuration_mismatch` and exits 1, even if `transport_state=verified` confirms
the process and listener. Missing listen settings remain unobserved in
`configured_listen_matches`.
A configured roster and a verified endpoint do not establish live character
login or controller ownership.

The user finds cross-chat messages disruptive. Update the existing shared
claim, status or delivery record by default. Do not send progress, readiness,
completion, availability, hash or acknowledgment messages, and do not relay or
broadcast them. Keep detailed logs and fingerprints with their original owner;
consumers can read that evidence when needed without creating another receipt.

The hub is optional lookup and exception handling, not an approval checkpoint.
Use a message only for a concrete immediate blocker or ownership conflict that
shared records cannot resolve, with existing messaging authorization. Send one
short request directly to the responsible owner. No routine reply or repeated
acknowledgment is required. Notify the human only when their action is needed
or they explicitly asked for a completion notification.

Keep one implementation owner for each request. Reuse existing scope agreements
and recorded handoffs; ordinary work within that scope needs no new approval.
An actual ownership transfer or overlapping edit needs agreement on its paths.
The shared verification owner is **QA | Integration & regression checks**
(`01a2481b-27da-7f91-abc2-e6b9121cf03f`). Give it stable source and focused
results once the change is ready, so broad checks can run against one identified
snapshot. A passing source check, a candidate executable and a native retest are
separate evidence; the existing run owner chooses when to adopt a candidate.

Before requesting another verification run, read `VERIFY-001` on the board.
Its `verified_receipts` identify completed checks for recorded source versions.
Remaining `pending_owner_deliveries` are references awaiting reconciliation;
they do not request another run of every linked suite. Reuse matching evidence
and check changed source separately.

Memory reservations, host-pressure admission checks and coordinator capacity
slots were removed at the user's request on 2026-12-06. Run authorized builds,
checks and owned simulations directly. Independent chats do not need a shared
memory slot or a memory-policy exception. Keep per-realm/controller ownership,
normal timeouts and owned-process cleanup. The optional [bounded command
runner](host-admission.md) provides timeout and cleanup without memory checks
or cross-chat serialization.

Check whether the latest combined result still matches the checkout with:

```powershell
python scripts/verify_worktree.py status
```

The command lists changed inputs and exits 1 when the latest evidence is missing
or does not apply to current source. The verification owner maintains the
combined run; use its recorded snapshot, test counts and skip reasons when
assessing a candidate.

The coordinator records completion only for the demonstrated scope. For example,
the saved Deadmines attempt `20261205-212632-a7cb3f` confirms a normal parked
ending and logout for five living characters. It does not establish that a later
run is safe or that cancellation and failure endings have passed.

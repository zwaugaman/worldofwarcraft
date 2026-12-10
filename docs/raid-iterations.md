# Reviewing raid iterations

Use a prepared roster, a bounded native attempt and a review of the recorded
effects for each iteration. Keep preparation, controller performance, cleanup
and encounter completion as separate observations. A ten-player raid surviving
one minute does not establish that it can finish Anub'Rekhan.

The [scenario guide](local-scenarios.md) describes the level-80 Wrath encounter,
dedicated characters and ordinary setup commands. The
[shared workstream board](workstreams.md#request-routing) records implementation
owners. Resolve an actor's realm before contacting it: both raid realms contain
characters with the same names. A saved ownership claim alone does not establish
that an old controller stopped.

## Read a recorded attempt

The read-only reviewer makes no game requests and changes no report:

```powershell
python scripts/raid_review.py var/local/raid-attempts/<attempt>/report.json
python scripts/raid_review.py <new-report.json> --compare <earlier-report.json>
python scripts/raid_review.py <concurrency-report.json> --realm raid-b
```

Use `--compare-realm` when the earlier report also contains multiple realms.
Comparisons require the same observed encounter entry and character names. The
output includes the source path and SHA-256, so a changed report can be detected.

For each character the reviewer recalculates damage and healing from that
character's own combat log, filtered to its recorded simulation-time window
and source GUID. Nearby players' events are visible in several clients; summing
all entries in every client's log would count the same effects repeatedly.
Pet effects are not attributed to an owner. Boss-health loss can include those
effects and can differ from actor-only damage totals.

Rates use **game seconds**, including at changed simulation speed. Archive event
timestamps and `event_window` use **Unix wall milliseconds**. The reviewer never
uses the archive window to filter the simulation combat log. Each actor can have
a different window, so its combined totals are not a synchronized raid meter.

Missing identities, invalid bounds, unconfirmed endpoints, a full combat-log
ring, malformed entries and mismatches with stored totals remain visible as
evidence gaps. Rates are unknown when these checks fail. A pre-pull preparation or navigation
failure has no observed combat-controller start and cannot become a zero-DPS
combat comparison. A retained native log
still has visibility limits; passing these checks does not prove complete
coverage of every effect.

Request outcomes are reported separately from effects. `wait_timeout` means
the caller stopped waiting and the request can still finish. The reviewer calls
it an unresolved wait. A later hit from the same spell does not identify which
request caused it. Retained probe attempts can extend beyond the metric window;
omitted attempts remain explicit. Acknowledged requests do not replace native
damage, healing or kill observations.

The reviewer reports existing kill, restoration and infrastructure flags as
claims from its input. It does not revalidate the event archive, actor logout or
present readiness. `all_alive_at_observed_endpoint` refers to the frozen combat
snapshot, before administrative extraction. A damaged or missing boss never
becomes a new kill claim through this tool.

## Prepare the next attempt

Before a pull, verify live levels, role builds, equipped item positions and
durability, trained spell ranks, health and power, raid membership, difficulty,
shared visibility and task ownership. Matching a saved kit is useful evidence;
it is not proof of sufficient survival or throughput. Item inventory type is
different from equipment position: use `bag=255` and `bag_slot` for actual slots.
An equipped bag is not a combat item. Preserve unknown effective defense and hit
percentages instead of treating raw ratings as percentages or skill totals.

The tactical runner also has an opt-in central-tank strategy:

```powershell
python scripts/raid_tactics.py run --instance default --strategy stationary --seconds 660 --check-readiness --min-tank-defense-rating 689 --min-item-durability-fraction 0.9 --sdk-binary <verified-sdk.exe>
```

This keeps the main tank on the inner platform, places the off-tank on the
eastern bridge, disables combat Pack and permits ranged boss attacks during
Swarm only from an observed distance of at least 30 yards. It uses known native
defensive spells with retained request results. Route and floor checks still
run before the pull; actual encounter survival and throughput require native
verification. The raw defense-rating floor is a conditional planning policy,
not proof of critical-hit immunity. The default strategy remains `kite`.

Startup is bounded separately from the encounter window. For the central-tank
strategy, the tank reaches a ranged pull position, waits for short local
readiness restrictions, and retains one native Heroic Throw request. A timeout
does not trigger another request. Fresh boss combat and distance observations
must confirm contact. The tank then lands at least two threat actions, including
Shield Slam or Revenge, before returning to its central station. Supporting
roles wait for an owner-qualified supervisor record of that seed and a later
native boss melee on the tank. This records a completed startup phase, not a
continuing threat-victim guarantee. Any role's failed initial engagement ends
the owned attempt through normal runner cleanup; the other roles cannot silently
stop while the main tank continues alone. The boss's selected spell target is
not used as a threat-victim signal.

Run mocked controller acceptance in a separate short SDK session, confirm its
normal logout, then launch fresh encounter clients. This keeps fixture task
history and diagnostic errors out of the measured gameplay session.

During Swarm, an already separated caster holds its position. An exposed caster
uses a bounded route check that considers every path segment's separation from
the boss, the platform floor and observed arrival; a safe destination across
the boss is insufficient. Normal ranged movement also returns to a checked dry
station instead of following an unchecked range correction or stepping into the
trench. Major tank defenses are requested while eligible in the native cast
prelude: a recorded Last Stand refusal showed that waiting until low health
under Swarm's pacify could be too late. Retained request outcomes remain
separate from observed buffs, and unresolved timeouts do not authorize repeats.
Emergency health thresholds use a fresh health observation after a potion or
previous defensive cast, and again after readiness yields just before sending.
Healing received during that interval can therefore spare the next cooldown.
The Alliance shaman can submit one known, locally usable Heroism request after
the full DPS handoff. Current mana, cooldown and nonempty own-aura observations
are required; Exhaustion/Sated block submission. An unidentified request or
terminal timeout is retained without another send. The request result does
not establish which raid members received the buff; verify recipient auras in
the native event records.

Impale can change a caster's height after the loop's first movement check or
while a route request yields. Stationary escape and regrouping therefore check
the current owned pose again before querying a route, after the query, before
each leg and at arrival. An above-platform pose defers movement until landing;
it does not consume the three grounded geometry checks or establish a safe
arrival. A below-platform pose and genuinely unsafe ground routes still stop
the attempt. Actual route requests and interrupted results remain recorded,
and the original encounter deadline still bounds all waiting.

This alternative was added after an exact-boss movement capture contained
destinations near Z=128 beneath the upper raid floor near Z=287. Those values
were present in received movement payloads and matched the installed underlying
terrain. The cause of the native path selection remains under investigation;
the stationary strategy does not establish a server pathfinding fix.

Use the [readiness checker](raid-readiness.md) for the fresh loadout, role, pet,
spell, supply and shared-instance observations. It records remaining limits
explicitly; it does not establish boss critical-hit immunity or enough throughput.

The preparation helper spends talents through native requests and repairs
training only with the dedicated roster offline. It preserves equipment and
progression. Buff and rest actions have their own observed postconditions.
Permanent companions have a separate `prepare_pets` phase before buffs. An absent
hunter pet may be dismissed or saved dead; a failed Call Pet is not proof that
no pet exists. Only an appropriate native death refusal or an observed dead pet
permits the bounded Revive Pet fallback. A stopped wait remains unresolved.
Stamina buffs can raise a companion's maximum health without filling it. The
phase runs again after buffs, before final player rest, so both pet health and
healing mana are restored. Required pets must then be observed alive, at the planned level, fully healed
and with an ability bar. The bounded readiness loop reevaluates healing when
later native updates change maximum health; it records those changes and requires
a short stable full-health observation. It limits healing attempts and checks
the warlock owner's health and channel stop. Missing saved pet policy or a genuine native refusal
fails preparation. The helper never manufactures a pet or resets its health.
Call Pet responses with `timeout`, `wait_timeout` or `cast_timeout` retain their
false outcome while fresh living-pet observations settle for at most 15 game
seconds, within the original phase deadline. That timeout alone permits no
second Call or Revive. Explicit missing/unknown refusals keep the shorter
existing observation. A late same-spell refusal cannot authorize revival without
correlating its native packet count to the exact request.
If the single Health Funnel cancellation times out, its original result stays
false while fresh channel observations settle for at most five game seconds.
The phase deadline and owner-health guard still apply; it never repeats the
cancellation merely because that wait ended.

Every preparation actor has an owner token and exact remote task IDs, so cleanup
can still address a task if its startup acknowledgement is lost. A failed
cleanup for one character must not skip the remaining characters.

When other chats are editing the runner, record a stable source snapshot and
pin the verified executable by content hash before adoption. Keep failed gates
as evidence, then take a new snapshot after the repair; do not overwrite the
failed attempt's provenance. The local iteration records under
`var/local/raid-iterations/` include the selected SDK, source hashes, focused
check logs and native reconnect evidence. These private records are ignored by
Git and are not assumed to exist in a fresh checkout.

Keep interpreter checks distinct from SDK and encounter evidence. A lightweight
Lua 5.1 interpreter can verify policy with synthetic APIs and clocks while Go
compilation is unavailable. The same mocked cases can separately exercise
an owner's pinned SDK VM. Neither establishes a native route, resurrection offer,
heal or mana effect. Record the exact source and runtime for each result; leave
formal Go integration checks pending until executed, and reuse unchanged passing
policy evidence.

Change live simulation speed only for a realm whose affected sessions are
owned and safe to restart. Playback speed in the viewer does not change the
world. At any speed, game time governs action budgets while wall-time watchdogs
bound RPC, process and filesystem waits.

Focused reviewer verification:

```powershell
python -m unittest discover -s scripts -p test_raid_review.py -v
python -m unittest discover -s scripts -p test_raid_pet_preparation.py -v
go test ./azsdk/script -run '^TestRaidPet' -count=1 -v
```

## Native auto-repeat evidence

For a passive, single-process observer trace with explicit Auto Shot request
IDs, targets and request-start times, use:

```powershell
python scripts/raid_repeat_audit.py path/to/auto-shot-trace.json
python -m unittest discover -s scripts -p test_raid_repeat_audit.py -v
```

The audit checks the latest captured native `cast_done` inside each successful
request's window. Its authoritative `hit_targets` must include the requested
target. It keeps the initial stopped-wait outcome separate from later request
results. It rejects mixed SDK process identities, conflicting event sequences,
missing request targets and absent native hit metadata. A truthy pending handle
or registry success without the native event cannot pass this check.

This trace uses **Lua `events.query` game milliseconds**: the SDK converts event
time through `Event.GameTime()` before returning it to Lua. The recording
envelope's `t` remains wall time. The audit requires the Lua clock label and
does not accept an archive by assuming those timestamps mean the same thing.

An observer starts from the current `events.seq()` so that history loaded from
an earlier client process cannot reuse its request IDs. It records the exact
SDK PID, executable and creation time, stops attaching responses when that
identity changes, and never restarts or stops the raid on an observation error.
Freeze the trace before auditing it; a live trace file changes as new samples
arrive. Matching results across distinct targets demonstrate the captured
retargets, while adversarial old-target packet cases remain a separate SDK test.

The audit reports initial wait timeouts separately from those with later
matching native success. A later result does not rewrite the initial outcome.

## Longer fights and recovery

A later default-realm attempt lasted 535.76 game seconds. All ten raiders
survived the first three Locust cycles; the fourth killed seven, and the fight
eventually wiped with no boss kill. The saved report is
`var/local/raid-attempts/20261206-051551/report.json`. Treat this as a combined
gear, geometry and controller result, not a controlled comparison.

That attempt exposed two phase-consumer defects. A short-lived casting snapshot
could miss a native Locust start, and a continuing aura could be counted as a
new cycle after an estimated end. The controller now retains matching native
cast events, waits for observed aura disappearance after its conservative
duration, and keeps escaping when boss visibility is unknown. A prolonged
observation failure requests coordinated cleanup instead of silently stopping
one actor. Cast start remains separate from successful cast completion.

Selected target is also separate from threat victim. AzerothCore temporarily
changes `UNIT_FIELD_TARGET` while focusing a spell; random Impale and self-cast
Locust can therefore show another raider or no target without an aggro change.
The controller no longer suppresses DPS or taunts on that field alone. The
85-percent own-threat guard remains, and main-tank recovery requires recent
native boss melee on another roster member. The prior run's target divergence
contained no recorded boss melee on the other nine raiders; its later melee
gap remains unexplained.

An idle speed witness is insufficient for combat Pack policy. In the later
local attempt, native tank auras identify hunter-cast Dazed 15571 during two
slow kite legs. Its installed spell effect reduces speed by 70 percent. The
default raid fixture now disables combat Pack. Optional Pack support is limited
to the three-second cast prelude and retires for that cycle on native Impale,
tank Swarm exposure or Dazed; sends remain separate from observed aura removal.
Before starting a long hunter shot or channel, the controller also rechecks
native Locust events that may have arrived during the current rotation.

Frequent raid snapshots prefer one rich boss observation and cached identity
checks on peers, with a direct fallback when necessary. Each role controller
also bounds rich boss reads to once per game second. Cached raw unit reads may
omit zero-valued fields or contain an older pose: use `me.position()` for an
actor's own current pose, and require explicit native death evidence or a fresh
owned player-self snapshot before treating missing health as death.

A reachable route proves movement feasibility, while encounter spacing needs
its own check. In the longer December 6 B attempt, three kite legs completed
successfully with recorded boss distances of 18.3, 17.0 and 15.9 yards. Those
distances were inside the native 25-yard Locust Swarm radius. The tactics owner
received the exact timings and positions for the room geometry iteration.
The fight wiped; the boss reset after reaching a sampled low of 1,746,615 HP.

Keep failed automatic cleanup and later recovery as separate results. This run
lost Ethelhild's metric collection and Lua responses after stopping her task.
The independent event-bus query still responded and retained that task's
terminal event; nine other Lua clients also responded. Recovery used the
dedicated roster's exact process identity, confirmed all ten characters offline,
then reconnected and verified all ten alive and idle. Other realm services were
preserved. The original report still records its cleanup/restoration failures,
and aggregate effects remain incomplete where her combat log is missing.

Local continuation evidence is under
`var/local/raid-iterations/continue-20261205-234708/`. Its Auto Shot trace contains
four matching native request windows across three targets, including one initial
stopped wait with later native success. The longer run, native preparation
failures and separate recovery retain their own source and SDK identities.


## Recorded local iteration

The December 5 raid-b cycle used ten level-80 actors and the same verified SDK.
The second fight included reviewed tank gear and newer threat/positioning
policy. These are combined changes, so the combat difference does not isolate
an effect of gear.

| Observed result | Baseline | Combined gear and tactics iteration |
| --- | ---: | ---: |
| Measured window, game seconds | 90.579 | 90.177 |
| Raiders alive at endpoint | 8/10 | 10/10 |
| Actor-body damage | 546,295 | 599,378 |
| Net boss health loss at endpoint | 261,730 | 392,949 |
| Automatic restoration verified | No; manual recovery recorded | Yes |
| Boss kill confirmed | No | No |

Local reports are `var/local/instances/raid-b/raid-attempts/20261205-230705/`
and `20261205-232243/`. The review command exposes their recorded source-hash
changes and retains `causal_improvement_proven=false`. An independent gear audit
confirmed preserved progression and actual new tank equipment; source and
native evidence remain separate under `var/local/workstreams/raid-readiness/`.
The final prepared roster is checked again after restoration. These local
artifacts are ignored by Git.

## Early healer startup

Stationary startup can publish a separate, short-lived fact to the three owned
healer roles after at least two landed threat actions, including one Shield Slam
or Revenge. It requires an exact-boss native melee on the main tank during that
seed, no more than 2.5 game seconds old at seed completion. The fact expires
2.5 game seconds after seed completion and retains owner, run, GUID and clock
provenance. Zero-damage native melee outcomes still identify the actual victim.

Healers still require a living main tank, observed boss combat and the existing
damage/health participation condition. DPS and the off-tank retain the full
centre-return and post-seed native-melee barrier. Unknown or expired early
evidence falls back to that full barrier without another wait or action.
Cleanup snapshots publish neither startup fact. Lightweight checks establish
policy behavior; native acceptance of this early release remains separate.

## Swarm healing and movement checks

The V15 native attempt confirmed early healer release before the full DPS
barrier and Heroism on all ten characters, but did not kill the boss. Its
paladin repeatedly selected injured allies 53–65 yards away while the main
tank was about 30 yards away. During stationary Swarm, patient selection now
uses the same 38-yard limit as the existing cast guard. A distant or unknown
distance cannot suppress an injured patient inside that limit. Native spell
readiness, line of sight and cast outcomes remain separate requirements;
selection never authorizes movement. Ordinary-phase selection is unchanged.

Commanding Shout now refreshes with a 30-second reserve before pacification
can prevent maintenance. In V15 it expired shortly before Last Stand and the
tank's death. The saved health arithmetic identifies a contribution to the
failure, not proof that keeping the buff would have won the encounter.

`world.route` emits dense navmesh samples: a 34-yard route can contain 141
points. The escape policy inspects the entire supported output, up to the
SDK's 8,192-point bound. It still rejects partial routes, changed endpoints,
unsupported floors and segments that approach the boss. Each new diagnostic
records its captured origin, destination and boss pose; a later boss snapshot
cannot substitute for that earlier decision's inputs.

Entrance clearance requires all four creatures, including both Carrion
Spinners. The western patrol can leave the old 40-yard selection boundary.
Selection includes its observed extent and requires four distinct identities;
the separate saved-clearance check still validates all four static respawn
rows and a covering scan before the boss pull. Three kills alone are not a
cleared entrance.

## Supported Crypt Guard tank position

The V16 attempt survived two Swarm phases before the off-tank died to a Crypt
Guard's Acid Spit. His last external heal was 59 seconds before death; native
spell checks and each healer's own position put all three healers more than
51 yards away. He remained on the raid floor. This is a coverage failure,
without evidence that the healers were silenced or out of mana.

Stationary policy now places the off-tank north of the central main tank,
near the two northern healers. Preflight checks the actual native projected
anchors and requires two healer anchors within 38 yards. This establishes
planned coverage; live spell range, line of sight, positions and outcomes
still determine whether healing is possible.

The off-tank may move to this point during the opening pull, but attacks
retain the full tank-control barrier. He uses ranged taunt and Avenger's
Shield to bring a Guard toward that point. Guard spells cannot enable the
cast helper's movement correction, and generic melee approach cannot chase
the Guard. A recent native melee outcome from that exact Guard to this tank
can release a distance-only wait, including a zero-damage dodge or block;
spell damage, another Guard and stale or future events cannot. Selected
target fields do not establish who owns aggro.

The V17 change has lightweight policy regression evidence, including an
exact V16 negative control. Native pickup, projected floor and maintained
healing coverage remain acceptance requirements for the next attempt.

The same V16 audit confirmed that the main tank survived all three Swarms,
then died to melee after 16 seconds without another heal. The priest and druid
remained alive with mana, but stood just outside the healer helper's 30-yard
movement-planning circle. That circle now limits planned destinations. An
already stationary caster may heal from another verified encounter-floor
position when fresh phase, floor, boss separation, target, range and line-of-sight
observations pass. Unknown or changed evidence rejects the cast. The outer
cast helper receives an explicit no-approach option, so a later range refusal
cannot turn a stationary heal into a walk.

Stationary patient selection also retains its 38-yard filter after Swarm;
a remote injured patient cannot starve an injured ally inside that limit.
Opening selection remains unchanged. These checks do not establish native
healing or a future win until the next encounter supplies that evidence.

The V18 opening stopped after missed and parried tank attacks delayed the
heavy threat seed until about 16 seconds. The boss was already hitting the
main tank, but the healers remained behind that seed gate. V19 permits only
healers to enter sooner when their native combat log contains both positive
main-tank threat-spell damage to the exact boss and a fresh latest boss melee
outcome against that tank. A later melee victim on another character blocks
this release. Missing, stale, future or foreign evidence keeps the fallback
barrier. DPS and the off-tank still require the full threat/control barrier.
This permission describes opening healing; it does not assert uninterrupted
aggro ownership. The 26 focused cases include misses, victim changes and
zero-damage boss melee, with two failures against the exact prior controller.

V19 confirmed the earlier healer release natively and killed seven Guards,
but did not kill the boss. Its saved samples also show a healer excluding its
own stale cached object as more than 49 yards away. Self selection now uses
current client-owned health and position with distance zero. Other units retain
their qualified cache contract. DPS rotations retain known spell metadata and
memoize only observed cooldowns for at most five game seconds; every actual
submission still gets a fresh readiness check and the existing native cast
helper. Paladins choose Holy Light for an injured Swarm tank before the usual
65-percent threshold. Offline and actual-SDK policy acceptance remain separate
from native encounter throughput and survival evidence.

V20's first large heals arrived after an opening tank death. Before GO, V21
therefore applies native Power Word: Shield, Renew, Beacon, Regrowth,
Rejuvenation and three Lifebloom stacks. The runner waits for the tank's own
aura view to confirm each intended spell, caster, stacks and at least five
seconds remaining. The phase has a game-time budget and a real-time watchdog;
each sent cast is retained without a blind retry. A false request is never
relabelled acknowledged, even when the desired aura is later confirmed.
Shield Block readiness is also checked before the pull. Full mana readiness
is measured before this intentional pre-pull expenditure.

V21 reached a sampled 23.5 percent boss health without a kill. Its fourth
Swarm ended with the main tank receiving stacked Locust damage and two melee
hits while direct healing lagged behind. V22 prioritizes direct tank healing
during observed Swarm exposure and a six-second residual window, while retaining
critical nearby off-tank triage. It avoids new mana-recovery utility in that
window and waits for a resurrected main tank to recover 85 percent health
before deliberately taunting. These are tactical changes pending encounter
acceptance, rather than proof of a transport or cache defect.

At low boss health, stationary damage roles may finish the boss only when
every observed Guard has fresh native melee contact with a living tank and
there is no larger Scarab pack. Unknown or non-tank victims retain add priority.
Known Drain Soul and Kill Shot use native readiness at their execute thresholds.
Spell metadata is reused for all roles, but tank cooldowns are never memoized:
proc resets must remain visible. Every submitted cast still checks readiness.

The next trace exposed a phase-state defect: idle observations rewrote
`ended_ms`, keeping V22's residual burst window active and blocking ordinary
mana recovery. Completion time is now retained once per cycle and cleared only
when a new cycle begins; late exposure remains a separate observed protection.
The qualified post-phase Divine Plea window also covers mana loss that occurs
after the earlier 25-second cutoff.

Windows report publication can fail even after the existing five-second retry
when a reader denies delete sharing. A complete attempt report then moves to a
new recorded filename, preserving the stale primary for diagnosis. Later
samples and final recovery outcomes use that destination. Diagnostic publication
contention alone no longer ends combat; native kill evidence and cleanup checks
keep their existing requirements.

The V23 native attempt `20261206-205054` killed Anub'Rekhan on normal difficulty
in 562.53 game seconds, with all ten characters alive at the combat endpoint.
The exact owned event archives contain native kill credit and no player-death
events in the encounter window. All ten characters then saved and logged out
normally; the SDK and viewer stopped while shared world services stayed running.
The database independently records Anub's encounter index 6 as DONE in instance
1, with all ten permanent character bindings retained.

The saved samples confirm a stable completion timestamp for each finished
Swarm cycle and ordinary healer decisions outside the residual window. Native
boss damage includes Drain Soul and Kill Shot execute effects. This was a
combined policy trial; the result does not isolate a single change's contribution.
Verification includes 346 Python tests, 443 offline Lua cases, 445 cases in the
pinned SDK scheduler, and the portable Go policy suite. The compact evidence is
`var/local/raid-improvements/v23-victory.json`; the complete report and source
snapshot remain in `var/local/raid-attempts/20261206-205054/`.

One earlier entrance run killed all four creatures but failed Cassia's regroup
with `route_unreachable`. That failed closing report remains unchanged. Native
restaging, normal saving and a separate saved-instance/respawn/scan check passed
before the successful boss attempt. Reusing that earlier regroup point still
requires fresh route validation from the actual origin; the boss victory does
not establish its reachability.

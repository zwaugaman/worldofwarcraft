# Continuing a saved Naxxramas raid

The ten-player test roster has a verified, saved Anub'Rekhan kill. Remaining
encounters must use that permanent normal-difficulty instance binding. A new
test window does not reset the instance, reapply character kits, or turn a dead
Anub'Rekhan into a readiness failure.

Use the owned realm explicitly:

```powershell
python scripts/naxxramas.py status --instance default
python scripts/naxxramas.py resume --instance default
python scripts/naxxramas.py prepare --instance default
```

`status` reads the native saved instance and all ten account-qualified permanent
bindings. It reports all fifteen encounter states and the next unfinished
encounter. The Four Horsemen share one encounter state; the catalogue retains
all four native creature entries.

`resume` reconnects saved clients and observes their native GUIDs. It performs
no staging, starts no gameplay controller, and makes no encounter-readiness
claim. Dead characters, combat, tasks and controller claims remain visible.
Use `--sdk-binary <verified-image>` when selecting an SDK at an owned reconnect.
An already running SDK retains its actual identity.

`prepare` requires the living, idle owned raid and performs ordinary build,
pet, buff, food and drink preparation. It preserves equipment and earned
encounter state. `enter` is specifically administrative entry at the already
cleared Anub checkpoint; it is not a generic next-boss staging command.

New encounter controllers must separately check health, resources, pets,
native group visibility, the living boss identity, floor/route evidence and
exclusive task ownership. Combat flags alone cannot distinguish an enemy
from a friendly pet in combat; `raid_targets.hostile_creature` requires matching
native hostile/attackable evidence and preserves unknowns as refusal.

Retain administrative positioning separately from ordinary travel and combat.
A geometry height lookup alone does not prove that a login or movement held
its intended floor. Confirm the current client pose after transfer and require
safe actual arrival after each move. Never let an NPC chase silently change a
validated destination to an unverified lower floor.

Native kill events use the archived wall-clock domain. Encounter budgets use
observed game time. Require the exact boss GUID/entry kill, native saved DONE
state, and preserved roster bindings before counting a new completion. Keep
defensive/healing workers active while threats settle; stop only exact owned
tasks and normally save/logout the roster at a safe checkpoint.

Preparation consumes actual bag supplies. Non-timeout food or drink refusals
end the phase with the original result retained. After an explicit timeout,
the rest driver can observe independently restored typed health/mana for up to
15 game seconds. It never repeats that item use or relabels its false result.
Replenish supplies outside the measured encounter. Fresh player state must
confirm the final values; a request acknowledgment alone is insufficient. The
CLI saves its action report on failure as well as success, alongside completed
phase evidence. A rejected roster observation retains the exact actor and
expected identities for diagnosis.

Preparation rejects equipped items reported as `broken=true`, including SDK rows that omit zero durability. Repair and reagent costs are real: retained fixture top-ups are reported separately from native encounter outcomes and earned loot. A successful repair must preserve equipped item identities and verify restored durability and native stats.

Faerlina native progression is retained at `var/local/naxxramas/faerlina-20261207-013057/victory.json`: exact native kill, saved DONE, ten alive at the boss endpoint. The later unguarded loot/idle interval had three trash deaths, recovered by ordinary priest resurrection; continuous safe survival is false. New `raid_postkill.guarded_loot` retains the same owner and defensive task IDs while adding idempotent roll tasks, rejects dead actors/ended guards/refused actions, and waits for native loot and settled rolls. Callers must complete a safe departure before stopping guards. Ten focused regression methods pass; native guarded closing remains pending acceptance.

`naxxramas.py prepare --consumables` opts into a normal level80 flask/food profile using existing bags. It performs no item grants. Exact own flask and Well Fed aura IDs, native item results and the food delay are retained; final player health/mana are rechecked after increases in maximum health. Fixture restocks remain separate from earned loot.

`Raid.rpc` now retries only an unknown local owner/listener preflight for at most2 real seconds, under any shorter parent deadline. A conflicting listener or changed process identity fails before contact. No sent HTTP/RPC action is replayed. Native Noth trial3 was extracted/cleaned on the original single failed preflight; the same SDK process remained alive. The controlled missing-listener proof sends one read-only native request after reobservation.

Group preparation forces the first required raid-wide refresh, then skips further
recipients only when the current spell/caster/lifetime aura is actually present.
Final recipient-self proof remains required. This avoids repeating Gift, Prayer
or Brilliance for every already-covered member and consuming extra reagents.
Consumable preparation also checks/heals pets again after food stamina changes,
then rests players to restore any mana spent healing them.
If the final read catches a later max-health increase on the same living pet,
one separately recorded healing phase can reconcile it. Missing proof, changed
identity, ordinary damage, or a second failed final read still fails readiness.

Naxx preparation checks at least 1,000 usable matching projectiles in hunter
bags. Gun bullets and bow/crossbow arrows are distinct; unknown weapon or item
metadata fails the check. This inventory gate does not prove equipped ammo
selection or guarantee a whole encounter's supply. Native shot results and
actual ammunition consumption remain separate evidence. Fixture replenishment
is explicit and outside measured combat.

The Noth balcony reset left a full-health, idle ground boss unselectable in the
native observation. His `Reset` removes root but omitted the two flags set by
`StartBalconyPhase`; the source correction removes those flags too. This core
change is not built or installed. The existing runtime can engage through normal
proximity aggro, whose existing `StartGroundPhase` clears both flags. Evidence and
the source-only qualification are in `var/local/naxxramas/noth-reset-source-review.json`.

Native Noth victory and guarded closing are recorded at
`var/local/naxxramas/noth-20261207-034041/victory.json`. The saved count then
advanced to three. Ammunition restoration, owned area-channel cancellation and
the ground execute policy changed together, so no single-change DPS gain is
claimed.

Maexxna's native kill and saved DONE advanced the count to four at
`var/local/naxxramas/maexxna-20261207-041420/victory.json`. All ten were alive
at the boss endpoint. A residual Web Wrap killed Ethelhild during departure;
the original failed closing report is retained and ordinary resurrection is
recorded separately. `closing_issues` and `guarded_loot` now support explicit
encounter aura IDs and a minimum observed health fraction. Callers keep
healing/rescue active while these postconditions are unresolved; no combat flag
or missing NPC object proves that player hazards ended.

The Maexxna controller fixes also distinguish native melee reach from creature
center distance, route long cocoon approaches through validated short legs,
turn before the final facing-sensitive cast check, and reserve Heroism for
Frenzy. These are SDK Lua fixture results, not native Playerbots/LLM evidence.

Long raid buffs now require a remaining lifetime, including group Fortitude/Spirit/Gift/Brilliance and long class armors. Naxxramas preparation selects1200game seconds to cover its900-second attempt plus closing; permanent forms and short abilities retain their own policies. The native expiry record `adoption-health-change.json` explains the failed preservation check without attributing health loss to the new SDK. New focused lifetime coverage and the full367-test raid suite pass.

Heigan's native kill and saved DONE advanced the count to five at
`var/local/naxxramas/heigan-20261207-045426/victory.json`. All ten survived
the fight, guarded loot and hub departure, then saved normally offline.
The controller decoded native eruption game-object animations and phase
packets, bound all46 object GUIDs by entry/position rather than assuming
database spawn IDs equal runtime GUIDs, and retained62 eruption observations.
There was one self-targeted eruption record (a miss with zero damage) and no
native player death; other encounter damage remains separate. Fresh own disease/health
postconditions accepted the new guarded closing path. The source tests and40
actual-SDK mocked policy cases remain separate from this live encounter result.

The first Loatheb attempt failed at334game seconds; the native kill count stayed
at five. `loatheb-20261207-051140/failure-review.json` retains the exact failed
source/report and ordinary recovery. Hammer of the Righteous killed passive
spores through cleave while Fenold retained his boss target. This is distinct
from an incorrect rescue-target selection. The next controller suppresses those
area attacks, uses a non-damaging hunter pull and keeps the ranged kill's native
position checks. Healing precasts are tied to the actual own Necrotic Aura;
Prayer of Healing chooses a native saved subgroup rather than guessing that a
raid-wide party spell reaches all ten.

Failure extraction also needs a bounded survivor postcondition. The new
`raid_postkill.settle_extracted_survivors` retains owned recovery workers until
living actors have no configured residual encounter auras and sufficient native
health. Existing deaths, new deaths, unknown observations and ended workers stay
explicit; it performs no game action itself and never replaces the original
combat error. Callers enable their ordinary recovery/healing policy before the
read-only settling loop. Eight focused cases and the399-test raid suite pass;
The next native Loatheb failure accepted that branch: five genuine survivors
settled at full health with no new death, while the original combat failure and
the priest's Spirit of Redemption remained separate. Evidence is in
`loatheb-20261207-053119/failure-review.json`. A slow-clock regression also
prevents the game-time settling interval being truncated at60wall seconds.

The later Loatheb trial exposed two more consumer gaps. Native Rebirth48477
was refused because reagent44614 was exhausted, despite local cast usability.
`raid_supplies.require_spell_reagents` checks caller-declared, source-verified
known-spell and bag-count requirements without granting items. Normal level80
Naxx preparation enables the Rebirth contract; an actual zero-count negative
check and separately declared20-seed restock/positive check are retained.
Readiness remains distinct from server acceptance of a later request.

Preparatory HoTs can also occupy the global cooldown at a planned precast.
`test_loatheb_gcd.py` reproduces the old missed/late windows and the correction
with a1500ms GCD and observed2784ms Prayer cast duration. The controller leaves
a quiet period before the window, and later source suppresses optional Revenge
cleave as well as paladin cleave around passive spores. Source tests and55
actual-SDK mocked cases pass; live acceptance of this combined revision is
separate. The full shared raid suite now has408passing tests.

The fifth Loatheb attempt reached305,574/6,693,600HP before both tanks were
lost. Eight survivors settled safely; ordinary resurrection/rest retained the
same five completed encounters. Exact failure and native effect totals are in
`loatheb-20261207-063059/failure-review.json`. Added shaman/off-tank healing
and Beacon copies have native heal evidence, but multiple policies changed and
no isolated throughput gain is claimed. A tank changing from damage support to
the active victim must be established by fresh exact boss melee, rather than
the original main/off-tank labels. The next policy requests one bounded native
taunt when the healing-blocked tank is low and its partner is healthy, then
requires fresh melee on that partner before publishing the new active tank.
It preserves native refusals, excludes other-tank victims from automatic
taunt-back, and prevents an observed active tank from starting an off-heal.
The81 actual-SDK mocked cases pass; live handoff acceptance remains pending.

Loatheb's sixth attempt completed natively with all ten alive and no native
death/resurrection events in its measured archive window. The exact native
kill, saved DONE (six total), observed tank handoffs, safe residual-aura closing,
guarded loot, hub departure and normal save are sealed in
`var/local/naxxramas/loatheb-20261207-064747/victory.json`. The first native
taunt missed and is retained as false; a later acknowledged taunt was followed
by actual boss melee on the partner. The native effect/witness acceptance does
not isolate the tank policy from the combined healing, buff and supply setup.

The first Patchwerk trial established distinct native melee/Hateful victims,
then failed when registered room trash joined the fight. Bile Retcher outcomes
killed Eleth/Eadwina; the priest's Spirit of Redemption also remained distinct
from ordinary living survival. Exact failure and ordinary recovery are retained
at `patchwerk-20261207-071015/failure-review.json`.
The instance's encounter-start pull contract covers much more than nearby
spawns. `raid_spawn_clearance.require_spawn_clearance` now checks the caller's
explicit type set against actual `wowbench.creature_spawn` and bound-instance
respawn rows, using a post-query native game-clock horizon plus live-cache
contradictions. The selected39-spawn abomination set is conservative, not a
claim of the minimum set for every core revision. Its native negative check
blocked the uncleared room. Eleven focused cases pass; this checker never
kills or removes creatures.

`raid_companions.require_companion_placement` separately checks permanent pet
identity, life and observed placement. Full health/ability bars did not
establish placement at a rejected outer stage: raw pet movement packets
contained low Z values. Inner patrol-floor staging later observed both pets
beside their owners at height294. The gate labels raw-cache evidence rather
than claiming independent server pose. Nine focused cases and saved native
negative/positive replays pass. Naxx preparation enables it; the combined
shared raid suite passes431checks. Full routes also rejected several outer
points despite positive height queries.

The first ordinary trash window recorded11native kills with ten alive at its
combat endpoint. A later window recorded two more kills, then exposed a Slime
28801/rest loop. Exact owned deadlines ended it early; all ten were freshly
observed alive/quiet in the hub. The original worker-ended report and explicit
controlled-stop receipt are separate. Dry-retreat tests pass10actual-SDK mock
cases, but the next native run exposed repeated selection of the hazardous
route after retreat. The authoritative report is
`abomination-trash-20261207-074351/report.json`; it remains failed. The path
contract/installed-data issue is routed to the SDK owner in
`coordination/naxx-slime-path-blocker.json`. No global water avoidance,
geometry change or new SDK acceptance is claimed.


## Gothik: seventh saved completion

`gothik-20261207-084325/victory.json` records the native16060 kill
(exactGUID17379391231464836277, killerCyneth4) and the normal instance1
DONE state. All ten survived the full wave phase; Cassia died before the boss
kill. The original run remains failed at guarded closing and is not a
continuous-survival success. Ordinary recovery, two residual summon kills,
later guarded looting/departure and normal save are separate evidence in
`gothik-close-20261207-090833/` and `gothik-close-20261207-091331/`.
All ten were restored alive and normally saved offline with7/15 DONE.

Wave targeting now retains a local focus, keeps tanks at the healer rally,
and uses fresh native tank participation for small wave enemies rather than
requiring a three-second white-melee delay for each caster. Known excessive
own threat still holds damage. This is damage permission, not a claim that
selected-target words identify the melee victim. The actual installed teleport
positions are92.35yd apart; assigning one tank to each side and inner caster
positions reduces caster travel to about38.4yd. Native boss melee/direct
ShadowBolt victim outcomes govern handoff acceptance. The matched policies
passed42 actual-SDK mocked cases, separately from live acceptance. An earlier
stale-death interpretation was rejected by a complete timestamp audit; no
proposed native-life cache patch was retained.

The native post-kill failure exposed two separate consumer issues. Standby
roles must be released after a kill and residual summons must receive explicit
targets before guards stop. The cleanup-only mode validates the prior native
kill/report hash and saved instance; it does not replay the completed boss.
After a fresh reconnect the corpse had no observed health word but retained
its exact identity and lootable flag. `guarded_loot(..., native_kill=...)` now
accepts that combination with matching recorded native kill evidence; observed
positive health, mismatched identity, unknown position/flags or absent proof
remain rejected. Unknown health stays explicitly unknown. Thirteen actual-SDK
mock cases and the subsequent native loot pass verify this path.

Repeated buffing also exhausted Symbol of Kings. Naxx preparation now checks
an explicit nine-cast reserve per level80 paladin before any buff actions;
stock additions remain declared fixture replenishment, not earned loot. The
434 shared raid tests pass. The seven saved encounter states and other chats'
services were preserved throughout.

## Razuvious preparation and control work (unfinished)

Seven encounters remain saved DONE; Razuvious is not complete. The rejected
preparation point2794/-3099 lies10.56yd from an installed Razuvious patrol
waypoint. Native boss/understudy attacks during buffs caused a wipe; the original
failure is retained in `20261207-100414/`. Recovery used ordinary corpse runs,
reclaims and resurrection spells, without health or progression restoration.
Buffs now run in the quiet hub before entering the room. The later upper staging
point2820/-3075 passed native floor, full-route and four-yard walk/return checks.

`raid_prepare.lua` now stops on death, combat or unknown idle evidence before
further preparation actions, including mana recovery. Ten actual-SDK mocked
cases and435 shared raid regressions pass. `Scenario.stop` attempts each owned
actor independently, including logout after a task-stop RPC error, and still
requires native offline confirmation before closing the helper. Five focused
failure cases and47 scenario tests pass. One earlier stalled transfer required
closing only the exact owned SDK after independent logout attempts; that is
retained as a fallback, not relabelled as acknowledged normal logout.

The separately staged possessed-unit SDKbe0b19c4 exposes the observed charm,
native grant, replacement bar and control generation. The first live attempt
`razuvious-20261207-102746/` verified both grants and counted Bone Barrier and
Blood Strike outcomes/effects, but stopped at the second tank activation with
all ten extracted alive. A second opening lost Eadwina to one native boss melee;
ordinary resurrection and the original failed report remain separate. A third
bounded attempt stopped with all ten alive. None is a kill or raid-clear claim.

PossessedAI's attack command does not chase. Native follow did move the standby
NPC toward its owner, but its offset is not arrival at the owner's center or
spell-range proof. A natural boss swing also cannot replace a definitely refused
taunt. The controller retains native failed requests, permits one range correction
after fresh contact/approach evidence, and gates the opening on a counted taunt
acknowledgement plus native victim evidence. The separately staged controlled
walking SDK3856514b has now passed eight native route/arrival observations across
both players and renewed control generations. Each retains its transmitted
endpoint, the priest's separate NPC-object observation and an unchanged player
body pose in `razuvious-20261207-113624/controlled-walking-acceptance.json`.
This is movement acceptance, not encounter completion or a dedicated server
movement acknowledgement. That attempt stopped at37% boss health after a handoff
deadline; all ten were extracted alive and fully healed before cleanup.

The first walking consumer had assumed a flat position. The actual
`ControlledPosition` contains unit/generation metadata and a nested `position`;
the corrected consumer validates all three, and the mocks now use that schema.
An on-time counted Taunt acknowledgement receives a separate four-second melee
observation window without extending the twelve-second preparation deadline.
Wrong-epoch, late and future acknowledgements cannot extend it; acknowledgement
alone cannot release damage. Nineteen focused Python methods, including the
coupled four-minute controller simulation, pass;63 actual-SDK mock cases pass.

A later opening demonstrated why walking to a sampled moving boss is insufficient:
Razuvious was about41yd away when the NPC arrived. The attempted fixed intercept
then lost Dunina to a23,187 native melee before Taunt; ordinary resurrection is
retained separately. The current policy stages both defended controllers before
either crystal click, waits for both grants and selects the closer exact observed
NPC for immediate Bone Barrier/Taunt. It does not walk before that native attempt.
A settled native range refusal can authorize only one checked NPC route with
fresh peer arrival. Both tanks' defensive spells must be ready before either
approach starts. These latest opening changes remain pending native acceptance.

The next long attempt established control, but native Cavaliers16163 supplied
Strangulate55314 and Icy Touch55313 while two of them meleed the priest. This
explains the recorded silence refusals without an SDK attribution. The new
Razuvious preflight uses six explicit upper-approach spawn IDs and requires
their native saved respawn times beyond the encounter horizon. The shared
`require_spawn_clearance` now supports an exact static set and explicit spatial
contradiction bounds, preserving missing-health and missing-position unknowns.
Missing selected spawns still fail the gate.

`razuvious-trash-20261207-120753/native-clearance-acceptance.json` retains six
native parent kills and three native Deathcharger Steed29818 kills, all ten
alive on departure, and unchanged saved encounters. Cavaliers dismount these
summons at30% HP; the first live run needed an owned target-configuration update
to finish them. The numeric entry was correct, while an initial commentary label
incorrectly called them Unholy Swords. The source-backed correction is retained
beside the original command record. Future patrol runs include the steeds from
startup in their ordinary target and closing policy.

Repeated recovery/preparation also consumed the druid's Wild Spineleaf44605.
Naxx preparation now checks a complete two-group reserve of Gift, Prayer and
Brilliance reagents before casting, in addition to the prior blessing/rebirth
gates. Inventory additions remain separately declared fixture replenishment.
All443 shared raid tests pass, including exact-spawn scope and reagent failures.


## Razuvious: eighth saved completion

`razuvious-20261207-121530/victory.json` binds Cassia's native party-kill event
to the exact Instructor16061 GUID and saved normal instance1 DONE. All ten
remained alive through the fight, control release, residual-understudy closing,
guarded loot and administrative departure. Normal logout/save is separately
verified in that directory's `normal-save.json`; eight saved completions are
preserved. The paired opening, one peer-verified NPC range correction, repeated
90-second control renewals, scoped patrol gate and revised hunter position all
received native acceptance together; no single-change causal comparison is
claimed. Current staged image is controlled-walking3856514b.


## Horsemen patrol and staging lessons

The lower military approach produced native attacks from Dark Touched Warrior
16156 and Deathchill Servant16390 outside the original pull catalogue. New
`raid_attackers.native_attackers` accepts only a fresh native attack from an exact
observed living creature GUID to an owned member; selected target words and
combat flags alone cannot authorize the extra defensive target. Ten focused
cases pass, and the saved Horsemen failure replays both missing attackers.
The integration received native acceptance in
`horsemen-trash-20261207-133310/native-clearance-acceptance.json`:38 native kills,
including the newly observed attacker families, all ten alive and unchanged
saved encounters. The original failure remains intact; the combined changes
do not establish a single-change throughput comparison.

The Horsemen clearance gate covers all fifteen installed lower military patrol
spawns, with exact future respawn rows and a current boss-room contradiction
scan. A missing-health corpse in the distant corridor remains unknown; it is
outside the declared room scan rather than converted to dead. The eight earned
encounters stay saved. Shared raid verification now passes453 tests.

Pre-pull staging rejected unsupported floor points and a projected path step;
these failures are retained without a combat or completion claim. Corner routes
now include native floor checks and explicit rejected-step geometry in the
private controller evidence. Horsemen policy and composed Lua checks pass14
methods; live mark rotations and four-boss completion remain pending.


Horsemen opening control now has native acceptance in
`horsemen-20261207-132709/report.json`: the separate priority worker submitted
both initial and first-swap taunts while ordinary movement remained active;
exact boss melee confirmed both assigned victims. All ten remained alive when
the back-room movement bound stopped the run. This is a failed encounter with
no Horsemen kill. The first paired swap took16.107game seconds, so the evidence
also retains four-stack overlap; a successful taunt is not the entire rotation.
The back healers' first move included ordinary healing stops. The next candidate
uses an inward Blaumeux arrival point and an explicit30-second swap bound.

Later caster evidence refined that policy. The simultaneous back swap left
Blaumeux without a player in range and produced20 native punishment hits in
`horsemen-20261207-141014/back-swap-coverage-audit.json`. The staged replacement
keeps the old receiver in place until an incoming receiver covers both casters
and a newer native bolt confirms it. The next run recorded no punishment hits,
but stopped at its movement bound. Replay of its original observations accepts
separated actual coverage at+139.595seconds; this does not relabel the old walk
as reaching its requested endpoint. Mark expiry and the next fifth-stack risk
bound each handoff.

Native Hand of Reckoning and Avenger's Shield misses in
`horsemen-20261207-143501/report.json` exercised a safe stop with all ten alive.
The next opening candidate instead requires positive native damage from each
tank's exact assigned single-target spell before returning to the corners.
Request acknowledgment and white attacks cannot substitute for that seed.
Its42 focused checks pass; native opening adoption and Horsemen completion
remain pending.

Two inherited Noth behaviors were unsuitable for explicit Horsemen assignments:
a selected boss could replace an empty target order, and an out-of-combat healer
could follow a departing puller. The private Horsemen composition removes those
fallbacks. Its20 focused checks pass. Original failures, native deaths and
ordinary recoveries are retained; they are not relabeled as uninterrupted raid
survival. A long-window clearance refusal also remains a refusal; a later
shorter trial used its own matching horizon.


The second patrol refresh (`horsemen-trash-20261207-144056`) passed with43 native
kills, all ten alive and all fifteen required respawns more than3190game seconds
away. The declared ammunition/reagent replenishment and position-only checkpoint
remain separate fixture interventions.

Preparation then exposed two expiring paladin seals. They were present at initial
planning but absent after the other buffs finished. `raid_tactics.buff_configs`
now applies its existing long-buff lifetime requirement to Seal of Vengeance and
Seal of Wisdom. All454 shared raid checks pass; fresh native preparation succeeds.
The failed preparation and its target-self aura observations remain retained.

`horsemen-20261207-150424/native-opening-acceptance.json` establishes positive
Heroic Throw and triggered Judgement damage, followed by exact native assigned
tank victims and a completed paired front swap. The encounter still failed.
The later `150957` attempt completed one staged back swap; its second handoff
stopped before the predicted fifth mark with all ten alive. Two new negative
controls exposed reapplying the old-mark entry gate after receiving a new mark;
entry is now authorized once per leg. Further native evidence showed the back
priest choosing itself at62–83% health while the nearby moving shaman was at9–32%.
The private composition permits urgent cross-healing above its protected55%
self-health floor. Transfer release requires the actual25-yard caster coverage
and the exact new recipient's native bolt, rather than distance to an offset
waypoint. The matched private policy currently passes47 focused checks; repeated
handoff and full encounter acceptance remain pending.


The third clearance (`horsemen-trash-20261207-154150`) passed with48 native
kills, all ten alive and a3101-second minimum respawn horizon. Two back-room
handoffs then received native acceptance in `horsemen-20261207-153111/`
`back-repeat-native-acceptance.json`; the front tank died in that encounter and
was ordinarily resurrected. This is not an encounter completion.

The later `horsemen-20261207-161847` evidence exposed two separate healing
problems: patient health came from an older party packet than its range, and
both healers could commit to the same tank before moving away from the other
at18% health. The private composition now selects patient health and range from
the same owned observation, prioritizes the assigned druid tank, and requires
both tanks at80% before returning from a cross-taunt. In `163510`, that gate
correctly stopped the trial before the predicted fifth mark; all ten survived
and were extracted. It did not establish sufficient healing throughput.

The next private candidate adds ordinary Lifebloom maintenance, guarded
Seal-of-Wisdom melee from the measured rear sector, mobile shield defenses,
Vigilance-based observed-cooldown retry after a terminal taunt miss, and explicit
DPS attack/cast holds during group movement. All67 focused policy checks pass.
Native acceptance of these new resource and movement branches remains pending;
rear geometry relative to the tank is not independent native boss-facing proof.
The fourth patrol refresh is running separately before the next encounter.


Later Horsemen tests retain the encounter as unfinished. The inward holding
version (`horsemen-20261207-182557`) completed two front rotations and two
native caster handoffs before Garwin died during the third meeting. Ordinary
closing revived him; the subsequent resurrection tool correctly refused an
already-living target. The original death, failed encounter and later recovery
remain separate observations.

The private controller now orders the paladin's exact successful taunt request
before submitting the warrior's cross-taunt; actual new melee victims still
complete the handoff. One taunt miss cannot by itself order the second tank to
take both bosses. Retry submissions require a terminal miss and a ready native
cooldown, with at most three attempts and all prior outcomes retained. A pending
or timed-out request is never retried. Front entry waits for the old mark to
clear. After corroborated departure from both old mark areas, a separate bounded
movement allowance can finish trailing walks; the spatial and native-victim
checks are revalidated. Damage holds cover the unconfirmed control phases,
rather than every other player's final walk.

Patient-centered area-heal counts replace an instance-wide injury count. The
exact archived controller reproduces choosing Chain Heal for remote injuries;
the new role chooses a direct heal and uses shorter heals while crossing. Native
Beacon copies are present in `182557`; the next candidate uses fresh exact-caster
Beacon proof to select another nearby recipient while preserving both patients'
urgency. Guarded cross-Innervate is also prepared. These last two changes pass
99 focused checks with the other Horsemen cases; their native acceptance is
pending. They do not add spells, alter talents or restore resources directly.

The sixth patrol refresh's floor refusal was a waypoint241.62 versus solid
floor242.96 mismatch, not an unconfigured Horsemen floor interval. The rejection
remains intact. Waiting now holds the current safe position instead of requesting
a needless return to the original camp. The seventh refresh passed22 native
kills with all ten alive and a1000-second preparation margin. Priority rescue
has three acknowledged warrior requests in the earlier failed refresh, with one
following native melee victim observed within four seconds; the other two lack
that independent follow-up in this window. Original reports remain retained.

The Abomination prototype's configured interrupt spells were mistakenly spliced
into a warning callback instead of the actual interrupt worker. Its corrected
worker and optional stationary-camp guards pass seven focused Lua checks,
including the exact old-source failure. Installed SmartAI bindings are retained
in `abomination-interrupt-binding-source.json`. This is source verification only;
the new interrupt and stationary modes have not run natively. Static dry sample
positions do not establish continuous support, current hostile clearance or
successful traversal of a slime channel.


### Horsemen exchange healing and Lifebloom expiry boundary

The `horsemen-20261207-183749` archive records no direct druid tank heal from 124.154s through Garwin's 129.165s death while the assigned healer walked to the meeting point. Terminal melee was 7,406 after a 6,179 hit; Last Stand explicitly expired at 128.964s. Extraction ordinarily revived Garwin, settled the living roster and stopped all ten exact owners; the original failed fight remains failed.

Keeping the two front healers at grounded home positions, within planned native healing range of their respective exchange points, preserved all ten through `horsemen-20261207-184715`; the second exchange still stopped at its observed-mark deadline. Three actual Meteor soakers and both exact native melee handoffs remain mandatory. The low-mana small-heal policy conflicted with the required pre-taunt health threshold; the next source uses large exchange heals and prioritizes a half-health assigned druid tank over nearby area-heal maintenance.

The earlier archive also proves a Lifebloom expiry race: a three-stack aura faded at 72.256s and a successful new cast gained one stack at 72.263s. Requiring three stacks afterward permanently blocked maintenance. The corrected helper retains the original result, recognizes a fresh exact-own-caster one-stack aura with renewed lifetime, records the reset and builds from the observed stack. It refreshes with a 3.5s margin before longer maintenance casts. Unresolved effects still block blind repetition.

The warrior's native read-only capability check confirms Thunder Clap47502 and Demoralizing Shout47437 are known; the old damage rotation cast neither. The next driver attempts missing debuffs only for a nearby front boss with a fresh exact native melee victim on that tank. Spell acknowledgments remain separate from actual applied-aura proof. Combined source tests pass108 cases; native acceptance of these latest changes is pending in `horsemen-20261207-185454`.

Later `185939` evidence confirms actual Thunder Clap and Demoralizing Shout on both front bosses, plus continued Lifebloom maintenance. `192904/role-and-heroism-native-acceptance.json` confirms all ten exact self Heroism auras and native Beacon copies after moving the priest to the front and holy paladin to the back. These encounters remained failed; component acceptance does not establish a kill.

The shared preparation planner now includes 210 game seconds of casting/observation allowance when deciding which long buffs to refresh. Final required lifetimes stay unchanged. The saved `193554` failure contained three buffs just above the planning threshold which aged below it during preparation; an exact replay selects those three extra refreshes, and fresh native preparation passes. All 463 shared raid checks pass, including native glyph packet parsing.

Both tanks had empty glyph slots. Declared fixture items were applied through ordinary native item use, then normally saved: Garwin's Glyph of Taunt property506 and Fenold's Glyph of Righteous Defense property190. Raw native talent packets and saved glyph rows agree; all ten actors' prior talents, spells, skills, equipped gear, money, XP and encounter save were preserved. Evidence is `tank-glyphs-20261207-201235/report.json`. This is not a guaranteed-hit claim.

The exchange supervisor can order the return walk while two exact correlated successful taunts are still positively applied. DPS stays held until both independent native new melee victims are observed. The first native version completed one such overlap in `195456`; its second exchange stopped safely at the mark deadline. The next trial uses separate 60% warrior/70% paladin walk floors under both positive taunts, with an 80% floor if temporary Last Stand health is about to expire. This change remains under native evaluation; it does not weaken the melee-control or mark-exit evidence.

A separate later-phase caster relay now has 134 private Horsemen checks with the existing policies. It splits the front groups, checks fresh mark clearance and measured holding ranges, retains native living-caster bolt coverage, and keeps Consumption escape destinations until actual arrival. Native Consumption damage witnesses a dangerous location; it does not decode the void's center. All new destinations still require native floor and complete-route preflight. This caster revision was composed after `203321` froze its main controller, so that active attempt is not native acceptance of the new relay.

`203321` subsequently completed two native front exchanges, including an early walk with Fenold below the former80% floor, then safely stopped at its second back-handoff deadline with all ten alive. The new Sir receiver stood29.45 yards away while the outgoing receiver kept taking bolts for several seconds. A separately native-route-verified23.4-yard holding point now gives that transfer more separation, while retaining the original opening position for raid-wide Heroism and retaining actual new-recipient bolt proof. No timing improvement is claimed before native adoption.

The read-only caster survey rejected unsupported outward points without moving actors. Its second survey (`horsemen-route-survey-20261207-204106`) verifies the revised sixteen front endpoints and connected return routes. A composed Python-to-Lua regression also exposed a contract omission: `native_victim` did not retain the boss GUID required by the caster damage gate. The producer now includes it; the actual producer/consumer pair is tested, including the old missing-GUID negative control. All135 private checks pass. The subsequent `204504` attempt freezes these policies and passes its full native ordered-route preflight; encounter completion remains pending.

`204504/closer-sir-native-acceptance.json` confirms two completed back handoffs at the revised holding point. That fight instead stopped at the third front deadline after Hand of Reckoning missed. The new fallback uses one distinct Righteous Defense31789 request on Garwin only after a terminal miss, fresh owned peer state, and exact native front attackers consistent with only the desired boss on him. Its acknowledgment does not release the warrior: the expected boss must subsequently melee Fenold. The missed62124 result remains unchanged. A triggered31790 taunt aura plus that independent melee proof may authorize the bounded return walk. Timeouts never authorize the alternate or a repeat. Native capability is confirmed; this branch's live acceptance is pending.

The supervisor and Lua helper also now distinguish Last Stand's12975 cast from its12976 applied aura. Requiring the cast ID in an aura list incorrectly rejected an already active defense. Separate regression cases cover this alias and expiry. The paladin's pre-taunt health floor is75% with all three actual soakers and the warrior's existing50% floor; an archived third-meeting replay reaches75%2.8s before80%. This is a planning replay, not a measured survival benefit. All146 private checks pass, including real Python supervision of the missed-primary/distinct-fallback/native-control sequence. Trial `210035` freezes these changes.

Later Horsemen trials retain separate control, requested movement, arrival and mark-exit proof. After both exact native new melee victims are established, the controlled return can start at50% warrior/60% paladin health; expiring Last Stand still requires80%. Trial `220127` stopped with all ten alive, both new victims confirmed and both tanks about4.5 yards from home. The next source permits at most one extra game second solely for an already moving final step within8 yards, with fresh control, health, three Meteor soakers, no fifth mark and sufficient observed mark lifetime. All172 private checks pass; this final-step allowance remains pending native acceptance.

The tenth ordinary patrol refresh killed34 enemies and verified2943 game seconds of clearance (`horsemen-trash-20261207-211736`). The full encounter still requires a fresh710-second clearance horizon. After source changes, the driver still validates that horizon before pulling.

Beorn's Water Shield originally lost all three charges long before a generic30-second maintenance throttle allowed replacement. A retained-request helper now observes the exact own aura, treats pending results separately and never repeats an unresolved request. Native `214442` confirms renewed Shield and substantial remaining mana; it is not an isolated throughput comparison. Back handoffs additionally select Holy Light for an injured partner below70% while the exchange is active and paladin mana is at least35%, preserving native range/LOS and request correlation. Live acceptance of that stressed branch remains pending.

Two already carried earned epics were equipped through ordinary native item requests in `214313`: Cyneth's39310 increased observed spell power and healing by17; Beorn's39391 increased both by8. Permanent equip spells explain bonuses omitted by the raw item-stat summaries. Stable native observations confirm the retained items. The first probe's pending-request parsing error (`214042`) remains preserved; polling now requires an explicit boolean outcome, so a pending handle cannot trigger premature undo. Post-equipment missing health was restored ordinarily before the next pull; no health or progression fields were edited.

`221421` stopped at its third back deadline with all ten alive. Both players had already left their old caster's50-yard area; fresh exact native bolts hit the intended new recipients, and the new Lady receiver was at12.17 yards while its last movement tick remained active. The original supervisor rejected this same endpoint before evaluating those facts. A regression reproduces that failure. The corrected supervisor allows at most five game seconds to observe motion stop only after fresh separated poses, exact recent native recipients, sufficient health and a known safe remaining mark lifetime. An unfinished crossing, unknown/stale evidence, fifth mark or approaching fifth retains the original stop. All177 private checks pass, including the absence of a new bolt obligation for a separately native-killed caster; native completion acceptance of this boundary correction is pending.

The shared spawn-clearance report now distinguishes `required_remaining_game_seconds` from `earliest_remaining_game_seconds`; the older threshold field remains compatible. The observed minimum stays unknown when any required respawn row is missing, unknown, malformed or duplicated. A positive live contradiction still fails clearance independently of the persisted times. All47 focused clearance checks pass. Exact saved-native replay (`clearance-remaining-native-replay.json`) reports the original710-second requirement versus842.123 seconds actually remaining, with the same acceptance result; that replay does not establish current clearance.

The eleventh ordinary refresh (`horsemen-trash-20261207-222318`) passed with38 native kills, all ten alive and2835.294 game seconds remaining. The following Horsemen source has185 focused checks. A full healer-body replay exposed unconditional returns after locally unavailable emergency heals, preventing the existing Innervate fallback; it also reproduced submitting Nourish immediately after a submitted false Swiftmend result. The corrected branches distinguish local readiness refusal from a submitted request, with the actual cast adapter covered. This is a verified control-flow defect, not a claim that an out-of-mana deadlock caused the preceding mark-deadline stop. Native acceptance remains pending.

The extended file-only Abomination survey uses installed solid collision and static harmful-liquid samples. Fourteen proposed camps cover38 static spawns; the last spawn has a conditional nearby candidate after independently clearing128068. All camps retain live floor/liquid/LOS/pull checks as prerequisites. Neither sampled footprints nor these candidate points establish connected safe traversal, current patrol clearance or successful combat. Evidence remains under `abomination-dry-search/extended-*` and `conditional-island-candidates.json`.

Normal Snapper Extreme food now has a scoped Horsemen preparation helper. Installed item42996/trigger57360 gives40 melee/ranged/spell hit rating and the same40-stamina food component, replacing Blackened Dragonfin's agility component. Native `horsemen-hit-food-20261207-224825/report.json` confirms both tanks' melee/spell ratings65→105 and unchanged raw defense691/697 in two settled observations. The food was ordinarily consumed after its explicitly declared fixture supply; encounter saves were preserved. This verifies the observed rating change, not a hit cap, mitigation increase or encounter benefit.

Trial `224842` stopped before the second cross-taunt: both tanks were at their meeting points and each had three actual soakers, but Garwin was6813/31176 and Fenold14149/27254. All ten were ordinarily extracted and settled. Native Nourish starts/completions were interleaved with own Revitalize completions. Exact385 SDK source reproduced an unrelated zero-GCD proc clearing the active cast marker, followed by the original cast completion restarting1500ms of GCD (`gcd-proc-audit/old-execution.json`). The source-owner correction/build is tracked by `coordination/naxx-gcd-proc-interleaving.json`. Native ordering matches that defect; attribution of every healing gap or encounter outcome remains qualified.

The same failed meeting exposed a separate consumer hold: arrived tanks retained forced movement while waiting for their peers or health, so their ordinary attacks and debuff upkeep could not resume. The real Python supervisor regression fails against that source. Release now follows each actor's actual arrival, retaining the coordinated damage hold and no-chase guards. The priority mitigation worker remains available while ordinary actions are held, and yields ownership to the ordinary tank role once actions resume. All188 Horsemen checks pass; this latest composition awaits native adoption with the corrected SDK.

The narrow SDK correction is source/build qualified over exact385; candidate276c70ed…528a8 inherits its controlled and ballistic movement unchanged. Native `gcd-native-smoke-20261207-231318/report.json` pins PID35304/creation identity and exact image bytes. It uses original exports and ordinary friendly self-heals, with four real passive-proc interleavings across Nourish casts. All six Nourish requests succeed and have zero observed cooldown after their original GCD windows. Exact-owner cleanup and ordinary mana rest pass; encounter saves are unchanged. This verifies the corrected native boundary; the next Horsemen encounter is a separate outcome test.


### Single Horsemen taunt owner and combined future SDK

`horsemen-20261207-231452` reached the second exchange with both tanks healthy,
then retained a terminal `dont_report` refusal. The archive separates warrior
request613 (successful ordinary rescue Taunt) from coordinated request630
(same target, refused). The ordinary role is now prevented from issuing rescue
Taunt while the coordinated exchange owns it; rescue remains enabled outside
that exchange. Actual new native melee victims remain mandatory.191 focused
Horsemen methods pass, including wrong-image refusal before gameplay; the new
encounter outcome is pending. The previous failed report is preserved.

The private Abomination integration combines exact GCD276 with the published
liquid48 changes. It passes the actual installed slime-route audit, GCD
regressions,884 broad pass events (52 optional skips), four core contracts,
registry, vet and Windows build with immutable inputs. Candidate
`cfaacb113934e13005424ec60306f885f2a0f21fd7c6e6108e173887562a5bcd`
has not executed; it neither changes the active Horsemen image nor includes
SDK017. Inherited parent formatting differences are retained and recorded,
while all thirteen integration changes are formatted. Native dry-movement,
cast and harmful-leg refusal checks remain required before future adoption.

The installed Horsemen source schedules Berserk at ten minutes. The current
fight budget remains590 game seconds; it has not been extended beyond enrage.


### Exchange patient priority and self-buff request targets

`horsemen-20261207-235551` completed two front exchanges and retained both
initial-miss/retry outcomes. The third stopped before a fifth mark, with all ten
alive. Its return started with2.128seconds left to the original deadline; the
tanks still had approximately14/11yards to walk at the stop. The conditional
one-second final-step gate correctly refused that remaining distance. Ordinary
extraction/settling passed. No kill or relaxed deadline is claimed.

During the exchange, the priest's group-heal/maintenance priority postponed a
reachable assigned tank. The role now attempts a direct assigned-tank heal
before group maintenance during the exchange, after existing critical-patient
triage. Local refusal can fall through; a submitted request cannot cascade into
another spell. Health floors and mark limits remain unchanged.

The rogue cast no Slice and Dice in that native window. Both saved ranks are
present. Installed Spell.dbc5171/6774 have an enemy-target dummy effect and a
caster-target buff effect; the SDK's existing installed-data test already
models the required enemy combo target. The consumer incorrectly used self for
both aura lookup and cast. It now checks the self aura but requests the finisher
on the exact current enemy combo target.202 focused Horsemen methods pass,
including old-role negative controls. Native acceptance of both changes is
pending in `horsemen-20261208-000811` on exact GCD276.


### Native Slice acceptance and rejected HoT observation recovery

`horsemen-20261208-000811` completed five front exchanges, then stopped the fifth
back handoff at its original coverage/mark deadline. All ten were alive and
ordinary extraction/settling passed. The two melee bosses were176736/195982HP;
no kill was recorded. The own-rogue archive contains repeated6774 completions
with the exact enemy and self in `hit_targets`, followed by exact-own-caster
self aura gains. This accepts the Slice target correction without attributing
a damage-rate change to it alone.

The druid's last Lifebloom refresh returned terminal `not_ready`. Its helper
then waited permanently for that failed attempt's new aura, even after the old
aura expired; only nine native Lifebloom starts were recorded versus57Nourish
starts. The original result remains false. The repaired helper retires this
specific rejected wait only after a fresh owned snapshot at least one second
after submission and zero observed cooldown. Normal cast readiness still gates
the next attempt; unknown/timeout outcomes do not permit a retry. The native
replay and exact archived helper negative control are included in207 passing
Horsemen methods. New live recovery remains pending.

The back handoff's distinct precautionary middle step now moves toward the
incoming Lady assignment rather than back toward the outgoing Sir assignment.
Both planned caster coverage radii remain41.5yards, and a fresh native bolt on
the incoming Sir receiver is still mandatory before releasing the final walk.
This shortens that final walk without extending the mark deadline. Full native
floor/ordered-route validation must pass before any trial uses the new points.


### Correct fixed equipped-effect kit scoring and healer fixtures

The sustained Horsemen windows exhausted both front healers' mana. The shared
kit generator previously selected only item-template stat columns; permanent
on-equip spell power/healing/regen was absent from its score. The generator now
reads the installed strict3.3.5 Spell/Duration layouts and scores supported
unconditional self auras. Healing and magic damage remain distinct, paired
spell-power auras count once, and proc/use/conditional effects stay unscored.
Raid exclusions, quality/level caps, class/race/skill/reputation eligibility and
heroic-source traversal are unchanged. Missing/changed DBC metadata fails
explicitly. Native-world loadout/scenario tests, focused installed-data and
conditional-effect regressions, vet and a separate scenario build pass.

Read-only old/new native-world previews are retained in
`var/local/naxxramas/sustain-kitgen/`. A reviewed rare<=200 fixture correction
was applied through declared item additions and ordinary equip requests.
Tanks, physical characters, earned epics, old items and progression are kept.
Priest/shaman choices use only already-known weapon families. Mage/warlock
replacements additionally retain each replaced item's haste/hit. The first
application's shoulder/shoulders token mismatch caused an explicit refusal;
its rollback restored the original gear before the corrected run.
`sustain-gear-20261208-005117/report.json` verifies native equipment and positive
power observations. Those interval attribute deltas are not controlled
gear-only comparisons; fresh preparation afterward verifies all ten full.

A separate fresh-buff old/new druid weapon comparison measures exactly76 more
native spell power (355 fixed versus279 raw), with matching long buffs and
restored final equipment/save. Evidence:
`sustain-kitgen/native-fixed-bonus-acceptance.json`.

First-major glyphs were then applied to previously empty saved allocations by
ordinary item use: Nourish673, Seal of Wisdom199 and Flash Heal255. Native talent
packets and a normal saved logout independently verify all three in
`healer-glyphs-20261208-011147/report.json`; prior talent/equipment/progression
queries match. Earlier item count/metadata preflight failures are retained.
A count can precede metadata, and item `usable` describes equipping: a glyph's
'not equippable' flag does not reject its valid use spell. The SDK item guide
now states that distinction. No glyph request was repeated on unknown effect.

The next source has209 focused Horsemen methods passing, including the verified
Slice target in military trash and both Abomination drivers. A native military
refresh now requests1200seconds of clearance: enough for the forthcoming
bounded590-second encounter plus preparation/staging/closing; the encounter's
fresh710-second clearance requirement is unchanged. The roster's new kit and
glyphs have not yet produced a Horsemen kill.


The thirteenth military refresh stopped before the boss after native Whirlwind
55267 repeatedly hit ranged support inside the melee pack. Ordinary owned
resurrection during cleanup restored both casualties; no boss state changed.
The next clearance source keeps ranged followers23yd behind the tank, checks
full routes to a separated support point when Dark Touched Warriors are close,
and prioritizes those already-engaged warriors. Tank advance steps are6yd.
The28 trash checks and7 Slice target checks pass; native acceptance of the
spacing is pending. Original failure and exact damage rows are retained in
`horsemen-trash-20261208-011534/whirlwind-finding.json`.

The corrected native military trial completed19kills with no recorded deaths
and all ten alive in426samples. The priest received no recorded Whirlwind
damage; other actors still have explicitly retained hits. Full-route separated
arrivals are recorded in `horsemen-trash-20261208-013506/spacing-native-acceptance.json`.
This is functional acceptance; different packs/phases prevent a controlled
single-change damage comparison. The raid is preparing for its next Horsemen
trial with the corrected kits and glyphs.

The subsequent prepared Horsemen trial stopped after Baron twice meleed the
hunter. The old opening release used tank melee recorded4.3seconds earlier,
while the boss was still approaching the holding point; the paladin's later
threat casts had no landed damage. A new barrier arms tank attacks only from
fresh holding-point melee, holds DPS until two separated positive heavy-threat
hits and a later exact native tank victim, and forbids pursuit during that
seed. Leaving the holding point invalidates its proof. The opening remains
bounded45game seconds and refuses a fourth front mark. All221Horsemen methods
pass, including the saved failed-opening replay and real Python supervisor.
Native acceptance is pending. The hunter's later ordinary resurrection is
retained separately from the failed combat endpoint.

The new holding-point opening gate passed natively in015659: two positive
heavy hits from each exact tank precede later exact boss melee victims. All
ten remained alive through283combat seconds; the seventh exchange then stopped
at its mark budget with both front bosses near11%HP. No new kill or savedDONE
is claimed. The priest had111664 Greater Heal overhealing versus230605effective
healing; observed glyphed Flash Heals had37028effective and no reported overheal.
The next source uses Flash Heal at moderate>=60%health injuries and keeps the
larger heal for45�60%health, with emergency triage unchanged. All223Horsemen
methods pass. This spell-policy change is pending native acceptance. Native
patrol respawns now need refreshing;900seconds at clearance plus the unchanged
fresh710-second encounter gate bounds the next prepared trial.

A later native31789 friendly root succeeded while triggered31790 explicitly
missed Thane. The previous recovery then waited indefinitely for alternate
control even after Hand of Reckoning's native cooldown ended. The correction
permits only a bounded primary retry after a terminal successful root and a
later fresh exact boss swing still on the peer, at least3.5game seconds after
observing the root result. Original primary/alternate outcomes remain intact;
unknown or timeout results never authorize a retry. All236Horsemen tests pass,
including the archived old-source stall control; native retry acceptance is
pending (`horsemen-20261208-022719/taunt-root-child-evidence.json`).

Ordinary food can also time out before a later full typed health observation.
The shared rest phase now observes its independent desired health/mana state
for up to15game seconds after explicit timeout variants, without reusing the
item or changing the false request result. Owner change, combat, death,
unknown stats and non-timeout refusals still fail. Ten Lua5.1,26preparation and
44buff checks pass; exact late native branch acceptance is pending. Delivery:
`rest-timeout-fix/delivery.json`. Failed pre-pull pipelines now attempt bounded
owned retreat, preserve their primary failure, and refuse active/foreign
controllers; five containment regressions pass. Fresh clearance cycles prepare
in the hub before entering uncleared military space.


Later Horsemen iteration evidence
--------------------------------

The native040741 opening exposed a consumer-history defect: the supervisor
selected the oldest pair of heavy hits in its cache and then rejected that
pair as stale, hiding a newer valid pair. The corrected query selects the
newest pair already followed by exact native tank melee, with the original
holding-point, age, separated-hit, mark and45-second bounds. The archived
input replays old=false/new=true at68.759 seconds. Native042407 subsequently
passed that opening; its later fifth-exchange stop remains a distinct failure.

The front formation now has an explicit optional paladin-front assignment;
the back priest and front paladin were observed working in033716 and042407.
The latter207.941-second window had no deaths or kills, but both front healers
neared empty mana. Its native healing ledger retains434443 effective/437165
overhealing from Eleth and464898 effective/291521 overhealing from Eadwina.
The next declared policy uses Flash of Light for moderate injuries, retaining
Holy Light for critical injuries and the exchange's assigned-tank health gate.
The druid uses one Lifebloom stack and lets its observed expiry/bloom occur
before reapplying. Source tests pass; no native benefit or kill is inferred.

A later military refresh044631 lost Dunina to Strangulate and terminal Icy
Touch. All three healers retained full mana while their native checks repeatedly
refused line of sight at approximately28 yards. Range alone did not establish
healing access. The private correction permits a six-yard reposition only from
an explicit line-of-sight refusal and a fresh owned injured patient, on a full
verified route with matching floor and no entry into observed Whirlwind areas.
It allows at most three steps per15-game-second episode and retains actual
arrival and the later native readiness check separately. Ten focused Lua cases
and fourteen existing spacing cases pass. Native acceptance is pending; the
failed endpoint and subsequent ordinary resurrection/owned cleanup are intact.
Evidence: var/local/naxxramas/trash-healer-los-delivery.json.

The optional cleared-room handoff keeps defense/healing active until the raid
regroups at camp, repeats the full patrol horizon check, confirms living idle
GUID/owner-bound observations and receives every exact task-stop acknowledgment.
It leaves clients in the same map/process, allowing preparation to reuse their
observed corpse state. The default hub departure is unchanged. This warm-client
handoff and the new healer efficiency rules remain pending a successful native
cycle; finite source tests do not establish either gameplay outcome. The latest
Horsemen source gate contains280 passing methods, with the24 new/existing trash
LoS/spacing checks recorded separately.


### Safe idle staging and combined Abomination image

The last Horsemen attempt (20261208-052736) stopped at its fourth back handoff
with all ten restored alive. Optional shaman totems consumed healing/movement
time during the exchange. The new guard suppresses those utility casts during
handoffs or injury;284 Horsemen checks pass. Its next native fight is pending.
No runtime clock correction was made: the initial clock hypothesis came from
an incorrectly timestamped diagnostic, while the real runner already uses the
latest actor timestamp.

An unsafe position-only Abomination camp was a staging error: the chosen dry
point was exactly a Living Monstrosity spawn. Six players died before an idle
withdrawal; all six were ordinarily resurrected in raid-recovery-20261208-054824.
No health, encounter or respawn values were changed. The checkpoint now checks
all static spawns within75yd and requires future bound respawns before logout
or position writes. Only four exact source-qualified passive critter templates
and the existing narrowly qualified military camp have exceptions. Eight
focused cases pass. The actual unsafe-camp negative control preserved actors
and SDK identity; guarded Maexxna and central-entrance native checkpoints passed.
This preflight does not claim complete live patrol visibility.

CFA image cfaacb113934e13005424ec60306f885f2a0f21fd7c6e6108e173887562a5bcd
now has separately passed native cache/short dry-walk, real GCD/proc-interleaving,
and query-only harmful-liquid refusal checks. The entrance route refused exact
entry20/kind3 on leg1 without moving anyone. An earlier full smoke failed its
separate westward local-walk geometry prerequisite and remains failed. These
results do not prove safe traversal of every slime channel or SDK017 support.
Exact receipts are in abomination-sdk-native-acceptance.json. Phase supervision
now inspects exact created task IDs; an archived failed task can no longer
cancel a new test before it runs. Five failure-path cases and later native
checks cover that fix. Declared fixture supply replenishment is separate from
read-only readiness and ordinary consumption; it includes compatible ammo,
water, role reagents, flasks and stat food. Earned loot and progression remain.


### Native item-target encoding and Abomination defensive findings

Ordinary poison application now has exact native proof on Dunina's original
weapons: InstantPoisonIX3769 and DeadlyPoisonIX3771 each produced both the
caster/weapon enchant log and the item-bound3600-second duration message.
Normal logout persisted those temporary enchants. Raw client.send remains
unconfirmed/false; its result was never relabelled acknowledged. The first
metadata-only attempt sent no application and is retained separately.

The SDK's existing writeTarget helper emitted UNIT0x2 for carried item GUIDs.
The real old-source regression fails both item cases; the corrected source
emits ITEM0x10 for high word0x4000 and preserves self/unit/gameobject behavior.
Four focused session tests pass. This is source qualification, with no new
image built or selected; native packet/effect evidence and typed-API execution
remain distinct. Delivery is item-target-encoding-delivery.json.

The first new Abomination clear(062656) killed five enemies before two deaths
from EmbalmingSlime16024. Sixteen actually observed static Slimes were excluded
by the old engaged-target list. The next revision includes them plus GUID-bound
fresh incoming-attack defense and exact-victim tank rescue. Its six-kill retry
(063809) then lost Garwin; all three ranged area casters repeatedly received
native line_of_sight refusals. Ordinary extraction/resurrection restored ten.
The new controller therefore requires healing access before further idle
advance and uses an advisory LoS vantage only after a separate verified
liquid-safe route and actual arrival. Its first native trial stopped before
combat on a too-strict projection bound. Separate fresh observation proves all
ten living/quiet in the hub; the original failed settling report is preserved.
The inspected path was verified/clear with0.9056yd vertical-only residual.
A qualified vertical exception now matches the1.25yd actual-arrival bound;
unknown, horizontal, harmful-liquid and partial paths remain refused. Positive
native acceptance of this latest composition is pending. Repeated direct-goal
liquid refusals also now select other declared goals after two outcomes instead
of retrying the same blocked route indefinitely.

WaterShield was present with6.5seconds left at planning and expired during
other buffs. Its preparation policy now has a separate30-second postcondition
plus the existing210-second planning margin, fitting its600-second duration.
All45 buff regressions and a later native preparation pass. The long-buff
minimum is not imposed on this shorter aura.


### Prepared abomination camps and patrol-aware planning

The newer ordinary clears include paired tank/ranged camps, with native role
casts and kills, while placement itself remains explicitly administrative.
Reports keep all original failed attempts. A passed hub recovery does not turn
a failed combat or incomplete settling observation into a pass.

The central Slime-pack staging error is now caught before destination or actor
writes. Solid floor alone did not make that placement safe. A separate native
failure exposed a real policy conflict: six fresh 24-yard escape proposals
were all rejected solely by a ten-yard stationary-camp limit. An explicit
emergency-retreat option now allows only bounded 30-yard cloud escapes after
fresh native solid floor, a complete liquid-safe route and actual arrival;
ordinary camp movement limits remain. Later native checks still correctly
refused harmful-liquid routes, so escape benefit is not yet established.

A native partial navmesh prefix with floor_valid=true was independently checked
with exact CFA walking preparation and still crossed harmful liquid. Neither
that prefix nor the proposed endpoint was accepted as a safe walk. Details:
var/local/naxxramas/slime-escape-geometry/routes.json and
var/local/workstreams/coordination/raid-slime-route-prefix.json.

The Belchers patrol far beyond their static spawn coordinates. Camp coverage
now uses current realm-qualified installed waypoint rows for declared patrols,
retains separately cleared escape-route prerequisites, and fails missing
patrol data. The corridor mode covers exactly nine installed spawn IDs and
labels that scope separately from whole-room clearance. Ninety focused
abomination methods pass. Native acceptance of the southern-patrol composition
is pending.

Guarded native quiet staging now reuses the exact live owned CFA process,
retains the existing 75-yard/330-game-second static staging preflight, and
independently confirms all ten positions, identities, life/combat state and
unchanged saved instance. It avoids repeated reconnects without claiming
ordinary travel. Native reports include warm-checkpoint-20261208-094308 and
warm-checkpoint-20261208-095359.

Patchwerk's pending opening now assembles both tanks on checked routes before
assigning its target, with ranged characters behind them. Twenty-one policy
methods pass; live boss acceptance is pending. The global trash preflight now
covers the actual pull/publication window and is repeated after formation.
The native source links living room trash only at the IN_PROGRESS transition;
a remote later respawn does not invoke that transition again. Quiet local
staging, all registered spawns dead at pull, actual movement guards and the
pre-Berserk combat deadline remain separate. Exact source receipt:
var/local/naxxramas/patchwerk-pull-window-contract.json. No native encounter,
respawn, health or equipment writes were used for these changes.

Rest completion now requires one game second of stable full typed resources, with recorded observations and explicit failure at the bounded deadline. One food/drink request each may react to a later deficit; terminal item failures remain separate. Native full preparation passed at 20261208-110153; 25 rest and 13 consumable checks passed. The prior Fenold postcondition discrepancy is retained without claiming its unobserved cause. Receipt: var/local/naxxramas/rest-resource-settling-20261208/delivery.json.

A newly recreated Sludge Belcher corpse omitted its zero health field and blocked the final Patchwerk pre-pull gate despite valid saved respawns. Default unknown-life refusal remains. The Patchwerk caller can now bind an exact native death from its current per-launch process archive, at most300game seconds old, alongside the future respawn gate; observed positive/invalid health still refuses and missing health is never filled with zero. Exact failed snapshot replay passes with one native corpse witness; 22 clearance and22 Patchwerk checks pass. Original failed no-pull report and receipt: var/local/naxxramas/corpse-clearance-delivery.json.

Additional abomination learnings: local camp completion can match recent exact native deaths for missing-health corpses only after reading the installed minimum respawn delay (3600game seconds; instanceable maps exclude dynamic scaling). Missing health is retained; positive/invalid life still blocks. The actual 114415 Slime retreat failed because accepted projection1.17yd conflicted with requested0.5yd walk tolerance despite the existing1.5yd final proof. Request tolerance now matches1.5, with actual/dry-route guards unchanged; native retry pending. 106trash methods pass, including old-source controls and saved-native replays. See local-camp-corpse-delivery.json and slime-projection-arrival-delivery.json under var/local/naxxramas. No SDK or core binary change.


Paid repair observation: vendor.repair formerly failed at the first 1.5-second
observation even though its request budget was five seconds. Native raid evidence
retains that false outcome separately from a later fully repaired, lower-gold
state. The source now observes until completion or the original five-second
bound, preserving partial repair evidence at expiry. Focused old-policy control
fails and corrected checks pass; the active CFA executable is unchanged.
Evidence: var/local/naxxramas/repair-observation-20261208/delivery.json.


Grobbulus preparation follow-up: Patchwerk is saved DONE (9/15). Ordinary natural Giant respawns are cleared through the armed Hub-prepared fixture, preserving the75-yard unarmed staging guard. Exact current native pet placement, full native floor/routes, ownership, required workers and normal ending remain mandatory. The first native boss cloud exposed a center-radial escape error; its correction now uses the actual cloud vector and bounded validated alternatives. Missing corpse health remains unknown; an exact native kill plus future saved respawn can identify it, and an optional longer witness window requires complete installed respawn delays strictly longer than the window. Evidence and qualifications: var/local/naxxramas/grobbulus-learning-delivery-20261208/delivery.json.

Grobbulus cloud planning uses observed UNIT_FIELD_COMBATREACH word66 plus installed .25yd/s growth, player/arrival/cache margin and complete-route travel forecasting. Missing/stale receipt data retains25yd full-lifetime fallback. LastSeen is object-cache receipt, not per-field wire time. Archived162419 replay decodes four positive native cloud sizes from both observers; fresh combat acceptance remains pending. Current nearby-slime policy uses stationary rogue melee and hunter boss fallback below8yd; native Throw/equipped_item_class and shot/too_close refusals remain retained.


Grobbulus follow-up (saved progress remains9/15): exact native boss white-melee
and two landed active threat abilities, including Shield Slam, now release DPS;
white avoidance, passive reflect and selected-target words do not. Subsequent
openings kept ten alive. Injection returns can use short native-verified bends,
and drop ordering now considers both outward and projected return clearances
within the existing trailing sector. A stale cache receipt no longer erases an
earlier valid stationary cloud-size measurement: its original observed_ms is
retained and the installed .25yd/s model grows conservatively, capped25yd.
Current marker presence is required; no lifetime or zero-health inference is
made. Unknown markers still use25yd. All native path/floor/actual arrival/live
checks remain. LastSeen uses simtime.Now, matching Lua game time, while retaining
the cache-receipt versus per-field/wire-time qualification. Seventy focused
checks and31actual SDK sandbox cases pass. Native66s evidence includes projected
models for seven clouds with all ten extracted alive; no boss completion is
claimed. Return-aware selection remains pending live acceptance. Evidence:
var/local/naxxramas/grobbulus-growing-cloud-delivery/return-selection-ready.json.

Grobbulus continuation: all ten were extracted alive from the 20:41 and 20:50 UTC attempts; saved completion remains9/15. Verified controller defects: an initial measured-cloud escape was declared complete before clearing the growing whole-route envelope; reinjection capped candidate indices before filtering points that cannot fit the remaining aura. Corrections preserve native route/floor/live/arrival checks, the same original aura deadline, and at most eight fitting path candidates. Exact saved own-cloud polyline and reinjection-field negative controls now pass after failing the frozen prior source. 98 focused unittest events and41 actual SDK mocked-gameplay cases pass; native acceptance remains pending. Records: var/local/naxxramas/grobbulus-growing-cloud-delivery/growing-escape-ready.json and reinjection-budget-ready.json. No boss completion is inferred from sandbox or safe extraction.

Grobbulus controller follow-up: the existing two-second forecast reserve now also qualifies the route origin for an outward escape, rather than rejecting its first native vertex. A known retained33447/43185 health potion may settle up to one game second before reusing stationary hazard quiescence; unrelated or persistent casting remains a stop. One ordinary item request per actor/attempt is retained, including false or pending outcomes. Native prior-run heals are4703 on Branwyn and3827 on Ethelhild; no boss kill is inferred.120focused test events and46actual SDK sandbox cases pass. Evidence: var/local/naxxramas/grobbulus-growing-cloud-delivery/potion-settling-ready.json and potion-native-acceptance.json. The next attempt follows ordinary natural chamber respawns.

Grobbulus moving-camp continuation: five native MT cloudsteps and multiple fully verified camp follows completed in trial225732; a new injection interrupted an owned follow. The exact-camp return later failed native cloud checks. All ten were extracted alive and saved progress remains9/15. A bounded alternate support-position policy passes137local methods/57SDK sandboxcases; its native acceptance remains pending. This is consumer strategy work, not an SDK/core cause claim.

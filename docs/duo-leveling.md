# Leveling the original warrior and mage

`scripts/duo_leveling.py` drives **Leeroywar** and **Leeroymage** on their existing
accounts. It uses ordinary movement, party combat, quest rewards, loot and rest.
It does not grant XP or items, change GM levels, restart services, or control the
separate raid and leveling scenarios.

```powershell
python scripts/duo_leveling.py --goal-level 5 --minutes 90
python scripts/duo_leveling.py --goal-level 10 --minutes 720
python scripts/duo_leveling.py --goal-level 12 --minutes 720
python scripts/duo_leveling.py --goal-level 14 --minutes 720
python scripts/duo_leveling.py --goal-level 16 --minutes 720
python scripts/duo_leveling.py --goal-level 18 --minutes 720
python scripts/duo_leveling.py --goal-level 20 --minutes 720
python scripts/duo_leveling.py status
python scripts/duo_leveling.py stop
```

The realm and the two grouped characters must already be running. Add
`--instance <name>` for another existing local realm. The default checkpoint is
level 5 for both characters, with a 90-minute ceiling. This is an early-level
Northshire, Elwynn and Westfall controller, accepting checkpoints through level 20 and a
wall-time ceiling of up to 1,440 minutes. It does not implement the full
level-60 journey. Both original characters have reached20 through ordinary
play and are healthy in Goldshire. Fresh native and normally saved level, XP,
health, position, relevant class spells and earned talent ranks agree in
`var/local/duo-leveling/level20-checkpoint.json`. Both have no unspent talent
points. The level18 and earlier checkpoint files remain historical evidence.
During the earlier level14 capacity handoff, both characters logged out
normally and their idle SDK closed only after both saved rows were offline;
the world and both viewers stayed running. That completed handoff is retained
in `var/local/duo-leveling/level14-capacity-parking.json`.
The first People's Militia quest is rewarded for both characters. A Stormwind
training trip completed the warrior's class chain (1638, 1639, 1640, 1665),
with Bartleby surrendering alive and native observations confirming Defensive
Stance, Taunt and Sunder Armor. The solo challenge helper checks quest credit
after yielded actions, stops on surrender, and fails if credit remains absent
after a bounded wait. Class quest helpers accept an explicit character subset.
The camp boundary retains the exact blocking creature GUIDs. If no requested
quest target is available, the hunter may clear one of those freshly observed
blockers under all ordinary pull rules, recover and retry the same camp. It
keeps other nearby creatures in the density check and records this as a blocker
attempt, without claiming quest progress.
An exact route blocker may be cleared even after it stops giving XP. The XP
floor still applies to ordinary farming. Stronger nearby normal assistants
also reject new pulls until both characters reach the required level.
That farming floor is a conservative controller rule, not the server's exact
zero-XP boundary: a level9 Rusty Harvest Golem still awarded XP at level13.
The courier flight also exposed a cost discrepancy in the existing SDK:
`flights.map` and the completed flight reported 110 copper while the observed
balance fell by 99. Preserve the nominal cost and actual balance change separately.

The route covers the three Marshal McBride kobold errands, the prerequisite
introduction and Eagan's wolf-pelt quest, class letters and affordable training,
the Defias bandanna quest and Garrick Padfoot's bounty. Already rewarded quests
are skipped when resuming. Fight selection uses
the lower party level, requires visibility to living party members, and avoids elites,
critters, other players' tags and unusable targets. The characters stop movement
before turning, use observed cast and attack results, loot, and recover health
and mana between pulls. It checks armor upgrades, sells gray loot and repairs
at a normal vendor before full bags block quest loot. Failed targets receive a
temporary exclusion. Further grinding uses kobolds and Defias rather than
remaining indefinitely among trivial starting wolves.

The extended route collects Milly's grapes, delivers her manifest upstairs in
the abbey, and walks to Goldshire. It adds the Stonefield/Maclure errands,
Fargodeep and Jasperlode exploration, kobold items, Crystal Lake kelp and the
eastern frontier quests. Static quest endpoints come from the local `azworld`
JSON command and are cached in `duo-leveling/metadata/`. Travel validates a
native 3D path and chooses short legs at original navmesh vertices, preserving
mine and stair elevations. It does not invent intermediate heights along steep
segments. Observed party attackers interrupt travel and are handled before
the next leg. Vendor and class trainer selection follows the current hub.
Farm travel bends through `(-9960, 110)` instead of the former `x=-10000`
crossing, which passed directly through observed level 8–9 bear spawns.
Jasperlode travel uses the existing `azworld route` planner around static
hostile spawns for the outdoor approach and return. The cave itself uses its
explicit underground floor. Every proposed road leg must pass `world.route`
before either character walks. A failed intermediate terrain proposal may
move up to four yards to a native nearest point, at most three times, followed
by a fresh whole-route verification. Failed attempts are retained; the requested
destination is never replaced, and partial routes are never walked.

The observation radius is 60 yards so assistants beyond the 40-yard pull limit
still count toward pack density. The larger context does not permit longer pulls.
For a normal creature with known aggro radius, the travel boundary checks the
actual 3D route segment against that radius plus four yards. It stages before
an intersecting approach while allowing a road that passes safely outside it.
Missing radii and rare or elite creatures keep the conservative boundary.
New pulls reject dense hostile packs. The warrior waits outside social aggro
while the mage pulls with a trained Frostbolt, then uses Charge when ready.
Charge rechecks the moving target after turning and keeps a twelve-yard lower
bound for the cast to reduce minimum-range races.
Charge also requires observed Battle Stance. A live `only_shapeshift` rejection
showed that the existing readiness check alone did not exclude Defensive Stance.
Crystal Lake uses shore patrols rather than the crowded stationary camp.
Known self-buffs are refreshed when absent. Both Lua combat and the driver defer
corpse movement and loot until observed attackers have cleared. A surviving
character continues defense; recovery waits until those attackers are gone.
Hunting, gathering and grinding sample health again after defensive combat
before deciding whether to rest.
The loot pass keeps the server's loot result.
Each engagement also records fresh party samples after both actions finish.
Earlier per-actor return values remain intact, and dead actors receive no loot
request. These sequential observations do not claim a shared simulation frame.
Characters use carried minor/lesser healing potions below 45% health, only when
the native item cooldown is exactly zero. A combat-locked potion (`-1`) is not
ready. Potion results and observed health are recorded with the engagement.
Future quest turn-ins inspect every offered reward's loaded template and this
character's proficiency, choosing usable equipment ahead of vendor value.
The warrior checks trained Victory Rush, Rend and the highest known Heroic
Strike; the mage selects known spell ranks and can conjure food/water for rest.
Spell lookups are cached by name and refreshed after training. Vendors clear
disposable loot before equipment changes so a full inventory cannot block a
two-handed weapon swap. Earned funds expand up to four inexpensive six-slot
bags, using the newly purchased GUID and observed capacity increase each time.
After learning the class kit, the warrior enters Defensive Stance, checks Taunt
when another actor has the target, and applies an initial Sunder Armor when
ready. Bloodrage requires at least 80% health and low rage under pressure;
Shield Bash requires a fresh visible cast after turning. Each control retains
its native result. The combat loop rechecks target life after starting melee.
Completed Fargodeep rewards are claimed before deeper exploration; the harder
farm bounty is delayed until level 8.
An `already_on` quest refusal requires a fresh matching quest-log entry before
the controller treats the requested acceptance as fulfilled.
A timed-out turn-in can retry once when fresh observations confirm the NPC
within four yards, clear sight and the completed quest still in the log. The
retry needs its own acknowledgement; the first timeout stays in history.
When an acknowledgement is lost, a separate observation can establish the
reward only if the server's saved reward row exists and a fresh quest log no
longer contains that quest. The timed-out request remains attached. Confirmed
turn-ins immediately check equipment upgrades and reserve bag space first.
Scripted turn-ins run one character at a time: William Pestle's brewing scene
needs an eight-game-second wait; Maybell's scene and respawn need 26. These
shared NPC scenes temporarily remove quest-giver flags after the first reward.
Cloth and Leather Armor (59) is attempted only after its actual prerequisite,
Deliver Thomas' Report (39), is rewarded; Further Concerns (35) is insufficient.

The level-12 extension completes the lost-guard chain, the murloc bounty,
Eastvale wood collection, Princess and Westbrook gnolls. World-object quest
givers use their observed object GUID and the native quest acknowledgement.
Carried quest starters are checked for both players before acceptance; both
Westfall Deeds were accepted and their completed objectives observed live.
Gathering rotates through object pockets while preserving each player's log.
New pulls wait for both living participants and allow at most two nearby
ordinary hostiles. Rare ranks and nearby rare/elite assistants are excluded.
Hogger is the only permitted elite,
only within his quest hunt after level 11, and a new pull requires isolation
from nearby adds. Other elites remain excluded.
The final level-12 grind uses seven northern Westfall pockets for level 10–12
coyotes and young fleshrippers. The longer field circuit was removed after
native travel exposed level 14–15 harvest watchers near the intended golems.
Nearby rare spawn data also rules out expanding toward the northern farms.
All eight legs of the expanded northern loop passed native route validation;
the higher-level spawns within 125 yards of its waypoints were four friendly
quest NPCs. This is a static preflight; live patrols still require observation.
See `var/local/duo-leveling/northern-circuit-preflight.json`.
The live murloc attempt exposed social combat while
walking into a camp; the revised bounty route stages on its western outskirts.
Known core skills through level 10 also skip repeat trainer trips at level 11.
The check uses the current Rend rank: rank 1 can disappear after rank 2 is learned.
The expanded wood route uses the full local spawn table: the three metadata
samples covered too few of the 25 objects, whose respawn is 900 game seconds.
An empty healer stock can be balanced through a normal party trade, including
typed stack splitting. The recipient verifies the partner, item/count and
zero-money offer before both accept; inventory changes are checked afterward.
The warrior receives a stronger potion when the mage can spare one, and combat
prefers a carried lesser potion over a minor one when healing is needed.

The level-14 continuation adds the Westfall deliveries, militia, bandanas,
goretusk livers, gnoll paws, oats and stew. Watchers and the second militia
stage wait until both actors reach level 13. Combat camps plan an original
native path vertex about 28 yards short of the spawn. Travel also stops before
any hostile within 32 yards along the approach, including neighbors of the
planned target. A staged result ends that trip without claiming arrival at its
endpoint; movement away from a previous camp is permitted. New pulls still require
fresh sight, reachability and the shared density checks. Westfall travel prefers
road proposals, each checked by the native route verifier. Sentinel Hill's
William MacGregor provides local selling and repairs. Current level-12 spell
ranks avoid repeat training journeys at levels 12 and 13.

Stew ingredients are tracked separately for each actor: once both have enough
okra, its hunt ends while other ingredients remain active. A missing objective
observation fails explicitly. Full spawn-table planning, including stronger
neighbors, is retained in `var/local/duo-leveling/level14-static-plan.json`.
The first militia approach caused a three-attacker fight and both actors died;
native recovery and the failed approach remain in `militia-first-approach.json`.
The revised travel Lua passed twelve strict isolated cases in the existing SDK,
including a failing control with the old source; live actors did not move during
the probe. That boundary revision passed 84 focused Python checks. These are
separate from the historical Go checks retained for unchanged helpers.

Westfall bridge crossings use observed deck heights, including the native
28.94-yard bridge floor above the river. Terrain proposals sampled water at
14.2 yards and were rejected. The controller stages on the road, validates all
bridge legs to the opposite road approach, then walks. The remaining trip
keeps the exact requested destination and receives its own route validation.
A live trainer trip exposed a blocked long diagonal beyond the bridge; that
failed query remains recorded. Other blocked native paths
can try one separately verified road detour; failed and partial paths stay failed.
The supported-route bank check includes the northern Westfall pocket at y=817;
using the bridge vertex's y=835 as the region boundary caused an unnecessary
crossing during live circuit testing. Regression cases also keep Hogger's
southern Elwynn clearing on its original side.
The combined route preflight exceeded 8,192 points; shorter east and west
queries passed. A proposed Hogger staging point was below the native floor;
its replacement passed a fresh whole-route check. The failed probes remain
alongside `frontier-route-preflight-final.json` in the local evidence folder.

Each engagement and state sample is retained in
`var/local/duo-leveling/history.jsonl`. `baseline.json` preserves the first
observed starting state; `latest.json` contains progress and any typed failure.
Native character events remain in the normal `var/local/events/` streams and
can be viewed in the existing map and command dashboard. Reported kills require
an observed dead target, and XP/level progress comes from character fields.
Each run has a UUID, its own report in `duo-leveling/runs/`, a run baseline and
script hashes. `latest.json` also records the current phase and its timestamp.
Interrupted actions retain their error and end timestamp. The `status` command
includes life/combat state and position alongside XP and inventory space.
`script.duo_phase` events connect phases and run IDs with the viewer's event
stream. Related chats and their ownership boundaries are in
[workstreams.md](workstreams.md).

Native `units.engaged()` can retain threat history after an enemy evades:
one coyote was 104 yards away, out of combat, with no target. Defensive target
selection and the actual travel Lua ignore these explicitly idle entries.
Current targets, combat flags and unknown state still stop travel. The failed
chase and subsequent mage death remain in `westfall-threat-recovery.json`.

`stop` requests a stop after the current bounded action and observed defensive
combat; it leaves game sessions
connected. One controller per realm is allowed. Action timeouts, a three-minute
XP stall and unresolved recovery failures stop the controller for inspection.
Lua action budgets use observed game time; an independent wall watchdog bounds
RPC waits and detects a stalled simulation. The overall `--minutes` ceiling
remains wall time. Cleanup attempts both actors independently, preserves the
primary failure, and records cleanup errors. The XP stall clock excludes time spent in bounded travel, loot, training,
vendor and recovery actions; it refreshes XP before declaring a stall.
Ghost recovery first uses the normal helper. If it cannot reclaim safely or
locate a healer, ghosts walk to a nearby world-data graveyard. A nearby healer
retry requires a new native acknowledgement and observed resurrection; the
failed helper result remains attached as evidence.
A fully fallen pair releases and uses the same healer route together. Individual
corpse recovery disables the helper's post-resurrection rest so it can rejoin
the controller promptly. An unsafe rest is deferred only after a fresh living
observation; its failed result remains recorded. Quest and grinding camps rotate
through observed spawn pockets when a local population is depleted.
Recovery also waits for observed Resurrection Sickness (spell 15007) to expire
before resuming. This realm enables it from level 11. The wait follows game
time, fails on timeout, and yields to observed attackers; a fresh aura check
establishes expiry.
Passive sickness waits also observe both party members once per game second.
A fresh attack or death interrupts the owned wait before defense or recovery,
followed by a fresh aura check. Local defense can use the actor who has native
sight of an attacker while a partner is elsewhere; starting a new pull still
requires both characters. This addresses the exposed-partner gap observed
during the southern Westfall recovery attempts.
The final extended-route checkpoint returns both living characters to Goldshire
with at least 95% health and no combat. Rerunning a completed checkpoint reports
success without starting game actions.
For goals above level12, reaching both requested levels during a hunt or
collection stops further optional collection and starts this checkpoint.
Unfinished quest objectives remain incomplete.
If the requested level is reached during a trainer visit, the controller stays
at the hub rather than walking back to a grinding camp.
An actor already at the requested level does not trigger another optional
trainer journey while its partner is still finishing the checkpoint.
Changing `duo-combat.lua` takes effect on the next engagement without restarting
the world or character sessions.
Python controller changes take effect in a new controller process. Use a
cooperative stop and the same controller lock for a handoff; the shared world
and character sessions stay running.
An unexpected controller failure now attempts a verified town return, recovery
and healthy parking while retaining the original error. Failed parking attempts
remain explicit. A cooperative stop continues to mean a handoff after the current
action and defense; it does not initiate another town journey.
Far from Goldshire or Sentinel Hill, low bag space first uses the existing
disposable-gray cleanup. Protected or valuable full bags still require the
vendor. Equipped durability at20% or below forces repair even with free space.

The [live map](http://127.0.0.1:8800/#t=live&m=0&x=-9466&y=74&z=0.4754&f=1)
and [command dashboard](http://127.0.0.1:8800/command) work independently of
the graphical WoW client.

Immediate task creation and phase events use separate evaluations. Only read
observations retry transient evaluation deadlines; action requests are not
blindly replayed. Native helpers can themselves hit the VM's three-second
no-yield limit, which is distinct from the outer action's game-time budget.
Such a recovery failure is recorded before trying the bounded healer route.

The December 5 combined source snapshot is retained at
`var/local/workstreams/duo-verification/runs/20261206T003716-cd0516bab6/report.json`:
496 Python checks and 560 Go tests passed, with 46 Go tests skipped. It covers
that immutable snapshot; subsequent edits require their own checks. Earlier
failed snapshots remain available, including the clock-reader test whose owner
replaced a scheduling-sensitive assertion with a held-reader handshake.
The level-12 revision passed 71 focused Python checks and six Go tests
(thirty Lua behavior cases). The newer level-14 controller passed 116 focused
Python checks, plus actual Lua in strict isolated environments: 30 combat,
17 travel-boundary, 14 nonlethal-challenge and 6 durability cases. These probes expose no
native gameplay calls. Earlier test results apply only to their recorded
source hashes; no new Go test or build was run for this continuation.

The December 5 extended-route checkpoint is complete: both characters reached
level 10 through ordinary play, then returned to Goldshire at full health.
Each has 31 rewarded quests and four equipped six-slot bags (40 total inventory
slots). Native observations and matching saved XP, health and position are in
the local [completion evidence](../var/local/duo-leveling/level10-checkpoint.json).
The combat revision used for that checkpoint completed 71 recorded engagements without another
Charge minimum-range rejection; other native combat outcomes remain recorded.

The subsequent level-11 pair defeated Hogger with both alive: recorded primary
target damage was 290 from the warrior and 390 from the mage. The mage used a
lesser healing potion during the fight. Native fight and quest observations are
in `var/local/duo-leveling/hogger-level11.json`.

The next checkpoint also completed on December 5: both characters reached
level 12 through ordinary play and returned to Goldshire. The warrior has
269/269 health and 9 XP; the mage has 237/237 health and 107 XP. Both have 42
rewarded quests. Native observations matched saved level, XP, health and
position; both accounts remain GM0. The original world and SDK process
identities are unchanged. The leveling controller finished and the headless
sessions remain connected at normal simulation speed.

The final 59 warrior XP came from two nearby level 9–10 Rusty Harvest Golems
after the mage reached 12. The return verified the bridge to Westbrook, then
used a separately verified road detour to Goldshire after the direct continuation
was blocked. Earlier failed attempts and observed deaths remain in history.
See [the saved level-12 checkpoint](../var/local/duo-leveling/level12-checkpoint.json)
and `var/local/duo-leveling/bridge-staged-return.json`.

At level 13, a separate owned training pass spent four naturally earned points
on Deflection for the warrior and Improved Fireball for the mage. Native active
talent snapshots confirmed rank 4 and zero remaining points. The helper preserves
other existing allocations. See `var/local/duo-leveling/earned-talents-level13-live.json`.
The mage's server `cast_start` events report 2100 ms after training, while
`spells.info(145).cast_ms` still reports 2500 ms. The metadata discrepancy is
retained in `var/local/duo-leveling/sdk-talent-cast-time-finding.json`; no SDK
source or binary was changed for this finding.

The level-14 checkpoint is complete. Leeroywar has 274/12,300 XP, 338/338 HP
and 56 rewarded quests; Leeroymage has 36/12,300 XP, 267/267 HP and 52 rewarded
quests. Both returned together to Goldshire without combat or resurrection
sickness. Each spent the fifth naturally earned talent point: Deflection and
Improved Fireball are rank 5, with zero unspent points. Native state matched
saved level, XP, health, position and talent rows, and both accounts remain GM0.
The original world and SDK identities were unchanged through this checkpoint.
The controller then stopped; the later capacity parking is a separate lifecycle
receipt and does not alter this completion evidence.

Oat collection remains incomplete: the warrior has 3/8 and the mage 2/8.
Westfall Stew still needs three murloc eyes per character. Oat-object approaches
entered a dense pack before the new-pull guard could apply; recorded deaths and
recovery remain in the failed run. The gathering loop also lacks the field
inventory-maintenance hook used by hunting and grinding. These issues are
retained in `var/local/duo-leveling/gather-object-approach-finding.json`, rather
than treated as solved. Bandana rewards and guarded open-field combat finished
the level goal without requiring those optional collection objectives.

At that checkpoint the headless clients were temporarily parked to make capacity
available to the raid workstreams. Both native logouts and saved progress were checked
before closing SDK PID 8988. Shared world, database, authentication and viewer
process identities were preserved. The map remains available at
`http://127.0.0.1:8800/`; live character commands require reconnecting the clients.
The original SDK continued its keepalive after protocol logout, so its idle
daemon needed explicit closure. This separate SDK lifecycle finding is recorded
in `var/local/duo-leveling/sdk-native-logout-lifecycle-finding.json`; it was not
repaired or retested by restarting the saved actors.

The next authorized continuation targets level 16. It has passed 140 focused
Python checks and 11 actual gather-Lua cases in isolated mocks. After the Sanctum
owner's confirmed normal handback and a fresh memory check, the original duo
reconnected with the same published SDK artifact. Its process is now PID 36552;
the shared world and viewer identities stayed unchanged. The saved level-14 party takes a separate field
route: finish The Killing Fields, then hunt ordinary Harvest Watchers and adult
Goretusks (both native templates level 14–15). It does not repeat the old
collection route or require the dense southern Defias towns. Local template,
trainer and spawn planning is in `var/local/duo-leveling/level16-static-plan.json`;
every live path and pull still requires fresh native validation. Both characters
have now completed The Killing Fields; the level-16 goal remains in progress.

The gathering revision checks both actors' observed aggro boundaries around the
object and their current positions. Dense, rare or unknown guards remain a
reason to defer. A supported individual route blocker can be cleared under the
ordinary pull rules. The exact shared object GUID receives a verified guarded
approach; the final use checks fresh interaction range and cannot walk to a
different object. Activation acknowledgement and matching quest progress are
recorded separately. Gathering now checks inventory space and worn equipment,
and optional Westfall collection can remain incomplete after its bounded search.
A bounded live sample cleared an observed route guard, approached the exact oat
GUID, received its native activation acknowledgement and observed the mage's
item count increase from two to three. Both actors remained healthy. The sample
is in `var/local/duo-leveling/level16-gather-live-sample.json`; both still have
only three of eight oats. The current checks are retained in
`var/local/duo-leveling/level16-offline-verification.json`.

That run also caught an integration gap: a local camp prefix could begin while
the party was still on the Elwynn bank. Westfall camp staging now first uses the
verified bridge landing when necessary, refuses a wrong-map origin, then plans
its local prefix. The failed attempt and healthy Sentinel Hill recovery remain
in `var/local/duo-leveling/level16-camp-bank-finding.json`. Field grinding now
clears exact supported route blockers and retries the same camp, using the same
pull rules as hunting. It starts no extra camp walk if that clearance reaches
the requested level. Static review rejected additional northern Watcher pockets
near potential level-19–20 rare spawns; they were not added to the live route.

The duo later saved normally at Sentinel Hill to lend capacity to one bounded
Playerbots build-only attempt. Explicit `SMSG_LOGOUT_COMPLETE` packets were
captured for each actor before their idle SDK closed. The build owner returned
the window after its memory-floor stop and verified zero remaining owned job
processes; the duo's earned XP and gear survived the reconnect.

The private client profile uses an owned navigation bundle with 25 byte-identical map0
tiles covering this Elwynn/Westfall route, plus junctions to the original full
terrain and collision data. The original dataset, shared world and viewers were
not changed. Four actual native paths passed for the two actors before farming
resumed. The bundle's 19.37 MiB of raw navigation tiles is a regional input set;
it must be expanded or replaced with full data for travel beyond its coverage.
All route, floor and collision checks still apply.

The same immutable SDK also runs with child-only `GOGC=25` and GC tracing. This
trades collection frequency against memory; no hard memory limit was imposed.
See [Go's GC guide](https://go.dev/doc/gc-guide). The first profile measured about
850 MiB working set and 977 MiB private memory, but its functional acceptance
was retracted: the private folder omitted `dbc`, leaving spell metadata and
spell-name lookups empty. Successful paths and earned combat XP did not verify
that dependency. Those samples remain failure evidence in
`var/local/duo-leveling/regional-client-memory-observation.json`, rather than an
accepted memory improvement. Repair requires the original static dependencies,
a fresh client process, nonempty spell metadata and actual class spell use
before another memory assessment. Different runs and simultaneous GC/data
changes cannot isolate either setting's effect or predict recovered host
memory. Shared launcher defaults and other chats' environments retain their
existing settings.

The repaired profile preserves every original static data entry except its
bounded `mmaps` set. A fresh SDK resolved the original trained spell ranks, and
ordinary combat produced Frostbolt, Rend and Heroic Strike damage. The controller
now rejects missing basic Attack metadata before populating any named spell
cache. The focused Python suite passes 142 checks.

The level-14 warrior also uses normally learned Revenge when the native
usability check permits it, before spending rage on initial Sunder Armor. The
existing target selection and area pressure rules still apply. All 34 isolated
combat Lua cases passed, including unavailable and unknown Revenge, the mage
guard and a rejected missing-priority control. The first recorded live Revenge
dealt 101 damage to a Harvest Watcher. Receipts are
`var/local/duo-leveling/level16-revenge-verification.json` and
`var/local/duo-leveling/level16-revenge-live.json`.

After dependency repair and ordinary field combat, the same SDK process
measured about 892–896 MiB working set and 1012–1015 MiB private memory across
two field samples. This limited route acceptance, including startup and actor
timestamps, is in
`var/local/duo-leveling/regional-client-memory-observation-dbc-repaired.json`.
The earlier incomplete profile remains retracted. These observations do not
establish a full-world footprint, an isolated GC benefit or available host
capacity for another job.

A later `WinError 10055` interrupted a read poll. During that interruption a
level-19 Dust Devil killed both actors; failed parking and both deaths remain
recorded. Normal spirit-healer recovery and the observed sickness wait restored
both in town with unchanged earned XP. Read-only observations now retry that
specific transient socket resource error at most three times. Mutating requests
are not replayed, and the OS cause has not been isolated.

World spawn 48556 roams ten yards around `(-10361.6, 1105.06)`. Inter-field road
proposals and the actual connected native paths must now remain outside a
60-yard envelope around it. A verified eastern detour preserves the requested
destination; a native detour still entering the envelope is refused before
walking. Both native route queries passed, and the Python suite passes 149
checks. Evidence and the planner-owner follow-up are in
`var/local/duo-leveling/socket-and-patrol-failure.json`.

At level 15, retained common farm materials caused ten vendor trips across
45 recorded engagements. The old five-item sale list left the warrior with
only three free slots after upkeep. Vendor maintenance now sells positive-value
common trade materials unused by active item objectives. Equipped items, quest
starters, usable items and unknown quest-log state remain protected. A completed
unrewarded item objective still protects its material. Low-space upkeep must
actually restore at least four free slots, or stop with a recorded failure.

Normal native sales increased free slots from 3 to 16 and 5 to 17 while preserving
all observed active quest materials, bags, healing potions and uncommon gear.
All 150 Python checks and 14 isolated material-Lua cases passed. The inventory
and source evidence is in
`var/local/duo-leveling/level16-maintenance-verification.json`.

The level 16 continuation is complete. Both original actors returned to Goldshire
and their native level, XP, health and position matched the normally saved
database rows, with GM level 0. Leeroywar has 381/381 HP and 286/15000 XP;
Leeroymage has 317/317 HP and 19/15000 XP. Their earned rank 5 talents remain intact,
with two newly earned talent points available each. The original shared world,
auth, database and map viewer retained their exact process identities.

The owned headless SDK remains connected and idle at the checkpoint; the
leveling controller has exited. The live map responded successfully. Completion
and source handoff are in `var/local/duo-leveling/level16-checkpoint.json` and
`var/local/duo-leveling/level16-delivery-verification.json`. Optional oats remain
3/8 each, and Westfall Stew still needs three Murloc Eyes each. Those quests are
unfinished. Earlier failures, deaths and the retracted incomplete data profile
remain in their original evidence.

The next continuation targets both characters at level 18. Native level 16
training learned Heroic Strike rank 3 and Shield Block for the warrior, plus
the mage's available utility spells. The local spell data places Fireball
rank 4 at level 18; it was not assumed available at 16.

The controller now spends naturally earned points in the existing primary
talents, then Shield Specialization for the warrior and Improved Frostbolt for
the mage. Each learned rank requires a fresh server talent snapshot, a one-point
decrease and the matching rank increase. Other allocations are preserved.
Checks are cached per observed level and do not create an odd-level trainer
journey. Both level 16 characters spent their two available points normally.

Six nearby Great Goretusk and Greater Fleshripper spawn centers were selected
from the local world data. Reaper pockets beside possible level 20 Foe Reaper
and level 26 Vultros spawns were rejected. Both connected native field circuits
passed floor and collision checks, with a minimum 121.9-yard margin from the
reviewed hostile spawn and wander envelopes. Live paths and pull checks remain
mandatory. The initial focused suite passed 157 Python checks and 11 isolated
talent Lua cases. Current evidence is
`var/local/duo-leveling/level18-source-delivery.json`; the level 16 checkpoint
remains historical evidence. The level 18 game goal is in progress.

The first higher-field run confirmed native Heroic Strike rank 3, Revenge and
Frostbolt damage. It also exposed two practical limits. The six higher spawns
have a 300-game-second respawn, so the circuit now includes six previously
verified adult-boar camps. Native verification of the expanded circuit passed
for both actors, retaining the 121.9-yard minimum reviewed hostile margin.

Entry-only quest protection had retained dozens of Okra although the active
quest needs three. Material sale plans now add requirements across active
quests, retain enough whole stacks, and sell only excess common material
stacks. Unknown quantities preserve the entry; completed unrewarded objectives
still protect their requirements. The seller verifies actual inventory removal
independently of the vendor's money acknowledgment. Required quantities,
quest starters, equipment, bags and healing items stayed intact during native
sales, restoring free slots from 3 to 18 and 8 to 22. The expanded focused suite
passes 158 Python checks, 11 talent Lua cases and 28 material Lua cases.

Both characters reached level 17 and spent their next naturally earned points,
bringing Shield Specialization and Improved Frostbolt to rank 3. Native
Frostbolt cast-start events changed from 2000 to 1900 milliseconds even though
the SDK's static spell metadata remained 2200 milliseconds. The controller
continues to await the actual cast result. The metadata discrepancy is retained
in `var/local/duo-leveling/sdk-frostbolt-talent-timing-finding.json`.

A later water conjure finished about 10.8 seconds after its cast-start event,
after both the controller's six-second wait and the native request's timeout.
The original rest attempted consumption before the item arrived and eventually
failed. Both actors returned safely to Sentinel Hill with earned XP intact.
`duo-rest.lua` now observes actual supply inventory for up to twelve additional
game seconds after the single cast attempt. It preserves both original results,
never replays an uncertain cast, and interrupts supply waiting on combat or
death. Missing inventory and failed rest remain failures. The focused suite
passes 160 Python checks and 16 isolated recovery Lua cases; the original
failure is preserved in run `6c5ad27bcf954b9bb3678d0b00451100`.

The level 18 continuation is complete. Leeroywar has 428/428 HP and 331/17800 XP;
Leeroymage has 347/347 HP and 29/17800 XP. Both are alive, out of combat and
normally saved in Goldshire with GM level 0. Their original rank 5 talents
remain intact; Shield Specialization and Improved Frostbolt are now rank 4,
with no earned points left unspent. The single leveling controller exited
successfully. The same headless SDK and shared world remain running at 1x.
The live map and command view are available without opening a native client.
Proof is in `var/local/duo-leveling/level18-checkpoint.json`.

The recovery change also completed a natural native conjure: one request
produced 16 waters, inventory was observed, and drinking restored the requested
mana threshold. The original delayed completion remains a separate observation;
its timing was reproduced in isolated Lua, not forced on the shared server.
Evidence is in `var/local/duo-leveling/delayed-rest-native-conjure-followthrough.json`.

Final saved-talent verification exposed another SDK discrepancy. Below maximum
rank, `talents.list().spell` identifies the next rank despite documenting the
current rank. Rank and point snapshots are correct, so the controller's spending
checks remain valid. The checkpoint verifier now resolves the learned spell
from the native talent ID and one-based rank in the actual local `Talent.dbc`;
it preserves the SDK field separately. Saved rank 4 spells 12726 and 16765 match
the native ranks, rather than the SDK's next-rank IDs 12727 and 16766. The shared
finding is `var/local/duo-leveling/sdk-talent-current-spell-finding.json`.
Ordinary level 18 class training, including Fireball rank 4, should be reviewed
at the start of the next continuation.

The18-to20 continuation trained Fireball3140 and Thunder Clap8198 normally,
using earned money. Native combat logs confirm Fireball3140 damage and ordinary
shared XP on the Redridge journey. The owned SDK was normally logged out and
reconnected with55 byte-identical map0 navigation tiles; both logout-complete
packets, saved actor state and retained class ranks were verified. The shared
world and other services stayed running. Receipts are
`var/local/duo-leveling/level20-class-training-native.json` and
`var/local/duo-leveling/level20-client-reconnect.json`.

The long Goldshire/Lakeshire query hit the native8192-output-point limit. Its
partial prefix remains a failure and was never walked. Real journey stops now
split that trip, with every next section checked from its actual captured
origin. Direct paths also crossed possible Ribchaser and Squiddic spawn
envelopes. Explicit western detours preserve their native floor coordinates
and pass the existing static-spawn and continuous Seeker Aqualon patrol guards.
The complete proposed western field circuit verified5298 native vertices;
later walking still requires a fresh full check.

New field pulls are limited to seven reviewed Dire Condor pockets and nine
normal Black Dragon Whelp pockets. A freshly observed whelp blocking a camp
can be cleared under the same level, density, floor, sight and reachability
rules, then the same camp is approached again. Defensive handling remains
separate from new-pull regions. Native camp paths retain their verified
vertices rather than replacing them with a terrain-only shortcut. An existing
healthy field continuation uses normal maintenance checks without forcing an
extra town trip.

The earned talent plan completes the secondary talents at19. At20 it adds
Anticipation for the warrior and Precision for the mage, after verifying the
five-point prerequisite in the relevant tree. Each rank and point change is
checked against a fresh server snapshot; other allocations remain untouched.
The focused suite passes175 Python checks and24 isolated actual talent-Lua
cases. Native level20, final class training and a healthy normally saved
Goldshire checkpoint are still pending. Current status and frozen evidence are
under `var/local/duo-leveling/level20-continuation-state.json` and
`var/local/duo-leveling/level20-focused-verification.json`.

The first field loop also caught a fresh-origin distinction: the full circuit
was clear between camp centers, while a shortcut from a travel standoff crossed
Squiddic's exclusion. No refused route was walked. A blocked native camp path
now triggers a new complete query through the verified western bend, retaining
the first result and applying the same exposure guard again. Both actors passed
the actual blocked-origin and closed-circuit detour queries. Terrain farther
west proved disconnected and remains a rejected proposal; its partial prefix
was never promoted to movement. Native evidence is in
`var/local/duo-leveling/level20-shore-detour-blocked-origin.json` and
`var/local/duo-leveling/level20-shore-detour-closing-leg.json`.

A later condor pull brought in a nearby whelp and wiped the duo. The saved
pre-pull views replay the mistake: the old two-creature limit admits that exact
target; a one-creature limit rejects it. Both actors resurrected normally,
waited out sickness, used their ready Hearthstones and received normal Goldshire
repairs without losing earned XP. The field now selects isolated enemies and
triggers recovery below95% health or75% mana. Existing attackers remain
defensive priorities, and uncleared party combat blocks unrelated new pulls.
These changes and the actual fatal-pull replay are in
`var/local/duo-leveling/level20-wipe-selection-replay.json`.

The same fight recorded repeated native `only_shapeshift` refusals for Victory
Rush in Defensive Stance despite the readiness check. The combat loop now
preserves the first refusal and stops retrying that spell for this engagement,
while ordinary fallback attacks continue. Transient range failures remain
retryable. This uses the installed Wrath spell behavior; Victory Rush is not
treated as a healing ability.179 Python checks and36 strict actual combat-Lua
cases pass, including a control that rejects the old repeated-refusal behavior.
The old34-case receipt and original Lua are retained. Native isolated-field
follow-through and level20 remain pending.

The corrected run subsequently verified seven native isolated new pulls with
both actors surviving. A remaining route stall came from normal whelps outside
the farming pockets. Such a whelp can now be cleared only when its exact GUID
was observed blocking travel, it is isolated and outside every threat exclusion,
both actors have fresh fully verified native paths to it, and fresh party and
target views remain idle. Two such native approach-and-combat cases passed.
The focused Python suite now passes182 checks. The native stance-refusal
regression also has a durable repository test, with both targeted Go/Lua cases
passing from an exact frozen test-only snapshot. This adds no SDK/server build
or live game action. Evidence is in
`var/local/duo-leveling/level20-exact-blocker-live-followthrough.json` and
`var/local/duo-leveling/level20-durable-stance-regression.json`.

The current continuation record preserves the native sample timestamp and each
character's game timestamp separately from the bookkeeping write time. A newer
status-file write does not imply a newer native position or health sample.

A later isolated condor pull still wiped the party when two whelps appeared
at their spawn points beside the players during combat. Neither was present
in either saved pre-pull view. A live density check cannot exclude later
respawns. The original observations and native combat logs remain in
`var/local/duo-leveling/level20-second-field-failure.json`. Both characters
resurrected normally, waited out sickness, used their ready Hearthstones and
returned to Goldshire for ordinary repairs, retaining level18 and their earned
XP. The separate second recovery receipt preserves the first receipt.

The continuation is moving back to the previously proven Westfall melee beast
camps. Emergency healing now includes Healing Potion929, requires its native
level12 minimum, prefers the strongest ready usable tier, and triggers below
60% health. Current-stock vendor purchases use earned money; no supplies are
granted.41 strict actual combat-Lua cases and12 durable Go/Lua subcases pass,
including underlevel exclusion, strongest-tier priority, cooldown fallback,
the threshold boundary and the retained stance-refusal cases. These are
overlapping checks, not53 unique scenarios. The historical36-case receipt is
unchanged; current evidence is `level20-combat-potions-native-probe.json` and
`level20-durable-potions-regression.json` under `var/local/duo-leveling/`.
Level20 and the final normal saved checkpoint remain pending.

The first potion purchase proposal was correctly retained as a refusal, then
its guard was corrected: `items.info().usable` describes equipment eligibility
and reports a Healing Potion as `not equippable`. Consumable purchase checks
instead use the native consumable type, use spell, required level, current
vendor stock, price and buy count. A purchase still requires the exact native
inventory increase and money decrease. The initial attempt receipt is retained
under `level20-westfall-supplies-attempt-<run_id>.json`.

The next supply attempt normally bought two Healing Potions and one Lesser
Healing Potion for the warrior, and one Healing Potion and two Lesser Healing
Potions for the mage. Each transaction's inventory and copper changes agree.
The known paid flight to Sentinel Hill completed, but the warrior's final pose
was3.7 yards above the navigation floor. The first repair route was refused
without walking. A normal jump settled that landing; fresh complete native
routes for both actors then passed and ordinary repairs completed. The
original route refusal is retained in `level20-westfall-supplies-native.json`
alongside the separate jump and fresh route results. Both actors began the
Westfall continuation alive at full health, with their level18 XP unchanged.

The next field sample found a maintenance bottleneck: Light Feathers are
reported as `misc`, so the trade-goods planner retained every stack. The
planner now recognizes that exact entry and keeps twenty plus all active quest
requirements, selling only excess whole stacks. Other miscellaneous items,
quest starters, directly usable items and unknown quest quantities remain
protected.182 Python checks,39 isolated material-Lua cases (including two
frozen native inventories),41 combat cases and16 durable Go/Lua subcases pass.
The frozen module includes four permanent material-plan regressions.

Normal native vendor sales removed67 excess feathers from the warrior and70
from the mage, retaining20 each and restoring14/17 free slots. Potion and bag
counts matched the frozen baseline; current quest quantities remained covered.
The private verifier's first check incorrectly demanded that every excess
quest stack retain its GUID. That failed check remains recorded alongside the
separate quantity-based verification in `level20-feather-maintenance-native.json`.
One normal attempt per actor to equip a carried eight-slot bag returned
`item_cant_be_equipped`; every item count and current capacity remained intact.
No uncertain bag action was retried. The supported surplus-sales improvement
is active for the resumed Westfall run; no SDK inventory API was changed.

The reviewed higher-beast route now has eleven spawn regions for level18-to20,
replacing the lower adult-boar overflow at those levels. The first six retain
the proven nearby camps; five additional boar/bird centers each have at least
110 yards of reviewed hostile spawn margin. New pulls must match these regions
and remain isolated. Every connected map0 walking route is checked against48
hostile spawn/wander envelopes, retaining a65-yard clearance. The ordinary
level18-to20 continuation now selects these Westfall fields; Redridge remains
available as a separate internal route with its historical failures intact.

Both first complete extension queries passed, but a later route from an actual
standoff curved into an exclusion. Its prefix was never walked, and both
characters returned to Sentinel Hill healthy. A read-only replay reproduces
that connected-but-unsafe shortcut for both actors. The corrected eastern
approach includes a northern link whose floor was observed natively; the
complete link, all five new centers and town return passed from the recorded
stopping pose for both characters. Every later approach queries its complete
route again.191 Python checks and the16 durable current-source Lua subcases
pass. Native combat in the added pockets and level20 remain pending. Evidence:
`level20-westfall-extension-first-staging-refusal.json`,
`level20-westfall-standoff-shortcut-replay.json` and
`level20-westfall-northern-link-query.json` under `var/local/duo-leveling/`.

The corrected approach subsequently reached all five added pockets in live
play. The first engagement from each ended with the target dead and both
actors alive. Their aggregate damage was671 for the warrior and1,421 for the
mage; minimum completion health was92.1% and100%, respectively. This is a
qualified five-pocket sample, rather than proof of the whole leveling run.
Evidence is `level20-westfall-extension-live-followthrough.json`; both actors
are continuing toward20 and the final normal-save verification remains due.

Both actors subsequently reached19 through ordinary play. A read-only native
inspection confirms Deflection5 / Shield Specialization5 and Improved
Fireball5 / Improved Frostbolt5, with no unspent points and the server talent
snapshot as the rank source. Both recovered to full health and continued
leveling. `level19-earned-talents-native.json` records this intermediate
milestone; it does not mark the level20 goal or final saved checkpoint complete.

A sustained sample of the corrected route recorded102 engagements with target
deaths observed,15,129 warrior damage and27,305 mage damage, and no recorded
character deaths or route/step refusals. Native spell and loot failures remain
in that evidence. Repeated `bad_targets` results mainly concerned mage
Fireballs; the selected creature GUIDs matched, and those engagements ended
with the targets dead. In one retained example both native combat logs recorded
the kill372ms before the refusal was reported. The request start time was not
captured, so that observation does not prove whether the request began before
or after the kill.

The engagement now checks fresh matching combat kill events before sending
another attack, including after an acknowledged turn. It retains the original
unit-cache state and reports which evidence established the death. The short
lookback covers a just-killed attacker whose cached flags are still draining;
old and unrelated kills cannot suppress normal damage.45 isolated combat-Lua
cases and20 durable Go/Lua subcases pass, including controls that reject the
old behavior.191 Python checks remain matched to the unchanged driver. Native
follow-through of this guard and the level20 checkpoint remain pending.
Evidence is `level20-westfall-sustained-sample.json`,
`level20-kill-evidence-diagnosis.json`,
`level20-combat-kill-evidence-native-probe.json` and
`level20-durable-kill-evidence-regression.json` under `var/local/duo-leveling/`.

The first live guard sample completed11 engagements with both actors surviving.
Matching kill events established21 actor results; one used the unit state.
No final returned cache still showed the target alive, and seven native
`bad_targets` results remained. This sample establishes live use of kill
evidence and continued progression; it does not establish that all refusals
were caused by stale flags or that their rate improved. The original errors
remain intact in `level20-kill-evidence-live-followthrough.json`.

At level19, a normal Sentinel Hill purchase obtained60 Melon Juice for5,400
copper, with all twelve five-item inventory and balance transitions verified.
The helper's final free-space check failed at three slots; no purchase was
replayed. Normal maintenance then kept one20-item Drink stack and sold the
other40 for1,000 copper. Its existing policy chooses the largest stack rather
than preserving multiple paid stacks, while `act.rest` uses the first matching
drink in inventory order. Future supply planning must account for both rules.
The two failed private checks remain historical evidence, and a separate fresh
native verification confirmed the20 retained drinks, healthy actors and14/16
free slots before leveling resumed. This was an ordinary supply operation;
the leveling source and its matched checks were unchanged. Evidence is
`level20-melon-juice-native.json` under `var/local/duo-leveling/`.

The resumed run then reduced that paid-water stack from20 to18, with successful
normal recovery results and no vendor maintenance in the interval. This is
aggregate native inventory evidence: the recovery composite does not retain
each consumed item's identity, and no recovery-speed improvement was measured.
See `level20-melon-juice-live-followthrough.json` for the qualified sample.

The first100 completed engagements after that supply stop also ended with
both actors alive and every target death observed. State samples recorded no
character deaths, and all physical leveling sources still matched the verified
source digests. Raw native refusals remain, including54 mage `bad_targets`
results; this sample does not establish their cause or an improved refusal
rate. At that sample both actors were19 and continuing toward20. The audit is
`level20-current-run-100-engagement-audit.json`.

Both original actors subsequently reached20, completed affordable class
training and spent their naturally earned talent points. The healthy Goldshire
checkpoint has matching native and normally saved level, XP, health, position,
class spells and talent ranks. Deflection5 / Shield Specialization5 /
Anticipation1 and Improved Fireball5 / Improved Frostbolt5 / Precision1 are
verified with no unspent points. The headless clients remain idle in town.
`level20-checkpoint.json` is the completion proof; earlier checkpoint files
remain unchanged.

The final audit of three continuations using the same verified source covers
323 engagements. All recorded targets died and both actors survived, with no
character deaths in those state samples. This excludes the earlier Redridge
wipes. Raw native cast and loot refusals remain. One drink-use request timed
out after257 engagements; the controller returned both actors to town and a
fresh observation confirmed normal recovery before a new continuation. Its
failed response was retained and was not replayed or relabeled. Evidence is
`level20-final-route-audit.json` and `level20-item-use-timeout-recovery.json`.

The final save verifier also exposed an outdated query: this installation's
`character_spell` table uses `specMask`, with no `disabled` column. The verifier
now checks saved spell membership in that existing mask alongside fresh native
spell knowledge. The read-only failure reproduction and corrected query are
retained in `level20-save-verifier-schema-repair.json`; no database schema or
game-state edit was required.

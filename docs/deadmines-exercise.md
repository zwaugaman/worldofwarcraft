# Local Deadmines systems exercise

This is a five-player dungeon exercise on the native AzerothCore server. A level-20
protection warrior, holy priest, rogue, frost mage and retribution paladin receive
ordinary green equipment, trained spells, bags, food and water. Gear eligibility
is checked against the selected realm's item database. Live readiness checks the
spellbooks, loaded party, mutual player visibility, level, health and map.

From PowerShell in the repository:

```powershell
python scripts/windows_lab.py start --instance deadmines --mode server --speed 4
python scripts/deadmines.py setup --instance deadmines --sdk-binary var/local/compatibility/unit-observation/candidate/azsdk.exe --sdk-sha256 13782b3fbf7c5783bcae9610d3e3869d523b35861b241d4596e2c06d0db870bc
python scripts/deadmines.py run --instance deadmines --seconds 900 --stage sneed
python scripts/deadmines.py status --instance deadmines
```

The instance name selects its own database, processes, simulation clock, actors
and events. Setup prints the dedicated viewer URL. The controller uses SDK Lua;
the current chat supervises it. It does not attach separate LLM agents or native
Playerbots AI. Preparation spends talents using the explicit priorities in
`scripts/deadmines_driver.lua`.

`--seconds` is the active window in observed game seconds, from 10 to 1800.
Stages are `first` (Rhahk'Zor), `sneed` (Sneed after his shredder), and `gilnid`.
Each stage ends early when its native kill event arrives during the current
attempt. Historical kills remain available for inspection and cannot complete a
new attempt. The poll interval scales with simulation speed; health observations
use the small live snapshot instead of rebuilding full status every tick.
Preparation uses an explicit ready/go barrier for all five characters. The
gameplay clock starts from a fresh observation after the barrier, rather than
charging cold spell/gear observations and buff preparation to the active window.
Route planning is identified separately from walking. Geometry requests retain
their real-time budget at accelerated rates, and an advancing controller with
three unchanged observations over 40 game seconds stops instead of spinning.
The controller then stops choosing new pulls, handles current threats and returns
to the cleared entrance. This closing phase has a further 300-game-second limit
and a separate wall watchdog. A successful attempt requires the living party to
remain together at the entrance without threats for three observed game seconds,
followed by server-confirmed native logout. The viewer remains available for
inspection. After any party death, it ends new pulls, offers and accepts ordinary
party resurrection, then returns. An expired watchdog or failed final observation
is an explicit failure. A quiet party whose ownership is still verified can log
out normally after failure without claiming that it returned to the entrance.
The report retains earlier combat observations and individual cleanup errors.
Full-wipe recovery has its own bounded policy below. A wipe remains a failed
combat attempt even when ordinary recovery and saving succeed.

Setup resumes the same party and preserves its progress, talents, durability and
consumables. It does not reapply kits or teleport a party after gameplay. The
available stages reach the foundry; this is not a full Deadmines completion
controller. Boss checkpoints require native kill events.

New pulls and short advance legs now require the party to be within four
vertical yards as well as within its role distances. A healer on another floor
rejoins to six yards instead of stopping at normal casting range. Fresh pulls
also require positive route and line-of-sight observations; closing defense
does not select a fresh hostile after its engaged enemies clear.
During the return, the healer forms up to six yards so its normal casting
distance cannot leave it outside the entrance's parking area.

An engaged target remains the driver's focus when it flees out of the immediate
threat list. A native kill event or observed dead unit resolves that focus.
Disappearance alone blocks another pull and, after a short observation window,
ends the attempt with an explicit target-attention record. A fleeing focus also
keeps DPS from blindly adopting a different target from the tank.

Frequent observations avoid full nearby scans. Readiness uses the group cache's
in-range objects and observed Z positions for mutual visibility. The driver
yields between expensive rich lookups; when `units.observe` is available it
reads known party health and positions from that cache instead. Missing cached
health stays unknown and cannot trigger resurrection. The runtime hash in each
report establishes whether that optional cache API was actually available.
When required raw player fields are absent, a positive in-range party-frame
observation can supply that evidence. A local game deadline chooses the entrance
even if the supervisor still holds an old destination. Already standing within
three horizontal and three vertical yards is a legitimate arrival, matching the
SDK helper's separate tolerances. A distant route leg that reports success without
displacement remains a recorded stall. A route query that crosses the active
deadline cannot start its old outbound leg when it completes.

Boss checkpoints use an incremental reader of the native append-only logs. It
decodes candidate kill records, retains wall-time filtering for each attempt,
retries an unfinished tail, and detects replacement, truncation and deletion.
On 282,667,381 bytes of unchanged native logs, the prior reader took 19.924 real
seconds per check; the new initial scan took 6.288 seconds and an unchanged
repeat 0.0061 seconds, with identical checkpoint records. Cold and repeated costs
are separate measurements. The benchmark and prior reader are retained under
`transport-trial/`. Frequent polls no longer decode every recorded path again.

When the supervisor observes all five dead, it grants one bounded recovery
window and each driver performs one native corpse run. The driver observes
ghost state before releasing, warms the graveyard route with a 30-real-second
read-only budget, and retains release/route/recovery outcomes. It does not
repeat an uncertain mutation or use a spirit healer. Recovery ends the combat
attempt and does not establish a dungeon success. Regression coverage exists;
the automatic full-wipe branch still needs a native full-wipe observation.

Reports are saved under
`var/local/instances/deadmines/scenarios/deadmines/attempts/<time>-<owner>/report.json`.
They include before/after observations, action failures, game time and ownership.
Current runs also record the client process and controller/SDK source hashes.
The original native event streams remain beside them under `events/`.
New reports archive their source inputs under `source/` and arm the Lua driver
from those captured bytes. Workspace SDK source is only a reference: the loaded
executable hash identifies the actual runtime.

A verified SDK candidate can be selected for only this scenario's next launch:

```powershell
python scripts/deadmines.py setup --instance deadmines --sdk-binary <candidate-path> --sdk-sha256 <verified-sha256>
```

The candidate must match the expected SHA256 and be a native Windows image.
It does not change the shared tool selection or an already running session.
The attempt records the executable actually loaded and its hash.

To change speed, first finish the attempt and confirm its characters are saved
offline. Save/stop only the selected realm, then restart it with the new speed:

```powershell
python scripts/windows_lab.py stop --instance deadmines --json
python scripts/windows_lab.py start --instance deadmines --mode server --speed 8 --json
```

To stop only the scenario's clients and viewer, use:

```powershell
python scripts/deadmines.py stop --instance deadmines
```

To save and stop this isolated realm as well:

```powershell
python scripts/windows_lab.py stop --instance deadmines --json
```

Regression checks:

```powershell
python -m unittest discover -s scripts -p test_deadmines.py -v
python -m unittest discover -s scripts -p test_scenario.py -q
& ./var/local/tools/go/bin/go.exe test ./azsdk/session -run TestDeadminesController -count=1
```

## Findings from the first attempts

On 2026-12-05 the repaired 240-game-second window killed Rhahk'Zor, returned
all five players to the entrance by 287.924 observed game seconds and confirmed
native logout. No further deaths occurred during that window or the subsequent
resume/logout check. Eviscerate's `no_combo_points` refusals changed from 34 to
zero, and the mage's `move_limit` failures from 41 to one. The windows covered
different dungeon sections, so these figures verify behavior rather than measure
a controlled throughput improvement. This was a first-boss exercise; Edwin
VanCleef and the full dungeon were not cleared. The complete review, including
the four deaths after the initial timer boundary, is preserved in
`var/local/instances/deadmines/scenarios/deadmines/exercise-review.json`.

The next 4× attempt reached Sneed's area but lost its healer, required manual
resurrection and exceeded the closing watchdog. It remains a failed automated
attempt. Following controller fixes, an 8× attempt killed Sneed with no deaths
or manual intervention, returned the whole party and confirmed native logout.
It covered 296.709 observed game seconds in 36.977 real seconds before logout.
An independent two-sample clock observation measured 7.9985 game seconds per real
second. These runs used different starting positions/content, so their durations
are not a controlled comparison of combat throughput. The 8× report is under
`attempts/20261205-214831-ae4d5e/report.json` in this scenario directory.

Later foundry attempts were not clears. They exposed route-prefix arrival loops,
geometry waits with the wrong time budget, delayed observations, and an upper-floor
healer separated from the tank on the lower floor. One full party wipe is retained
under `attempts/20261205-230114-5d4474/`. Ordinary corpse recovery returned all five
to the entrance with the verified v1 SDK. Four recoveries completed directly after
a read-only route warmup; the fifth completed on a state-checked retry after a
script task watchdog. These were controlled recovery operations, not an automated
combat success. Raw replies are in `native-portal-recovery-warmup-4x.json` and
`edys-native-recovery-retry.json`.

The world was returned to 4× after later 8× sessions hit real 3–5-second script
execution stalls. The successful 8× Sneed run remains valid; it does not establish
that the same rate is reliable under every load. The clock, readiness barrier,
gameplay outcome and native logout are verified separately. A subsequent short
handoff check selects the v2 SDK by its verified executable hash; it does not
stand in for native tests of v2's friendly-range or repeat-target features.

The next 4× batch retained one pre-combat execution-watchdog failure and two
simultaneous five-client disconnects. Native source shows that the active-session
idle counter consumes accelerated world time; its default 60000 ms therefore
lasts 15 real seconds at 4×. The SDK also services idle movement heartbeats on its
AI loop, while rich lookups can occupy that loop. The server log contains a world
diff larger than the default counter. These are separate risks requiring an
SDK/clock audit; the disconnects alone do not prove a single cause.

An owned trial changed only this realm's active timeout to 240000 game ms and
reloaded its config, preserving a 60-real-second window. With the updated party
frame reads, `attempts/20261205-235939-989bc6/report.json` stayed connected through
858.899 observed game seconds, moved into the dungeon, returned all five to the
entrance area and confirmed normal logout with no deaths. It retained a false
near-goal stall as an error; the arrival guard was then corrected. Controller
changes accompanied the timeout trial, so this is not an isolated causal result.
The temporary setting and its restoration are recorded in
`transport-trial/receipt.json`; no other realm or shared launcher was changed.

The v3 cached-observation candidate passed a read-only native check for all five
players at the cleared entrance. Self and known-party GUIDs matched; scalar
health agreed with the ordinary self API; each pose axis differed by less than 0.05 yard;
RPCs took 9.6–20.1 ms. All five scans returned known empty arrays, so this check
does not demonstrate a nonempty creature scan. Four other-player flag fields
were absent. The consumer preserves that uncertainty and shares one party-frame
fallback per sample. Exact bytes and raw observations are in
`v3-native-probe.json`.

With v3 and incremental checkpoint reads, the next bounded run retained 162
observations with a median gap of 2.163 game seconds and saved all five alive.
It kept a second near-goal false stall as a failed attempt: 2.963 horizontal and
0.600 vertical yards passed the SDK's cylinder but exceeded the controller's
old three-dimensional sphere. That mismatch and the healer's closing distance
were corrected. The retained report is
`attempts/20261206-003732-288145/report.json`. Neither that run nor the short
ending checks establish a Gilnid or full-dungeon clear.

The final short check, `attempts/20261206-010036-7d2bde/report.json`, confirmed
the living party parked together, normal logout for all five, and no cleanup
errors. Its active/closing interval reached 16.489 observed game seconds in
4.144 real seconds before logout; startup and native logout are separate costs.
The timeout trial was then restored to its exact original config with a reload.
The five level-20 characters remain alive and saved in instance 2. This ending
check exercises closing formation; the precise arrival-cylinder and interrupted
route-query cases also have deterministic tests. Automatic full-wipe recovery
still needs its own native exercise.

- Separate solo dungeon logins can create separate instances. Native invitations
  can fail with `not_in_your_instance`. Initial preparation forms the party in
  the shared world, then waits for all five players to observe one another inside.
- Valid event records can have list-valued data. Checkpoint parsing validates the
  shape before accessing a victim, and ignores truncated lines.
- A finishing move could pass local readiness without combo points. The SDK now
  checks its DBC requirement and observed combo count/target. Packet and real-DBC
  tests cover target finishers, caster-only effects and unavailable observations.
- Initial buffs can be refused during a global cooldown. The exercise waits for
  that cooldown and retries once. It selects hostile pull targets and explicitly
  regroups a caster after a movement-limit or line-of-sight refusal.
- Stopping combat tasks at a timer boundary left a resolving pull undefended.
  Four characters died immediately after the first window. Normal corpse runs
  recovered them. The closing phase and confirmed logout address this lifecycle
  failure; an alive final snapshot alone does not prove a safe handoff.
- One portal recovery returned `moving` while its character was already alive.
  Its snapshot contained temporarily empty gear and stale health. The raw evidence
  was shared with the SDK compatibility workstream for a bounded transfer-settle
  fix. This exercise does not treat that failed helper result as failed resurrection.

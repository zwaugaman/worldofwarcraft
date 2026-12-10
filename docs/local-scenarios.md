# Local raid and leveling scenarios

The two presets use the installed AzerothCore 3.3.5a realm and real headless game
clients. Combat, XP, quests, movement, spells, deaths and loot come from the server.

| Mode | Starting state | Goal |
|---|---|---|
| `raid` | Ten level-80 Alliance characters: two tanks, three healers, five DPS; non-raid blue gear at item level 200 or below; trained spells, bags and supplies | Kill Anub'Rekhan (entry 15956) in Naxxramas, map 533, 10-player normal |
| `leveling` | A new level-1 Human Arms Warrior in Northshire; ordinary starting equipment, spells and money | Reach level 60 through play |

This server has the **Wrath level-80 encounter**. The original level-60,
40-player Naxxramas encounter would require a different server/content version.
The leveling goal of 60 is independent of the raid's starting level.

## Native Windows setup

From the repository root in PowerShell:

```powershell
./scenario.ps1 build
./local.ps1 start
./scenario.ps1 check raid
./scenario.ps1 setup raid
./scenario.ps1 status raid
```

`setup raid` creates dedicated non-GM accounts and fresh characters, equips them
while offline, forms a real raid in Stormwind, then stages the same raid inside
Anub'Rekhan's room with the stock admin teleport and ordinary movement. New
instances reset offline login positions to their entrance, so staging is verified
from live positions. The planned start is about 63 yards from the boss and clear
of the pre-boss Venom Stalker patrol.
It logs the raid in and starts a dedicated viewer/command center. It **does not
pull the boss or attach LLM controllers**. Talents remain unspent for controllers
to allocate. All role assignments, names and applied kits are in the saved plan.

The launcher prints its viewer and RPC URLs. The viewer's command page can run
Lua through each character's session; `wow` also uses the printed RPC port via
`$env:WOW_PORT` and selects a character via `$env:WOW_CHAR`. Scripts and events can be inspected
before any combat starts. Ordinary group conversion is available as
`group.raid()`; `group.info().raid` confirms the server's group type.

```powershell
./scenario.ps1 setup leveling
./scenario.ps1 status leveling
./scenario.ps1 stop leveling
./scenario.ps1 stop raid
```

`setup` is resumable and reuses the saved scenario rather than resetting it.
`start` reconnects an already prepared scenario. `stop` requests normal logout,
waits for server-confirmed offline characters and then stops only the scenario's
owned client/viewer processes. It leaves the realm and other sessions running.
It refuses to force a character out of combat. Account ownership is checked
before preparation; existing accounts outside the saved scenario are refused.

After an encounter is completed, `./scenario.ps1 resume raid` reconnects the
saved characters without preparation teleports or a new viewer. It reports
native character identities and current observations; it does not claim a fresh
boss is ready or attach combat tasks. A progression controller must separately
verify the saved instance, raid membership and its next encounter. `start`
retains the original single-encounter staging/readiness behavior.

Before the first pull, reconnecting a prepared raid stages it together again:
uncompleted instances can relocate characters during login. Once recorded combat
against this encounter begins, `start` preserves progression and does not perform
preparation teleports. Live verification requires each character to see all nine
other raiders, in addition to the raid roster and boss checks.

For a realm previously created with the local launcher's named-instance support,
pass `-Instance <name>` to every command. The scenario inherits that realm's
ports, databases and simulation clock, and allocates separate client/viewer ports.
Stop these scenario sessions before stopping or changing the speed of their realm.

## Two concurrent raids

Each named realm has its own MySQL data directory, authentication/world processes,
ports and simulation clock. Game assets and executables are shared. Scenario RPC
and viewer ports are reserved under a global lock, so simultaneous launches cannot
select the same port pair.

With the default raid already prepared, create a second realm and raid:

```powershell
./local.ps1 start -Instance raid-b -Mode server
./scenario.ps1 setup raid -Instance raid-b
python -X utf8 -u scripts/raid_concurrency.py run --instances default raid-b --seconds 45
```

The scenario setup builds missing game-data lookups for a server-only realm.
The concurrency runner uses bounded Lua tank, healer and DPS scripts. It first
damages A's boss while B stays idle, then overlaps both native encounters. It
records server/process/port isolation, simultaneous combat, per-character damage
and healing, deaths and cast failures. A wipe is recorded as a wipe; a passing
concurrency result does not mean either raid won.

`--seconds` counts observed game seconds independently in each realm. Wall-time
watchdogs detect a stalled clock. Each actor's probe records spell IDs/ranks,
readiness blocks and bounded action diagnostics, so unavailable spells, ordinary
misses and encounter knockups can be distinguished from SDK failures.

The measured window ends before administrative cleanup. The runner logs the
scenario characters out normally, restores health/equipment while offline and
stages both raids for reuse. Native combat events remain in each realm's event
stream. Reports and restoration logs are in `var/local/concurrency/<UTC-time>/`.
The default and second raid's viewer URLs are printed; both remain available.

The December 5 acceptance test also stopped the second server and verified that
the first retained its world PID, ten healthy raiders and working RPC, then
restarted and restored the second server. The raw report records those checks
separately from the combat outcome.

## Repairing training without replacing a kit

`aztrain` previews missing class, class-quest and riding training at each named
character's current level. It uses the same starter/prerequisite calculation as
new trained kits. Build it separately from running scenario executables:

```powershell
go build -o var/local/training-tools/aztrain.exe ./cmd/aztrain
$env:LEEROY_DB_ADDR = '127.0.0.1:3306' # use the intended realm's MySQL address
& ./var/local/training-tools/aztrain.exe Eleth Eadwina
```

The default command only reads the database and prints JSON, including online
state and proposed spell/skill additions. For a named realm, select its MySQL
port rather than the default realm's. `LEEROY_DATA` can select another game-data
directory; otherwise the tool finds the repository's `data/`.

After logging the intended roster out, apply only its training:

```powershell
& ./var/local/training-tools/aztrain.exe --apply Eleth Eadwina
```

Every named character must be offline before any writes occur. One transaction
adds the roster's missing eligible spells and necessary skills. Existing gear,
bags, consumables, talents, XP, money, quests, pets, position, health and weapon
skill progress are preserved. Reapplication makes no further changes. This tool
does not log characters out or replace their kit. Previewing an online character
cannot include spellbook changes that the server has not saved yet.

The repair cancels database reads and writes through one 30-second context.
Missing, empty, truncated or changed-layout training DBC files fail before any
repair writes, rather than producing a partial spellbook.

To verify repair behavior, the opt-in test creates and removes its own uniquely
named database; it never edits the live character databases:

```powershell
$env:LEEROY_TEST_TRAINING_REPAIR = '1'
$env:LEEROY_REQUIRE_TRAINING_TESTS = '1'
go test ./internal/bench/loadout -run 'TestTraining|TestTrainedSpells' -v -count=1
```

## Autonomous benchmark runs

The native launcher prepares and observes sessions. It does not run the Unix
benchmark supervisor, enforce the benchmark clock or start an AI experiment.
For autonomous agents with judges, pause/resume and reports, use the existing
`azbench` harness in its supported Unix environment:

```sh
bin/azbench check suite/tasks/anubrekhan.yaml --model sol
bin/azbench run suite/tasks/leveling-60.yaml --model sol
```

The raid allows 120 simulation minutes and judges one kill checkpoint for
Anub'Rekhan. The Spider Wing achievement includes other bosses and is therefore
not the goal. The leveling task allows seven simulation days; deaths permit
recovery. A timeout shows progress rather than claiming the character reached 60.
Both tasks also accept `--model none` for sessions and judges without AI usage.

The raid task also defines a `sol` roster, but the stock Unix supervisor does not
perform the native launcher's group formation and live teleport steps. Add or
verify that preparation before treating a harness run as an equivalent isolated
boss test: a new in-instance login otherwise starts at the instance entrance.
The ten-player normal difficulty is the default for these fresh characters/groups
and is checked by native status before claiming live readiness.

## Evidence and limits

Each realm stores scenario artifacts under `var/local/[instances/<name>/]scenarios/`:

- `raid/plan.json` and `leveling/plan.json`: exact roster, roles, task, conditions and kits.
- `state.json`: setup phase, provisioned account IDs and scenario ports.
- `preflight.json`: read-only game-data checks, including equipment eligibility,
  spawn/script, staging distance and map assets. This is not proof of live play.
- `status.json`: observed positions, level/XP, health, combat, group membership,
  unspent talents, boss and raid difficulty when connected. Per-character
  `controller_evidence` identifies live SDK Lua tasks and active probe metadata;
  native AI and LLM attachment/activity remain unknown without their own source.
  Finished, failed and stopped tasks are historical evidence.
- `events/*.events.jsonl`: persistent native event streams; `commands.jsonl`: viewer actions.

A successful command, a missing boss or a damaged boss is never counted as a kill.
Native status requires a recorded `kill` or `party_kill` event naming creature
15956 before `kill_confirmed` becomes true. Reaching 60 requires observed level 60.
These presets establish repeatable starting conditions; they do not establish
that a chosen controller can win the raid or reach level 60.

Live follow-up testing caught missing high-rank heals in the first prepared
rosters. Training now includes spells implicitly learned from starting class
skills, then resolves trainer prerequisites, quest rewards and learn effects
together. The training-only `aztrain` tool defaults to a preview and requires the
entire named roster offline for `--apply`; it adds eligible spells and necessary
skills without reapplying gear or resetting progression. Native verification
confirmed Holy Light 48782 and Healing Touch 48378 in both test realms.

Status collection can record one retry for a transient Lua observation deadline;
repeated failures remain errors. Preparation waits for the transfer to release
movement control and checks each settled staging position. A successful movement
whose position does not hold gets one recorded ordinary-movement retry. These
retries do not replay combat actions or claim a boss kill.

Gear generation is shared between the native tool and benchmark harness in
`internal/bench/loadout`. It excludes raid sources and resolves reference loot
with bounded traversal instead of a large recursive SQL join.

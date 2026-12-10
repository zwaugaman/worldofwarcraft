# server

The local AzerothCore 3.3.5a server the agents play on, and the tools around it.

| Path | What it is |
|---|---|
| `azerothcore/` | Upstream [azerothcore-wotlk](https://github.com/azerothcore/azerothcore-wotlk) checkout (gitignored) |
| `override.yml` | Compose overrides layered on `azerothcore/docker-compose.yml` |

All commands run from the repo root. First-time setup (clone, build, client data) is in the [root README](../README.md).

The [AzerothCore compatibility audit](../docs/azerothcore-compatibility.md) records the upstream revisions checked,
SDK fixes, and verification results from December 5, 2026.

Run `python scripts/check_azerothcore_compatibility.py` from the repository root to check the SDK against the
existing server headers. This runs the full client/session suites, SDK vet and a standalone SDK build, and writes
a report under `var/local/compatibility/check/`. A missing checkout fails the check. CI also checks the audited
revision and current upstream on Windows and Linux.

## Running the server

```sh
just up        # docker compose -f server/azerothcore/docker-compose.yml -f server/override.yml up -d
just down
just logs      # the worldserver's console
just restart   # recreate the worldserver (after just server-build)
```

Always pass both compose files. `override.yml` sets `name: server`, which pins the
compose project name, so the volumes are always `server_ac-database` (MySQL) and `server_ac-client-data` (maps,
vmaps, mmaps, DBC files) whatever directory compose runs from.

What `override.yml` changes, on `ac-worldserver` only:

| Setting | Value | Why |
|---|---|---|
| `AC_WARDEN_ENABLED` | `0` | The headless client can't answer Warden anti-cheat probes |
| `AC_PLAYER_SAVE_INTERVAL` | `15000` (ms) | The judge reads progress from the DB; the default is 15 minutes |

Any `worldserver.conf` key can be set the same way, as `AC_<KEY>` (dots become `_`, camelCase becomes SNAKE_CASE).

## Simulation speed

The live world's speed is fixed at startup. `1` is normal, `0.5` is half speed,
and `2` is double speed; the supported range is `0.1` through `10`.
Movement, combat, cooldowns, auras, respawns, transports and Lua waits follow
game time. Model calls, network deadlines, recordings, pathfinding CPU budgets,
script execution limits and benchmark time limits use real time.

On the native Windows lab:

```powershell
python scripts/windows_lab.py start --speed 2
python scripts/windows_lab.py status
```

Named instances accept the same option, for example
`start --instance sandbox --speed 0.5`. Each instance remembers its last speed;
a new instance defaults to `1`. Use `--speed 1` to explicitly return to normal.

If already running, use `stop`, then `start --speed 0.5`. A start request with a
different speed fails before changing configs or launching services.

With Docker, first rebuild once with `just server-build`. This runs
`python server/prepare.py`, which applies the checked clock adaptation to the
gitignored AzerothCore checkout. Then set the speed in the shell used for both
the server and benchmark:

```sh
export LEEROY_SIM_SPEED=2
just up
just run travel --model opus
```

`just` supplies `LEEROY_SIM_CLOCK`, the shared server clock file. Standalone
`azsdk` clients must receive that file's absolute host path in
`LEEROY_SIM_CLOCK`; they read the server's speed and game epoch automatically.
If `LEEROY_SIM_SPEED` is also set, it must match. A stock server/client setup
without either variable continues to use ordinary real time.

The clock file is part of the world's persistent state: keep it with the
database, including when switching back to `1`. It preserves the game epoch
across restarts so saved cooldown and respawn dates do not jump backward.
The native lab keeps it in `var/local/simulation/clock.state`; Docker keeps it
in `server/azerothcore/env/dist/etc/leeroy-clock.state`. Offline time advances
at normal speed. One worldserver owns each clock file.
Clock checkpoints tolerate brief Windows reader locks without blocking world
updates. A persistent write failure stops the server with an error; malformed
or overflowing timestamps are rejected without replacing the saved checkpoint.

Use the adapted headless clients for scaled worlds. An unmodified 3.3.5a game
client has its own real-time movement and animation clock; use `1` for human
play. Acceleration remains subject to the machine's capacity and model latency.
Lua `now()`, `os.time()`, event timestamps seen by Lua and `wait()` use game
time; `simulation_speed()` returns the current multiplier. Recording envelopes
and diagnostic timestamps stay on real time for the viewer.

Benchmark runs record `simulation_speed` in `run.json`. A resumed run must use
its original speed; scaled runs are local experiments and cannot be published
as standard benchmark results. Existing manifests without this field mean `1`.

For a native source build, run `python server/prepare.py` before your usual
AzerothCore build and rebuild `azsdk` from this checkout. The adaptation is
idempotent and refuses incompatible upstream hooks before writing any changes.
On Windows, a complete native build can be staged under
`var/local/server-builds/<build>/` (DLLs first, `worldserver.exe` last). New
launches select the newest executable there or in `var/local/server/`; running
worlds keep their existing executable.

### Verifying speed changes on Windows

Run `./local.ps1 check` for the native build and SDK regression suite. For live
gameplay, use a **stopped, isolated test instance**:

```powershell
python scripts/verify_simulation_speed.py --instance speed-check
```

The verifier runs at `0.1`, `0.5`, `1`, `2`, `10`, then `1` again, saving and
restarting between rates. It checks ordinary character movement against saved
server positions, jumping, casts, cooldowns, aura timers, Lua waits, real-time RPC
timeouts and viewer records. It also rejects mismatched clients and changes to
a running world's speed. It saves and stops its test world on completion or
failure and writes `var/speed-tests/gameplay-regression.json`. It refuses the
default world and an instance that is already active. No model calls are made.

The standalone clock fault tests need a C++17 compiler. From a Visual Studio
developer shell, compile the probe and run its Python suite:

```powershell
New-Item -ItemType Directory -Force var/speed-tests | Out-Null
cl /nologo /std:c++17 /EHsc /Fovar/speed-tests/clock_test.obj /Fevar/speed-tests/clock_test.exe server/simulation/clock_test.cpp
python -m unittest discover -s scripts -p test_simulation.py
```

## Network ports

Ports are upstream's defaults and the override doesn't touch them:

| Port | Service |
|---|---|
| 3724 | authserver (`ac-authserver`) |
| 8085 | worldserver (`ac-worldserver`) |
| 7878 | worldserver SOAP |
| 3306 | MySQL (`ac-database`, root password `password`) |

## Accounts

```sh
just build                          # builds bin/azbench (and the other tools)
bin/azbench account <user> <pass> [gmLevel]
bin/azbench account agent1 agent1   # non-GM
bin/azbench account dev dev 3       # GM level 3
```

`account` computes the SRP6 salt and verifier itself and writes them to `acore_auth.account` over the database
port (3306), so the database container must be running. Details:
- The username is upper-cased (as the client does); it must be alphanumeric, at most 16 characters.
- An existing account is reset: new salt and verifier, so the new password applies.
- GM access is always cleared first; a `gmLevel` other than 0 then adds an `account_access` row for all realms
  (`RealmID -1`). `gmLevel` is one digit; 3 is the usual full GM.
- Accounts are created with expansion 2 (Wrath).

GM accounts are for development and testing only: GM level 3 unlocks dot-commands like `.levelup`, `.additem` and
`.tele`, which are handy for setting up a scenario and unfair in a benchmark. Scored runs use non-GM accounts
(`azbench run` creates one per agent).

## Observing with a real client

A 3.3.5a game client can log in next to the agents. In the client's `Data/<locale>/realmlist.wtf`:

```
set realmlist 127.0.0.1
```

The realm list the authserver hands out comes from `acore_auth.realmlist`; its `address` must be reachable from the
client (`127.0.0.1` when the client runs on the same machine).

Log in with a GM account (`bin/azbench account dev dev 3`) and, in game:

| Command | Effect |
|---|---|
| `.gm on` | GM mode |
| `.gm visible off` | Invisible to players (and so to the agents' clients) |
| `.cheat god on` | Can't be killed |
| `.appear <name>` | Teleport to a character |

`GM.LoginState` and `GM.Visible` default to `2` (last saved state), so GM mode and invisibility persist across
logins once set. Invisibility doesn't hide chat: a `/say` from an invisible GM is still heard by players nearby,
and so by the agents.

## Resetting characters

`bin/azbench reset <Char>...` does this. By hand: to delete a character so its name can be used again, soft-delete it in SQL (with the character logged out), then
restart the worldserver, which caches character names:

```sh
docker exec -i ac-database mysql -uroot -ppassword acore_characters <<'SQL'
UPDATE characters SET deleteInfos_Name = name, deleteInfos_Account = account, deleteDate = UNIX_TIMESTAMP(),
  name = '', account = 0 WHERE name = 'Agentone';
SQL
docker restart ac-worldserver
```

This is the same update the server does when a player deletes a character. The restart disconnects every player, so
don't do it during a run. The in-game alternatives don't work here: `.character erase` is console-only, and
`.character deleted delete` isn't available to GM level 3 in game.

## Logs

| Where | What |
|---|---|
| `server/azerothcore/env/dist/logs/Server.log` | worldserver log |
| `server/azerothcore/env/dist/logs/Errors.log` | worldserver errors |
| `server/azerothcore/env/dist/logs/Auth.log` | authserver log |
| `server/azerothcore/env/dist/logs/DBImport.log` | database import (first boot, updates) |
| `docker logs ac-worldserver` | worldserver console output (`docker logs -f ac-worldserver`) |

Each container mounts `server/azerothcore/env/dist/logs` as `/azerothcore/env/dist/logs`.

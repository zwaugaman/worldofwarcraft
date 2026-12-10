# Local Windows installation

[Shared workstream notes](docs/workstreams.md) connect the leveling, raid,
concurrency, compatibility, clock, viewer and Jev work and their evidence.

Live startup speeds from `0.1` to `10` are available to every local chat through
the shared launchers. See [simulation-speed.md](docs/simulation-speed.md) for
commands that work from any folder, the user-wide skill and controller timing.

For coordinated early leveling of Leeroywar and Leeroymage, see
[duo-leveling.md](docs/duo-leveling.md). It includes run, status and stop commands.

The optional graphical client can be opened and closed with `./observer.ps1 on`
and `./observer.ps1 off` while the simulation continues. `./observer.ps1 capture`
adds a native 3D frame to the dashboard. See [graphical-observer.md](docs/graphical-observer.md)
for the dedicated observer login, screenshots and isolated realms.

Raid and starting-zone leveling presets are available through `./scenario.ps1`.
See [local-scenarios.md](docs/local-scenarios.md) for the Anub'Rekhan 10-player
setup, the level-1-to-60 preset, observation commands and controller requirements.

This folder contains the files copied from `pthm/leeroy` at commit
`e3d7b70c3e14e65fafc5fa02c6f8e7a8d8a46d90`. Its original download is archived in
`var/local/source-download/`; this folder's existing `.git` was preserved.

The local installation runs native Windows executables. Docker and WSL are not
required for these headless clients and the viewer. The upstream `azbench`
supervisor still requires a Unix environment.

From PowerShell in this folder:

```powershell
./local.ps1 doctor
./local.ps1 check
./local.ps1 start
./local.ps1 status
./local.ps1 verify
./local.ps1 fight
./local.ps1 stop
```

`doctor` checks the installed tools, native server executables, DLLs, config
sources, and game data. It runs each server's `--version` to catch missing DLLs
or Windows Application Control blocks before startup. `check` builds the native
Go tools and runs their Go and Python tests. It writes separate executables under `var/local/windows-check/`
so a check does not replace a running tool. This is also the Windows CI job.
The check includes all `scripts/test_*.py` suites, loadout tests and the raid
policy harness. SDK Lua and embedded-asset changes also trigger Windows CI.
No running server is required for `check`; tests requiring unavailable game data
are skipped. The Unix benchmark supervisor is outside this command's scope.

## Multiple isolated local worlds

Give each test world a name and its own simulation speed:

```powershell
./local.ps1 start -Instance slow -Speed 0.5
./local.ps1 start -Instance fast -Speed 2
./local.ps1 list
./local.ps1 status -Instance slow
./local.ps1 verify -Instance fast
./local.ps1 fight -Instance fast
./local.ps1 stop -Instance slow
./local.ps1 stop -Instance fast
```

For lighter concurrent tests, select a launch mode:

```powershell
./local.ps1 start -Instance slow -Speed 0.5 -Mode headless
./local.ps1 start -Instance fast -Speed 2 -Mode server
```

| Mode | Services started |
|---|---|
| `full` (initial default) | MySQL, authentication, world, two character sessions, web viewer |
| `headless` | MySQL, authentication, world, two character sessions; no viewer |
| `server` | MySQL, authentication and world; attach your own clients if needed |

Every mode runs background processes without visible windows or an interactive
console. Helper commands have closed standard input unless input is explicitly
piped to them. `verify` checks only the services required by the saved mode and
also checks owned processes for visible windows. Modes are saved per instance;
omit `-Mode` to reuse one, or stop the instance and use `-Mode full` to restore
the viewer. Python accepts the equivalent `--mode` option on `start`.
Client modes report startup complete only after both Lua APIs respond and both
characters have written fresh state samples from the current client process.

The lighter modes skip generating the viewer's `wowbench` lookup database. Full
mode initializes it when first needed. For database-backed tools in a lighter
mode, run `azworld setup` with that instance's `LEEROY_DB_ADDR` first.

Status and list commands inspect Windows' listener table without connecting to
each service. Helpers share a locked process ledger, and scenario operations use
the realm's operation lock. Stopping an instance saves the world, stops all its
recorded helpers (including scenario sessions and probes), then stops its MySQL.
Helper termination validates the executable and creation time on the exact Windows
process handle it will stop, so a replaced ledger entry or reused PID cannot redirect
shutdown to another process. Malformed ownership records fail explicitly.

For scripts and concurrent controllers, use structured results and a bounded wait:

```powershell
./local.ps1 start -Instance slow -Mode headless -Speed 0.5 -Json
./local.ps1 wait -Instance slow -Timeout 180 -Json
./local.ps1 status -Instance slow -Json
./local.ps1 stop -Instance slow -Json
```

`-Json` emits one result on standard output, with `ok` and `action` fields;
progress and helper output go to standard error. Runtime failures return a
nonzero exit code and a JSON error with the available instance status. Python
offers the same `--json` and `wait --timeout <seconds>` options. `wait` is read-only:
it neither starts services nor cancels a launch when its real-time deadline expires.
It checks the actual client APIs, fresh state samples and, in full mode, viewer HTTP
content. A listening socket alone does not establish readiness.
The same deadline covers metadata sharing retries and HTTP connection, headers and
body reads. A service streaming occasional bytes cannot keep a readiness wait alive
past its deadline. Status uses a two-second budget for its optional session probe;
timeout errors reuse the last status snapshot without starting another probe.
HTTP deadlines share a lazy per-process scheduler rather than starting a timeout
thread for every RPC. Each request retains its own absolute deadline and socket;
cancellation drains an expiry already in progress before response teardown. Canceled
queue entries are compacted, and the scheduler exits after one second without work.

Each instance records lifecycle stages and its launcher's PID, executable and
creation time in `lifecycle.json`. Status distinguishes `starting`, `stopping`,
`failed` and `interrupted` from `running` and `stopped`; a completed world losing
required services becomes `degraded` or `crashed`. An exited or reused launcher PID
cannot leave a world falsely marked ready. A competing command fails without
replacing the active operation's state. Direct Python `start()` and `stop()` calls
use the same operation lock as the CLI. Use one selected instance per Python process.

The two-realm raid runner (`scripts/raid_concurrency.py run --instances <a> <b>
--seconds 45`) measures preparation, first damage and combat in each realm's
observed game time. `--seconds` means game seconds, so 45 seconds takes about 90
real seconds at 0.5× or 22.5 at 2×. Each actor's Lua start timestamp determines
its combat window; a separate wall-time watchdog detects stalled clocks or RPCs.
The runner claims idle actors with a unique token and records its task IDs before
arming. Partial preparation is cleaned up too. Reports retain combat snapshots,
successful metrics and individual cleanup errors. Cleanup and fixture restoration
are attempted independently for both affected realms even when one fails.
Completed raids clean up in separate jobs while the other realm continues to be
observed. Failure cleanup also starts independently in both realms. A job already
in progress is joined once; the runner preserves the final metrics and errors
before releasing either operation lock or starting fixture restoration.
Each realm has its own supervisor for snapshot RPCs, game-time deadlines and
cleanup. A blocked RPC or report write does not hold up another realm's stop.
Progress writes are coalesced to about once per second, with a final flush.
The report keeps the latest 256 observation batches; `sampling` records retained
and dropped batches and the total observation count per realm. Full combat metrics
and event streams remain available. Combat overlap requires both realms to remain
active and their observations to have started within the preceding second; stale
or slow acknowledgements do not establish overlap.
Actor RPCs reuse at most ten workers per realm through preparation, observation
and cleanup, then join them before releasing the operation locks. Caller deadlines
and context follow work onto those threads. A failed batch drains its running
callbacks before cleanup can begin; nested actor queries run inline to avoid
exhausting their own pool. Python callers can also wrap repeated `each()` or
`collect()` calls in `with raid.actor_workers():`; standalone calls release their
workers when they return.
After the measured endpoint and owned probe stop, actors receive administrative
extraction before potentially slow metric reads. Metrics retain their original
game-time bounds and raw logs. Reports label this as `administrative_extraction`,
including attempted and acknowledged requests and individual errors; encounter
completion and a safe native withdrawal remain separate outcomes.
Automatic restoration checks every actor first and refuses an actor owned by
another controller or running an unrelated task.

If a launcher is interrupted, its owned world is preserved. Inspect status, then
retry `start` to finish setup or use `stop` for normal saving and shutdown. These
operations never adopt another instance. Validation failures, such as asking to
change a running world's mode, preserve its previous successful lifecycle state.

These worlds can run at the same time, including while the original world is
running. Each gets its own MySQL process and fresh databases, authentication and
world servers, client daemon, viewer, logs, events, screenshots, command history
and simulation clock under `var/local/instances/<name>/`. They share the installed
tools, native server executables and game assets. Character names are the same
in each world; their accounts, characters and progress belong to separate databases.
No characters or database files are copied from the original world.

The first start initializes MySQL, imports the stock databases and applies upstream
updates; this can take several minutes. Later starts retain that instance's data.
Six free loopback ports are assigned on creation and kept in its `instance.json`,
including while it is stopped. `list` and `status` show the actual ports and viewer
URL. If another program takes a reserved port, startup fails without controlling
that program. Names use lowercase letters, digits and hyphens, starting with a letter.

Speeds range from `0.1` to `10` game seconds per real second. Stop an instance
before changing its speed. Omitting `-Speed` reuses its saved speed (or uses 1
for a new world); an explicit `LEEROY_SIM_SPEED` environment variable is also
accepted. Its server and clients use the same private clock file. Saving and
normal server shutdown happen before its database is stopped. Commands for
different instances can run in separate terminals; simultaneous mutations of
the same instance are rejected until the active command finishes.

Without `-Instance`, commands still address the original `default` world in
`var/local/`, using the original ports. `build` and `check` operate on shared tools.
For direct Python use, pass `--instance <name>` to `windows_lab.py`,
`windows_verify.py`, or `two_character_combat.py`; `windows_lab.py start` also
accepts `--speed`. `wow` can target an instance using its RPC port in `WOW_PORT`
and a character in `WOW_CHAR`; use `LEEROY_DB_ADDR=127.0.0.1:<mysql-port>` for
database-backed tools such as `azworld` and `azaccount`.

`verify` checks that the ports respond, both expected characters are in the
world and return their own state over RPC, the viewer serves both characters,
and both event streams contain recent character state samples. It does not start
services or issue gameplay commands. `doctor` and `verify` return a failing exit code if any required check
fails; their latest reports are `var/local/windows-check/doctor.json` and
`var/local/windows-check/verify.json`.

The wrapper works from any current directory. It uses the downloaded Go
toolchain when available, otherwise `go.exe` on PATH, and accepts either the
Windows `py` launcher or `python.exe` (Python 3.10+). It preserves the caller's
current directory and reports failed commands. To replace binaries with
`./local.ps1 build`, the tools are first compiled into a separate build directory.
The build becomes available to new launches only after every executable has
been produced and checked. Running executables and existing game sessions keep
running. The build also refreshes `bin/` where Windows permits; files locked by
a running process retain their previous version there. The launchers select the
staged version for the next start, or a newer manually built variant if present.

Native builds and checks discover all command packages except the Unix-only
`azbench` supervisor. This includes the scenario and asset tools. A failing build
does not replace the previous build selection. Build records and executables
are kept under `var/local/tool-build.json` and `var/local/tool-builds/`.
`check` uses separate output and does not publish a build.

The local, scenario, observer and command-center scripts share tool discovery.
They accept the downloaded Go toolchain or Go on PATH, and try the Python
launcher followed by compatible Python executables. Python runs in UTF-8 mode;
an interpreter probe can fail without preventing fallback. A failed script is
reported once, without running it again through another interpreter. Native Go
commands select Windows and the host architecture even if the caller has
cross-compilation settings, and restore those settings afterward.

The Python launchers read saved JSON as Unicode independently of the Windows
code page, including UTF-8 BOMs and UTF-16 files written by PowerShell. Scenario
plans and state retain non-ASCII paths when using the direct Python commands.

Use PowerShell 7 when running the wrapper. If a shell's execution policy blocks
`.ps1` files, the runtime commands are also available directly, without changing
that policy:

```powershell
python scripts/windows_verify.py doctor
python scripts/windows_lab.py start
python scripts/windows_verify.py verify
python scripts/two_character_combat.py
python scripts/windows_lab.py stop
```

`start` opens background services, logs both characters into the world, and starts
the viewer at <http://127.0.0.1:8800/>. `fight` has both characters attack the same
low-level creature using normal movement and combat. It writes decoded server
combat messages and per-character damage to `var/local/combat-result.json` and a
timestamped copy. It fails unless both characters have positive damage against
the same enemy GUID. The persistent JSONL event streams are in `var/local/events/`.

For direct Lua control, select a character on the shared daemon:

```powershell
$env:WOW_PORT = '8780'
$env:WOW_CHAR = 'Leeroywar'   # or Leeroymage
./bin/wow.exe status
./bin/wow.exe 'return me.name()'
```

`WOW_CHAR` is optional for a daemon running a single character. Windows uses
the loopback TCP API; Unix also offers a local socket. `wow -f` accepts native
Windows paths, including spaces and Unicode. The daemon must have a Lua
workspace configured for file loading (the `workspace` field in a character's
config, or `-workspace` for a single character); only files inside it may load.

Lua files and piped input accept UTF-8 (with or without a BOM), and UTF-16 with
a BOM, including files written by Windows PowerShell's `Out-File`. CRLF line
endings and Unicode text are preserved. Malformed encodings produce an error.
PowerShell 7 is preferable for piping Unicode text to native commands, since
the shell's own output encoding also affects what reaches the executable.

The native tools also accept these encodings for `azsdk -config`,
`azscenario apply` plans, and `azassets -index`. Unicode paths remain intact,
and invalid encodings or malformed JSON report the filename.

`wow` returns a nonzero exit code on connection failures, HTTP errors, malformed
RPC replies, and RPC errors such as selecting a missing character. Subscription
changes and the legacy `-c` command stop if their initial read fails. This makes
`$LASTEXITCODE` reliable in Windows automation. `WOW_PORT` must be 1–65535;
connection attempts time out after three seconds while normal event waits can
still run for their requested duration.

The standalone command center can run alongside the built-in viewer:

```powershell
./command-center.ps1 -Port 8801
./command-center.ps1 -Port 8802 -ReadOnly -Screenshots 'C:\My captures\'
./command-center.ps1 -Port 8802 -Stop
```

Each launch uses a separate executable under
`var/local/command-centers/<port>/<build>/`, so starting another viewer does not
overwrite an executable Windows has locked. A healthy viewer is reused only
when its process identity, port ownership, and settings match. An occupied port
belonging to another application is left untouched. `-Stop` checks the saved
executable path and process creation time and stops only that command center.
Screenshots paths can contain spaces, Unicode, and a trailing backslash.

The characters are **Leeroywar** (human warrior) and **Leeroymage** (human mage).
Their game accounts are `leeroywar` and `leeroymage`, with matching passwords.
Both accounts have GM level zero. A separate `leeroyadmin` account with a matching
password is used only to request a normal world-server shutdown over local SOAP.
`stop` asks the server to save and shut down before stopping MySQL.

All services bind to `127.0.0.1`. The ports are MySQL `3306`, authentication `3724`,
world `8085`, SOAP `7878`, Leeroy RPC `8780`, and viewer `8800`. Local database
credentials follow the upstream defaults: `root:password` and `acore:acore`.
Server logs and console output are in `var/local/logs/`.

Downloaded dependencies and generated runtime files stay under the ignored
`var/local/` and `data/` directories:

- Go 1.27.4, MySQL 8.4.13.1, Boost 1.87.0, and FireDaemon OpenSSL 3.5.10.
- AzerothCore checkout in `server/azerothcore/`, with all stock scripts compiled.
- Official `wowgaming/client-data` v20.0 maps, collision data, navigation meshes,
  and DBCs in `data/`. The optional graphical WoW client assets are not required.

`./local.ps1 build` rebuilds the Windows-compatible Go tools. `cmd/azaccount`
uses the existing account provisioning code independently of the Unix supervisor.
`world/dbsetup.go` accepts both the older `creature.id` schema and the current
`creature.id1` schema; gear and road lookups use the normalized spawn table.

The native server was configured in `var/local/acore-build/` with Ninja, the
installed Visual Studio 2022 Build Tools, Release mode, `SCRIPTS=static`, and
`TOOLS_BUILD=maps-only`. Build output is recorded in `var/local/acore-build.log`.
The server uses the upstream anti-cheat override (`Warden.Enabled=0`) required by
the headless client, and saves players every 15 seconds.

# Live simulation speed for every chat

The maintained Windows installation in
`C:/Users/zwaug/Documents/Repos/worldofwarcraft` is shared across local chats.
Any chat with command execution on this computer can use its launchers from
any folder or worktree. The user-wide `$leeroy-simulation` skill at
`C:/Users/zwaug/.codex/skills/leeroy-simulation/SKILL.md` provides the same entry
point. A chat can read this guide directly if the skill is absent from its
current skill list. Remote chats need access to this computer to run its worlds.

## Select a realm and speed

Use an existing realm assigned to the task, or choose a unique name for a new
chat-owned world. The following PowerShell commands work outside this checkout:

```powershell
$leeroy = 'C:/Users/zwaug/Documents/Repos/worldofwarcraft/scripts/windows_lab.py'
python $leeroy list --json
python $leeroy start --instance my-speed-run --speed 2 --mode full --json
python $leeroy wait --instance my-speed-run --timeout 180 --json
python $leeroy status --instance my-speed-run --json
```

Replace `my-speed-run` with your realm name. Names start with a lowercase letter
and contain lowercase letters, digits and hyphens. The first start imports fresh
databases and can take several minutes; later starts retain the same party and
progress. `wait --timeout` is a bounded readiness check in real seconds. Status
reports the actual ports, viewer URL, mode and saved speed. `list` and `status`
inspect services without issuing gameplay commands.

| Startup speed | Game time per real second |
| --- | --- |
| `0.1` | 0.1 seconds |
| `0.5` | 0.5 seconds |
| `1` | 1 second (normal) |
| `2` | 2 seconds |
| `10` | 10 seconds |

Any finite number from `0.1` through `10` is supported. Speed is fixed at server
startup. To change it, stop attached scenario controllers, save and stop the
owned realm normally, then restart the same name:

```powershell
python $leeroy stop --instance my-speed-run --json
python $leeroy start --instance my-speed-run --speed 0.5 --json
```

Omitting speed reuses the saved rate, or `1` for a new realm; an explicit
`LEEROY_SIM_SPEED` in the launcher's environment overrides that default. Pass
`--speed` for an unambiguous choice. Mode is also retained when omitted.
Changing speed on a running world is rejected. Preserve its database and
`simulation/clock.state` together, including when returning to `1`. The clock
preserves the game epoch across restarts; offline time advances at normal speed.

Use `--mode full` for the two headless characters and web viewer, `headless`
for those characters without the viewer, or `server` for a custom party without
the built-in characters or viewer. These modes do not open a native game window.
They start services, not an autonomous controller, and make no model calls.
Acceleration is subject to machine capacity and controller/model latency.
Use `1` with an unmodified 3.3.5a graphical game client.

From this checkout the shorter wrapper is equivalent:
`./local.ps1 start -Instance my-speed-run -Speed 2 -Mode full`.
See [local Windows operations](../LOCAL-WINDOWS.md) for setup and lifecycle
details, and [scenario operations](local-scenarios.md) for custom raids and
leveling parties. Start the realm at the chosen speed before attaching a
scenario; scenario clients inherit its clock.

## Keep worlds and controllers independent

Each named realm has its own databases, ports, process records, logs and clock
under `var/local/instances/<name>/`. Omitting `--instance` targets the original
`default` realm. Availability across chats does not transfer control of another
chat's realm, saved party or controller. Actor names can repeat; resolve actors
with their realm and endpoint. Stop only the world owned by the current task.

The launchers share installed assets and discover the newest staged native
server and Go tools. Existing processes keep their current executable until
their owner restarts them normally. Use the maintained shared launchers instead
of copying changes into another worktree or invoking a possibly old
`bin/azsdk.exe` directly. For custom SDK launches, select the instance with
`windows_lab.select_instance`, resolve tools with `windows_lab.runtime_binary`,
and pass `windows_lab.environment(speed)` to the child process. It supplies that
realm's database address and clock. Keep environment changes scoped to the child.

Lua `now()` returns game milliseconds; `wait()`, combat, movement, cooldowns,
auras and respawns use game time. `simulation_speed()` returns the multiplier.
External controllers should measure gameplay elapsed time from observed
`now()` and scale polling intervals that represent game time. RPC timeouts,
filesystem retries, process readiness and watchdogs need bounded real-time
deadlines. Starting a fast realm does not automatically adapt an external
controller. Recording envelope `t` remains real time; new records preserve the
event's original game timestamp in `game_t`. Viewer replay speed does not change
the live world.

## Verify changes

[The server guide](../server/README.md#simulation-speed) documents Docker,
standalone clients, clock persistence and native build details. Its live
verifier checks movement, casts, cooldowns, auras, waits, recordings and restart
behavior at `0.1`, `0.5`, `1`, `2`, `10`, then `1` again:

```powershell
python C:/Users/zwaug/Documents/Repos/worldofwarcraft/scripts/verify_simulation_speed.py --instance my-speed-test --report C:/Users/zwaug/Documents/Repos/worldofwarcraft/var/speed-tests/my-speed-test.json
```

Use a stopped, isolated test realm owned by this task. The verifier makes gameplay
changes, then saves and stops that realm on completion or failure. It refuses
the default realm and active realms. Prior results are under `var/speed-tests/`:
`verification.json` covers the speed matrix and `error-audit-3/report.json`
covers timer validation, session shutdown and retained event history across
speed changes. These record tested snapshots, not every later source edit.
Use the [shared workstream notes](workstreams.md) and
`scripts/verify_worktree.py --help` for current source verification and ownership.

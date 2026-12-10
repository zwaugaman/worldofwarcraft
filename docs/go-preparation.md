# Go preparation engine and trace replay

The Go engine in `internal/raidphase` runs the start, observe and cleanup
protocol behind a `Backend` interface. It does not choose realms, discover
listeners, start SDK processes or contain combat strategy. Python remains the
live coordinator and retains its process-identity, realm-routing and evidence
boundaries. Existing Lua preparation drivers and their ownership helper are
unchanged.

This is the first migration slice. Python now captures bounded control-protocol
traces in preparation cleanup receipts; the Go engine can replay those replies
before a live transport is migrated. There is no second controller attached to
an actor and no automatic backend switch.

## Engine contract

- `GameMS` and `TaskID` have distinct types. The earliest acknowledged native
  start sets the game-time budget; reply order cannot move it forward.
- A bounded worker pool is reused across the phase. Every callback drains before
  cleanup, and every worker joins before `Run` returns.
- Completed actors are skipped while others work, then freshly checked before
  phase completion. Ownership, task identity, driver errors, failed tasks,
  speed and each actor's monotonic game clock are validated.
- Every dispatched start belongs to cleanup, including one with a lost reply.
  Calls that fail are retained, rather than automatically resubmitted.
- Caller cancellation and the real-time watchdog use normal Go contexts and
  timers. Cleanup receives fresh bounded contexts with the caller's values,
  independently attempts every dispatched actor and preserves the original
  phase failure alongside cleanup failures.

Transport implementations must honor contexts, route immutable actor identities,
and verify process/listener ownership before sending requests. The engine's
owner-token checks do not replace those transport checks. Driver state is a
control-protocol projection; Python continues retaining complete live replies.

Tests use direct backends, Go `testing/synctest` and real SDK Lua engines stepped
explicitly with `CallTick`. The production `raid_prepare_control.lua` is tested
for completion, token retirement, a lost reply after actual evaluation, and
preservation of an existing foreign task. No realm or SDK daemon is required.

## Replay a preparation receipt

Builds discover `cmd/azphase` automatically. The command currently exposes only
read-only replay:

```powershell
./var/local/tools/go/bin/go.exe run ./cmd/azphase replay path/to/rest-cleanup.json
```

The receipt's `replay` field records selected start/sample/stop responses or
transport errors. It omits inventory, equipment and other strategy payloads.
Capture is bounded at 4,096 frames; overflow is counted explicitly and does not
change preparation behavior. Unsupported observations are marked unreplayable.

Replay compares phase outcome, per-operation RPC counts and per-actor response
order, and rejects unused or missing frames. The output retains the Go phase and
cleanup errors separately. A matching failed phase remains failed: exit zero
means the replay matches, not that preparation succeeded. Exit one means a
behavior mismatch; exit two means the input or command cannot be evaluated.

Historical receipts without a trace, truncated traces and unsupported values
remain unknown. Polling delays are omitted. A wall-watchdog failure requires its
wall timeline and is explicitly refused by this replay mode. Evidence-write and
dispatcher failures outside the engine can also produce mismatches; the tool
does not relabel the original result. It performs no native actions.

## Migration measurements

Eight shared profiles exercise both the production Python implementation and
the Go engine: 10/40 actors, immediate completion, lost start/stop replies,
changed ownership, completion regression and a game-time expiry. For the profile
with one actor requiring six observations, both implementations use 44 RPCs for
10 actors and 164 RPCs for 40 actors. This preserves the earlier polling savings;
it is not an additional network or native clear-speed improvement.

The Go validator also checks the sampled task ID, state owner and each actor's
clock individually. Replay can therefore identify observations that Python's
aggregate checks previously accepted. Resolve any such difference before live
backend adoption.

```powershell
./var/local/tools/go/bin/go.exe test ./internal/raidphase ./cmd/azphase -count=1
python -X utf8 -m unittest discover -s scripts -p 'test_raid_phase_trace.py'
```

The Windows source check includes the new package and command. A later Go
transport must preserve the existing process/realm checks and prove parity at
the SDK boundary. Native pacing and survival claims still require an owned run.

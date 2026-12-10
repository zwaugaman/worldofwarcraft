# Go preparation engine and trace replay

The Go engine in `internal/raidphase` runs the start, observe and cleanup
protocol behind a `Backend` interface. Its Lua backend and RPC client can run
the existing drivers on an explicitly verified endpoint. They do not choose
realms, discover listeners, start SDK processes or contain combat strategy.
Python remains the default live coordinator and retains its process-identity,
realm-routing and evidence boundaries. Existing Lua preparation drivers and
their ownership helper are unchanged.

Python captures bounded control-protocol traces in preparation cleanup receipts;
the Go engine can replay those replies before live routing is migrated. The Go
backend is a candidate for explicit integration, with no automatic backend
switch or second controller attached to an actor.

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
owner-token checks do not replace those transport checks. The engine validates
a control-protocol projection; `LuaBackend` also retains the complete original
sample in `Sample.Raw`, including inventory and other driver evidence. Replay
traces continue containing only their bounded projection.

Tests use direct backends, Go `testing/synctest` and real SDK Lua engines stepped
explicitly with `CallTick`. The production `raid_prepare_control.lua` is tested
for completion, token retirement, a lost reply after actual evaluation, and
preservation of an existing foreign task. No realm or SDK daemon is required.

## Lua backend and verified RPC

`NewLuaBackend` captures a helper source and an explicit map of actor names to
`LuaActor{Driver, Config}`. Configs are JSON objects, converted to Lua tables
without requiring a JSON library in the engine. String encoding preserves
UTF-8, control characters and quotes using Lua 5.1 decimal byte escapes. Unknown
actors, empty owners and invalid configs are refused before evaluation.

Pass an `Evaluate` function that preserves routing and verification, or use
`RPC.Evaluate` from `NewRPC(endpoint, verifyPinnedSDK, transport)`. The RPC
constructor requires a verifier and a numeric loopback HTTP `/rpc` URL with an
explicit port. The verifier must check the chosen realm's recorded process
identity and native TCP listener ownership within the supplied context. It runs
before a request and again before accepting a reply. Windows callers can use
`NewOwnedRPC(ctx, registry, service, endpoint, transport)` to install the package's
native verifier instead of supplying their own callback.

The default HTTP transport uses no proxy. Redirects and application retries are
disabled; a lost mutation reply remains a failure requiring token-owned cleanup.
Request and response bodies are bounded at 8 MiB, and each RPC has a 15-second
ceiling with any shorter caller deadline preserved. Replies must contain one
JSON-RPC 2.0 document with the matching string request ID and exactly one result
or error. Lua errors and asynchronous `script_errors` remain failures.

A successful start installs one actor-local helper cache, marked with its owner
and helper source hash. Samples send a short lookup and ownership/version check
instead of the whole helper. Missing or changed caches fail closed. Stop always
includes the complete helper, so cleanup can retire an owner even when start
never ran, its reply was lost or the cache disappeared. Failed foreign starts
do not overwrite another owner's cache; cleanup clears only its own cache after
an acknowledged stop. The underlying task claim remains authoritative.

Python's default `prepare_phase` now uses this same cache framing. A compact
fixture is captured from production Python requests, checked for drift by Python
tests and executed directly in the SDK Lua engine. Ten scenarios cover normal
sampling, lost starts, partial builders, cache/ownership failures, late starts
and protocol calls in both Python/Go directions with identical helper source.
This does not automatically migrate or share an actor between live controllers.
Python receipts retain full driver replies and per-operation UTF-8 request-code
byte counts. See [the Python measurements](raid-harness-reliability.md#cached-python-request-comparison)
for production-source request sizes and the isolated Lua evaluation benchmark.

Direct Lua-engine checks cover complete phases, partial builder failures,
missing/changed caches, lost replies, foreign owners and late queued starts.
RPC checks use small wire fixtures and the real in-process handler for dispatch
refusals; the local engine-backed-handler integration witness also covers
completion, lost replies and asynchronous task errors. These are SDK glue checks,
not native gameplay evidence. Default Python routing is unchanged, and no live
realm or another owner's controller is needed for these checks.

## Verify an explicit Windows SDK endpoint

```powershell
./var/local/tools/go/bin/go.exe run ./cmd/azphase verify C:/path/to/owned-realm/processes.json scenario-raid http://127.0.0.1:12345/rpc
```

`verify` reads the selected process record and Windows state without sending
RPCs, opening a connection or controlling any process. Success reports the exact
record and endpoint with `verified: true`; exit one reports a refusal, while exit
two reports invalid usage/output. It neither discovers an endpoint nor transfers
ownership of the actors or their controller. This is a current observation, not
a promise that a future request will reach the same process.

`NewEndpointVerifier` pins the registry path, service, endpoint and exact
`{pid, created, exe}` record. `NewOwnedRPC` repeats its check before every request
and before accepting the response. Registry reads bracket each native check;
changing other registry entries is allowed, while replacing the selected owner
requires constructing a new verifier. A lost owner is never silently adopted.

The native check holds a query/synchronize handle to the recorded process,
compares its executable and exact creation FILETIME, reads the matching IPv4 or
IPv6 listener table, and verifies that the process is still running. Matching
wildcard listeners are included; conflicting matching PIDs are refused rather
than resolved by table order. The implementation uses Windows
[GetProcessTimes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes)
and [GetExtendedTcpTable](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getextendedtcptable),
without a PowerShell/netstat child process.

Creation timestamps remain exact integers above float64 precision. UTF-8 and
BOM-marked UTF-8/UTF-16 registries are supported. Legacy `started`-only records
are refused; no approximate timestamp tolerance establishes a native owner.
Transient permission/sharing denials retry only the read within a two-second
verification budget or a shorter caller deadline. Missing records, malformed
JSON, changed identities and foreign listeners are explicit failures. Deadlines
are checked around synchronous file/Windows calls; they do not interrupt a
blocked operating-system call. Native verification is refused on other systems.

Tests verify only the test's own Windows process and temporary IPv4/IPv6
listeners. A small local HTTP fixture uses the real RPC handler to confirm that
owner changes and a closed listener prevent later requests. Byte fixtures cover
ambiguous/truncated native tables; virtual time covers retry deadlines. These
checks establish native OS ownership and SDK glue, not native WoW gameplay.

## Replay a preparation receipt

Builds discover `cmd/azphase` automatically. Replay is also read-only:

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

Real Lua engines also run the 10/40-actor completion fixtures through the new
backend, with one actor requiring six observations. The cache reduces Lua code
bytes submitted to the evaluator, compared with the prior uncached-helper
protocol using those same fixture drivers:

| Actors | RPCs | Uncached code bytes | Cached code bytes | Reduction |
| --- | --- | --- | --- | --- |
| 10 | 44 | 189,551 | 98,865 | 47.84% |
| 40 | 164 | 707,051 | 391,275 | 44.66% |

These count start, sample and stop scripts, rather than HTTP bytes or production
driver sizes. They establish smaller candidate payloads, not native clear speed,
fewer wipes or a measured runtime improvement. Reproduce with
`go test ./internal/raidphase -run '^TestLuaBackendSharedProfilePayload$' -v`.

```powershell
./var/local/tools/go/bin/go.exe test ./internal/raidphase ./cmd/azphase -count=1
python -X utf8 -m unittest discover -s scripts -p 'test_raid_phase_trace.py'
```

The Windows source check includes the package and command. The Go transport now
provides native endpoint verification; default Python routing remains in place.
Live Go adoption still requires an explicit owner-controlled handoff, preserving
the actor/controller checkpoint. Native pacing and survival claims require an
owned run.

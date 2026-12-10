# Shared workstream status

Read the coordinator's request board and each peer's recorded path claims with
one command, without opening every chat:

```powershell
python scripts/workstream_status.py
python scripts/workstream_status.py --json
```

The text report shows each request's implementation owner, recorded state,
next action and evidence count. It also shows the source and age of each claim,
possible overlapping paths, absent evidence records, and missing referenced
files. JSON retains the original claim and request records, including acceptance
criteria, separate verification owners and evidence details.

When implementation ownership is unassigned, the text report also shows an
explicit routing destination or proposed owner when recorded. Routing and a
proposal remain distinct from an acknowledged implementation assignment.

Recorded audit, verification, integration and runtime owners appear on separate
lines when present. An assigned auditor can therefore remain visible while the
implementation owner is unassigned. Historical or proposed audit roles are not
promoted to current assignments; the JSON records remain unchanged.

The tool reads `var/local/workstreams/claims/*.json`, thread-ID-named claim
files in `var/local/workstreams/coordination/`, and the coordinator's
`coordination/requests.json`. Other coordination artifacts are not claims.
The board supports a request list or an ID-keyed request object. These local
records are ignored by Git; a fresh checkout can have no board yet.

The [request coordinator](workstreams.md#request-routing) maintains assignments
and completion evidence. This utility makes no assignments and sends no
messages. It does not verify chat activity, game processes, test results,
recorded file hashes, candidate adoption or the contents of evidence files.
Missing evidence is a gap; a present file alone does not establish completion.
Records are read sequentially, so this is not an atomic snapshot of the team.

Claims older than 30 minutes are marked `STALE`. A record's `observed_at` or
`updated_at` supplies its age; otherwise the report explicitly uses file mtime.
Neither timestamp establishes that its chat or process is still running.

```powershell
python scripts/workstream_status.py --stale-minutes 15
python scripts/workstream_status.py --root C:/path/to/another/checkout --json
```

Path comparisons include literal directory prefixes and ignore Windows path
case and slash direction. A suffix such as `act.lua: portal recovery only`
still yields a possible file overlap; the scope descriptions must resolve it.
Wildcards are not expanded. Multiple records by one owner remain visible and
do not conflict with one another. Terminal states (`complete`, `completed`,
`done`, `closed`, `cancelled`, `canceled`, `released`) are excluded from overlap
checks. Stale claims remain visible because age alone does not release work.
Unrecorded ownership cannot be detected.

Exit status is 0 for a readable report and 2 for malformed or unreadable input
records or arguments. Output retains readable records alongside errors. An
absent board is labeled `Not recorded yet`; it does not prove an empty queue.
Overlaps, stale claims and missing evidence are observations, not process
failures, so they do not change the exit status.

To resolve an actor to its realm and endpoint after reading status, use the
separate [runtime inventory](../scripts/workstream_inventory.py):

```powershell
python scripts/workstream_inventory.py --actor Garwin --instance raid-b --json
```

The realm qualifier matters because both raid realms use the same character
names. Inventory observations do not transfer gameplay or cleanup ownership.
For source-fingerprinted shared regression checks, use the integration owner's
`python scripts/verify_worktree.py --help`.

Run authorized builds and checks directly. Memory reservations, host-pressure
admission checks and shared capacity slots are no longer required. An optional
[bounded command runner](host-admission.md) retains timeout, cancellation and
owned-process cleanup without memory checks or cross-chat serialization.

Focused verification:

```powershell
python -m unittest discover -s scripts -p test_workstream_status.py -v
```

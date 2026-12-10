# Observed survival history in raid reviews

`scripts/raid_review.py` now reports each actor's `survival_history`, alongside
the existing effect totals, rates and endpoint fields. Run the reviewer as
documented in [raid iterations](raid-iterations.md). It reads saved reports
only; it does not contact a game, reopen event archives or change its inputs.

`all_alive_at_observed_endpoint` retains its original meaning and compatibility.
A living endpoint can follow a death and battle resurrection. It does not mean
the actor stayed alive throughout the attempt.

For each actor the new history contains:

- `known_alive_observations` and `known_dead_observations`: counts of retained
  states, not counts of deaths. No usable history leaves these `null`.
- `sampled_death_transitions` and `sampled_recovery_transitions`: changes between
  known boolean alive states, with sample/batch indices, observed game times
  and any unknown observations between them. An actor already dead in the
  first known sample has a dead observation without an invented death edge.
  No history leaves transition arrays `null`, rather than claiming zero deaths.
- `unknown_alive_observations`: missing actors, invalid samples, missing or
  nonboolean alive fields, missing/changed GUIDs and unqualified concurrent
  realms. A gap between known states stays explicit. A missing timestamp is
  never replaced by a wall-clock time; the retained sample order is recorded.
- `latest_controller_recovery_count`: the latest valid explicit
  `probe.battle_resurrections` value in retained report order, with endpoint
  last. Missing values remain unknown. Its nested `controller_recovery_counter`
  records provenance, missing/invalid observations and decreases that may
  indicate controller state reset. This is a controller observation, not a
  verified count of native resurrection events or successful Rebirth casts.
- `alive_endpoint_after_dead_sample`: explicitly identifies a confirmed living
  endpoint after a retained dead state. Endpoint observations stay separate
  from the sample-transition arrays.

The actor and `survival_history_summary` expose two different results:

| Result | Meaning |
| --- | --- |
| `all_alive_in_sampled_history=true` | All usable retained samples are alive and none of those sample rows is unknown. |
| `all_alive_in_sampled_history=false` | At least one retained actor state is explicitly dead. |
| `all_alive_in_sampled_history=null` | No usable history, or unknown observations prevent an all-alive statement. |
| `continuous_survival_claim=false` | A dead sample, a positive controller recovery count, or a confirmed dead endpoint contradicts continuous survival. |
| `continuous_survival_claim=null` | Continuous survival remains unverified. Finite samples do not prove every intervening moment. |

In particular, `alive_at_end=true` with an earlier dead sample produces
`continuous_survival_claim=false`. Older reports without `samples` remain
reviewable and retain their effect/endpoint behavior; they acquire unknown
history rather than inferred zero deaths. History gaps have their own evidence
field and do not suppress otherwise valid DPS/HPS attribution.

Timestamped samples outside an actor's simulation-time metric bounds are
excluded and counted explicitly. Untimed samples retain their state and order
with a timing gap. Concurrent batches are selected by realm before GUID
identity is checked, because another realm can reuse both names and GUIDs.
When a selected realm lacks its own sample history, the review can use the
outer concurrency history; unlabelled outer snapshots remain unknown.

`native_events_checked=false`, `native_death_events=null` and
`native_resurrection_events=null` are deliberate. This reviewer does not reopen
the per-launch event archives, so sampled edges cannot become native event
counts. Explicit archive review is a separate evidence step. Retention limits,
unknown samples and gaps can hide additional deaths or recoveries.

V12 demonstrates the distinction: Garwin has sampled dead states, a sampled
recovery and a latest controller recovery count of one, even though an
intermediate living snapshot initially looked like continuous survival. A
separate synthetic case ending alive after recovery still fails a continuous
survival claim. Validation artifacts and original input hashes are retained
under `var/local/workstreams/raid-readiness/survival-history/`.

Focused verification:

```powershell
python -m unittest discover -s scripts -p 'test_raid_review*.py' -v
```

# Playing better from recorded runs

Use recorded play to choose the next tactical improvement. Preserve the native
result, character and target identities, game-time window and controller source
with each lesson. Repeated outcomes are useful evidence; a combined successful
attempt cannot identify which individual policy change caused its success.

## Make each role productive against a target it can reach

The retained probe histories in 24 Anub reports contain 400 `too_close` outcomes.
Even the successful 562.53-game-second clear retains 30 such hunter refusals.
The saved examples include Arcane Shot, Steady Shot and Aimed Shot submitted
with a client distance estimate of about 3.44 yards while `spells.check` still
reported usable. Those server refusals remain false.

Request histories are capped and can extend beyond the narrower combat metric
window. These are retained counts, not full-fight failure rates. The compact
native examples, original report hash and qualification are in
`scripts/testdata/native_hunter_deadzone.json`; the source is
`var/local/raid-attempts/20261206-205054/report.json`.

The opt-in raid controller divides the hunter's work, introduced in v24:

- For a close priority add, keep the pet on that original target.
- If that add is too close, choose another living, already-engaged add of the
  same priority whose current range, sight and spell checks permit ranged fire.
- Keep Guard priority separate from Scarab priority. This selection cannot
  divert the hunter to the boss or start an idle pack.
- Retain the chosen ranged peer while it passes current checks, so scan ordering
  does not repeatedly restart targeting and Auto Shot.
- Recheck clearance immediately before a named shot, including Kill Shot, and
  before submitting Auto Shot. A target closing during helper yields cancels
  the planned submission.
- When no ranged peer qualifies, keep the pet working and hold bow shots. Volley
  remains available against a known pack when the existing phase/channel checks
  allow it.
- A real `too_close` refusal stops the remaining arrow fallback chain for that
  tick. The existing refusal throttle retains that reason for its exact target;
  a fresh legal shot on another enemy remains available. Other refusal
  throttles keep their existing behavior.

This uses the controller's existing nine-yard positioning clearance. That is a
conservative positioning policy; the server still decides actual acceptance.
An advisory usable result cannot overrule a native refusal. The controller
retains failures that occur despite apparently adequate client range.

The current SDK Lua engine passes 26 tactical cases and replays all 30 saved
refusals without submitting the close-range shot. The captured earlier policy
fails all 30 replay assertions. Alternative targets and effects in the tactical
cases are synthetic. This establishes the decision change, not a native DPS
increase or a faster clear.

## Heal for the next dangerous interval

The retained V21 review describes the tank dying during stacked Locust damage
and melee while direct healing lagged. Later policies prioritize direct healing
during observed exposure and the immediate residual interval, then restore
ordinary mana recovery after the phase. V23 subsequently ended with all ten
alive. Several changes ran together, so that result does not isolate a healing
rule's contribution.

The reusable lesson is to account for incoming pressure and the next cast's
delay before maintenance buffs or mana utility. Preserve critical nearby
triage. Reobserve health and position after movement. A healer's throughput
alone does not establish good triage, and unavailable overheal data must stay
unknown. See [raid iteration evidence](raid-iterations.md).

## Reobserve patients after following the tank

The saved V16 collapse audit records a 16.399-game-second gap in external tank
healing before death while all three healers were alive with mana. It identified
an overly restrictive stationary casting gate, which later policies addressed.
That audit does not establish stale health as the cause of the historical gap.
The source and qualified native ledger remain in
`var/local/raid-iterations/a143456-audit/MT-collapse-supplement.json`.

Reviewing the remaining movement path exposed a separate deterministic problem:
ordinary healer follow could block for up to four game seconds, then choose a
spell using the patient, tank, health and mana from before the move. A patient
could recover or die, another raider could become critical, or the main tank
could die while those old observations remained in use.

The v25 controller reuses one patient-selection and burst-triage function before
and after an ordinary follow, then reads current mana before choosing a spell.
It selects a fresh living patient or skips healing when none remains. A refused
follow keeps its failed native result and still permits triage from the current
position. Existing class thresholds, range/LOS checks, stationary floor checks
and movement limits retain their roles; there is no second set of triage rules
or added settling delay. `healer.follow_reassessment` retains the new decision.

Sixteen cases execute the production selector and healer branch in the SDK Lua
engine with copied observations and synthetic changes during movement. The
captured v24 policy fails all fifteen changed-world cases and passes the
unchanged in-range control. V25 passes all sixteen. These reproduce the decision
bug; they do not prove a native healing, survival or clear-time improvement.

## Use native deaths to stop selecting corpses

The successful V23 clear retains 99 `bad_targets` refusals. For 90 of them,
the same actor had already received a native `kill` or `party_kill` event for
the exact target, between 2 and 6,520 game milliseconds before the request.
Those refusals overlap 36 distinct actor/event witnesses. They remain failed
requests. The compact selected events, requests and original source hashes are
in `azsdk/session/testdata/native_raid_dead_targets.json`.

The SDK event handler recorded those deaths without updating the object cache.
A creature could therefore remain eligible for cached target selection while
the stream already contained its death. The handler now sets that exact known
victim's cached health to zero before publishing the native event. Cached and
rich observations agree on death; later native health updates can immediately
restore a respawned or resurrected unit. Missing objects stay missing and
unknown maximum health and flags stay unknown.

This fixes a shared observation path without adding spell, class, encounter,
distance, retry-delay or permanent-blacklist rules. Kill credit keeps its
existing meaning. A `bad_targets` refusal alone never establishes death.
See [cached unit observations](unit-observation.md).

All 36 reconstructed native-event cases now pass; the previous packet handler
fails all 36. Together with malformed-packet, sparse-cache, exact-GUID and
fresh-life controls, 60 focused cases pass. The packet credit and earlier
positive cached health in these tests are synthetic; the native victim/event
identities and failed request fields are retained. This correlation and replay
establish the cache correction, not a diagnosis of every refusal or a measured
clear-speed improvement. An attack already in flight can still be refused.

## Match melee actions to an intentional position hold

The V23 clear retains 37 rogue `Sinister Strike` range refusals. Thirty-two have
an active Swarm in the preceding controller sample. Twenty-nine are bracketed
by samples from the same active cycle, with recorded spell-check distances
between 6.43 and 32.88 yards. Samples describe controller observations, not an
atomic native phase proof. Exact selected failures, bracket timestamps and the
original report hash are in `scripts/testdata/native_rogue_contact.json`.

The controller already prevents chasing during anchored Swarm, but previously
continued facing, auto-attacking and trying targeted melee abilities on a
distant add. V26 now uses its existing melee contact distance consistently:

- Refresh the exact living target's distance before facing, before starting
  auto-attack and before the targeted rogue rotation during that position hold.
- Defer targeted attacks and offensive cooldowns while contact is unavailable.
  Request an auto-attack stop once per held target and cycle; retain its raw
  request rather than treating it as confirmed success or replaying it.
- Keep the existing nearby `Fan of Knives` path available. An acknowledged area
  cast retains the previous follow-up cooldown path.
- Reopen the attack path when current contact qualifies, or when the phase hold
  ends. Native readiness and outcomes still decide whether an attack succeeds.

This adds no range threshold, chasing permission, retry delay or permanent
target exclusion. Ordinary movement, other classes and the separate boss-Swarm
suppression keep their existing policies. `rogue_contact_hold` records the
current client observation and stop request.

Twenty-five synthetic cases and all 29 saved-distance replays pass in the real
SDK Lua engine; the complete controller also compiles there. The captured V25
policy attempts the out-of-contact attack in every saved replay. The replay's
cached target pose, anchor configuration and lack of nearby area targets are
synthetic; the recorded native refusal remains false. These establish the
decision change, not a native DPS or clear-speed gain.

## Position for useful uptime

The same retained histories contain 822 `move_limit`, 583 `out_of_range` and
743 `bad_targets` outcomes. Those counts identify useful review areas; they do
not diagnose each cause. Range, facing, floor, stale target state and target
eligibility require their own evidence.

Prefer an already-engaged target or legal action available from the current
safe position before trying another long approach. Movement must retain native
route, floor and actual-arrival checks. A successful path query does not prove
that a patient stayed in range or that arrival was safe. A missed attack is
different from a refusal to submit an impossible action.

## Keep survival and completion distinct

A selected-target field can reflect a spell focus. Native melee on an exact
victim is stronger evidence when deciding whether a tank holds an add. The
existing boss-finish policy requires fresh native Guard contact on living tanks;
the hunter update preserves that policy.

The saved Obsidian Sanctum and Faerlina records show why a boss kill does not
end the need for defensive coverage. Keep guards, healing and loot handling
owned until the group reaches a verified safe checkpoint. Resurrected actors
need fresh health, mana, pet and buff checks before returning to their roles.
See [Naxxramas progression](naxxramas-progression.md) and
[harness reliability](raid-harness-reliability.md).

## Apply and measure the next improvement

The hunter and healer tactics are controller Lua. Use the existing `wow -f` evaluation path to
replace the task's owned controller at its verified quiet checkpoint,
preserving the saved lockout, roster and progress. Use supported updates as part
of the task. The world server can stay running. Busy or unrelated actors do not
become patch targets.

The native kill-cache correction is SDK Go. Build and replace only the task's
owned SDK client after preserving and verifying its controller checkpoint;
reconnecting loses client Lua state. An existing executable does not acquire
this change from a Lua reload. The world server can remain running.

Keep the source hash and compare the next native run's useful damage, survival,
failed requests, recovery time and preparation costs. Classify unknown data
explicitly. Change one tactical cause where practical; use replay tests to keep
known failures from returning, then measure native results. Faster clears and
shorter breaks are the practical goal, with surviving, correctly owned actors.

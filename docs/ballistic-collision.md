# Client ballistic collision

Self jumps, knockbacks and drops sweep the standing body against installed
static WMO/M2 collision geometry when the embedded navigator is attached. The
airborne body uses the existing walking capsule with its step allowance set to
zero. Walls remove velocity into the surface, leaving sideways movement and
gravity; ceilings stop ascent. Supporting contacts and the existing ground
height provider determine landing.

The trajectory is checked in at most 50 game millisecond pieces so a delayed
tick still checks the intervening apex. Each tick shares a cooperative 60 real
millisecond collision deadline, with bounded segment/contact counts. The
existing ground lookup runs at most once per tick, outside that sweep budget.
Incomplete geometry, cancellation and invalid contacts retain the last checked
pose and a falling state; later ticks can check the outstanding interval. They
do not authorize an unchecked segment or manufacture a landing at launch Z.

`navigation.BodySweeper` is optional; navigator implementations without that
capability, and embedded navigators opened without a collision backend, retain
ground-only behavior. Configured backends still report missing map coverage as
unknown. Once a flight uses collision,
removing its provider cannot silently downgrade that flight. `SetFallSweepFunc`
is a Go integration hook, not a Lua action. Debug logs report unresolved
collision reasons. No spell, aura, boss position or room boundary is special
cased. Dynamic obstacles and moving transports are outside this static sweep.

The original server knockback counter, acknowledgment and fall clock remain
intact. Collision-adjusted movement is sent through the existing movement
packet path; stale query results cannot overwrite a newer fall, map or pose.

The separately staged build and verification are recorded in
`var/local/compatibility/ballistic-collision/`. Its baseline is the raid owner's
login-ground SDK, SHA256 `73c4aad284213e3b0b182c72db6df50f9d64f02d926ed8fd5be83c8b7c5f9179`.
It does not implicitly include other staged runtime fixes. Synthetic tests
reproduce the old wall/ceiling defects. Seven installed-room geometry checks
are offline counterfactual flights, not replays of the unrecorded Web Wrap
packet. Live encounter acceptance remains a separate owner-controlled check.

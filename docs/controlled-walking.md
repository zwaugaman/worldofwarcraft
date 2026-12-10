# Walking a possessed creature

Possessed NPCs do not chase simply because `pet.attack` selected a target.
`PossessedAI::AttackStart` only starts attacking. Use explicit owned walking
when an encounter requires a granted creature to approach. This describes the
possessed NPC attack path. Ordinary pet casts have a different native recovery
path: a unit-target range/LoS refusal can start follow/chase and store a forced
cast, even in passive stance. See [the pet-cast contract](controlled-units.md).

`pet.position()` returns a `ControlledPosition`, separate from `me.position()`.
Its `source` is `cached_server_pose` until client movement has been sent, then
`client_movement_sent`. The cached pose can include interpolation of an observed
server spline. Fresh observed NPC position updates invalidate stale
route origins. This API never substitutes NPC coordinates for the player body.

Inside a running task, `pet.move_to(x,y,z)` returns a
`Request<ControlledMoveDone>`. It requires a current possession grant, matching
ability bar, observed living creature pose and native NPC run speed. Another
active walk is refused with `movement_busy`; calls outside a task are refused.
Task pause/stop/error/return and session close cancel that task's owned walk.
`pet.move_stop()` accepts cancellation only for its caller's walk. Await the
original movement result to observe its settlement. This cancels the SDK's
owned controlled walk; it does not cancel native PetAI recovery or a forced cast.

The controlled walker:

- Plans from the NPC pose and preserves checked route vertices.
- Requires complete NAV_GROUND-only geometry and static body clearance.
- Rejects swimming, jumps, vehicles, transports, off-mesh links, unknown modes
  and short stretches that ordinary navigation would trust despite collision.
- Limits the requested leg to120 yards, prepared length to256 yards and endpoint
  projection to0.5 yard. It checks the full route completion and final stop,
  with at most0.1 yard residual from the prepared endpoint.
- Bounds planning to5 real seconds and walking to60 game seconds.
- Sends ordinary movement packets with the granted NPC GUID and game-clock
  timestamps, using its observed run speed, separately from the body state.
- Checks the grant generation and task validity again at the serialized socket
  write. Cancellation never sends a stop to a replacement grant or other owner.

`ControlledMoveDone.position` is the final successfully transmitted pose;
`endpoint` retains the prepared endpoint and `distance` the remaining requested
3D gap. Movement has no dedicated server arrival acknowledgement. Verify native
reach or the intended effect independently, for example with the exact counted
native ability outcome and a peer's position observation. A request timeout
does not establish that a prior native action had no effect.

This adds explicit walking only. It does not acquire/release a creature, follow
a moving target, relocate actors, or add the separate liquid-routing/SDK017
candidate changes. NAV_GROUND is installed navmesh classification, not a fresh
live hazard or hostile-clearance guarantee.

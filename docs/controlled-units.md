# Possessed units through the pet API

The pet API can select an explicitly possessed creature, including a Razuvious
understudy, before an ordinary summoned pet. This selects the observed
`UNIT_FIELD_CHARM` relation. It requires a matching native
`SMSG_CLIENT_CONTROL_UPDATE` grant and a fresh `SMSG_PET_SPELLS` ability bar.
It does not acquire control, click a crystal, release a unit or move a character.

Inspect `pet.info()` before acting. Its additional fields are:

| Field | Meaning |
| --- | --- |
| `kind` | `pet` or `possessed` |
| `control_ready` | The relation has current authority; this alone does not prove ability readiness |
| `bar_ready` | A matching ability bar is observed for the selected control generation |
| `control_generation` | Changes with valid client-control messages; zero for an ordinary pet |

A stale charm can still appear in `pet.info()` with `control_ready=false`.
Actions refuse pending/revoked control rather than falling back to a different
summoned pet. Missing object/bar observations also refuse a possession action.
An AI-only charm without an explicit client-control grant remains unsupported.
Vehicle seats and player movement are outside this bridge.

For an already granted unit, ordinary Lua request handling applies:

```lua
local p = pet.info()
if p and p.kind == "possessed" and p.control_ready and p.bar_ready then
    -- Use an ability actually listed in p.spells and an explicit native target.
    local r = await(pet.cast(29061, p.guid), 5)
    -- Retain r.ok/error and verify the effect needed by the encounter.
end
```

`pet.cast` and `pet.cast_at` use `CMSG_PET_CAST_SPELL` with a leased nonzero
cast count for both ordinary pets and possessed units. A completion must match
the native caster, spell and count while the same control generation/bar remains
current. `pet_cast_done.caster_guid` preserves the authoritative caster as an
exact GUID string, along with hit/miss targets. Native pet failures have no
caster field: their spell/count is bound to the request's leased identity.
The existing shared count allocator keeps a request timeout plus 30 game seconds
of quarantine; this is a bounded late-packet defence, not an unlimited guarantee.

Native refusals, all-target misses and loss of known control fail the request.
The SDK registers before submission and sends at most one cast request. It does
not issue a separate movement command or client retry. This is not a stationary
cast guarantee: in the reviewed AzerothCore source, an ordinary pet with a unit
target can follow/chase after an out_of_range or line_of_sight refusal, even in
REACT_PASSIVE. The server can retain the forced spell/target for PetAI to retry.
A failed SDK request therefore does not establish native idleness or cancel that
stored action. Passive stance alone does not prevent this recovery movement.

The counted handler calls PetSpellFail only when caster->IsPet(). Inside it,
movement requires a target, an owner and the appropriate friendly/hostile target
relation; the LoS branch also requires native pathfinding to be enabled. This
path is not established for a non-pet possessed creature or a destination-only
pet.cast_at packet with no unit target. These are source-backed conditions, not
a native chase reproduction or proof of general stationary behavior.

An omitted target follows native implicit/default targeting and can be invalid
for a hostile ability; supply its actual target when required. When positioning
matters, retain native outcome/effect evidence and reobserve movement, target and
casting state after a refusal rather than treating failure as cancellation.

`pet.follow`, `pet.stay`, `pet.react` and autocast still report submission/last
sent state because the protocol supplies no dedicated command acknowledgement.
`pet.attack`/`combat.pet_attack` require the same unit to target the requested
unit, and fail if known control is lost. A native grant is never a promise that
a later action will remain legal; the server remains authoritative.

The implementation is source-backed by `Player::PossessSpellInitialize`,
`Unit::SetCharmedBy` and `WorldSession::HandlePetCastSpellOpcode`. Pet-cast recovery
is described by `Unit::PetSpellFail` and `PetAI::UpdateAI`. Offline packet,
real-Lua API, refusal and correlation regressions qualify the staged candidate.
Native crystal/control/cast/release acceptance belongs to the encounter owner.

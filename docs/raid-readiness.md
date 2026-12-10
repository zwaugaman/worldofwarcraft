# Read-only raid preparation checks

The raid readiness checker compares native character observations with the
saved Anub'Rekhan roster, equipment plan and role builds. Run it when that
realm's preparation has finished and its controllers are idle:

```powershell
python scripts/raid_readiness.py --instance raid-b --output var/local/workstreams/raid-readiness/raid-b.json
```

The command never launches clients, changes equipment, spends talents, casts,
moves characters, stops tasks or cleans up a realm. Coordinate observations with
the realm's existing owner. Realm names matter: both raids reuse character names
and may even have matching numeric character GUIDs in separate databases.

An existing runner can call the same check without transferring its ownership:

```python
from raid_readiness import check_raid

checks, snapshot = check_raid(raid)
# Save both before deciding whether to pull. The runner owns any next action.
```

`check_raid` returns the structured result and the raw snapshot. `capture_raid`
returns only the snapshot. Both use the existing `Raid` object's immutable
realm routing, preserve its prior I/O deadline, and apply a 45-second wall
observation budget. Partial actor/query failures remain explicit errors.
Boss identity comes from a validated realm-local cache or one leader discovery
on map 533, then direct GUID reads from each actor. The checker never searches
Stormwind's nearby creatures for a boss in Naxxramas. A cold boss observation
gets at most one recorded retry; repeated timeouts and other errors remain
failures. The checker does not update the shared scenario cache.

The checks cover:

- Ten observed level-80 actors matching the planned classes and two tank,
  three healer, five DPS roles, alive, out of combat, with full health,
  at least 98% mana where applicable, and no active or unknown Lua tasks.
- Equipment at actual native positions, matching every planned entry, usable,
  within the uncommon/rare and item-level-200 ceiling, and meeting the selected
  durability threshold (fully repaired by default).
  The warrior/paladin tanks require plate and shields, the Combat rogue two
  one-handed weapons, and the hunter a bow, gun or crossbow plus compatible
  usable ammunition in its bags.
- All 71 allocated points, zero unspent points, expected per-tree totals, and
  `rank_source=server_talent_info`. Spellbook inference is insufficient: upgrading
  Devastate previously made its allocated talent rank disappear from that view.
- Exact required native spell IDs for the level-80 role policy, including
  Holy Light 48782 and Healing Touch 48378. A lower known rank does not satisfy
  this check. The current policy is in `REQUIRED_SPELLS`; it covers core role
  capabilities rather than claiming a complete spellbook audit.
- Presence and remaining counts of planned consumables/reagents/ammunition,
  and observed healthy level-80 permanent hunter/warlock pets with ability bars.
- Realm-qualified character GUIDs, the exact nine other raid-member GUIDs,
  mutual visibility and the same living, idle boss GUID from every client.
  A read-only query to that realm's verified database endpoint confirms all
  ten GUIDs online in one group at 10-player normal difficulty.

The result contains separate `equipment_passed`, `preparation_passed`,
`role_stats_passed`, `capabilities_passed`, `supplies_passed`, `pets_passed` and
`group_passed` flags. `passed` requires all of them and no observation errors.
Battle resurrection is reported separately and is optional by default. A
controller that depends on it can require at least one observed Rebirth 48477
and Flintweed Seed 44614 with `--require-battle-resurrection`, or
`check_raid(raid, require_battle_resurrection=True)`. This adds the
`battle_resurrection_passed` gate. It checks training and reagent inventory;
cooldown and target eligibility still need their own observations. A kit's
optional seed stock does not silently enable this policy.

The optional `min_tank_defense_rating` keyword adds a separate raw-rating gate
for this fixture's protection warrior and protection paladin. For the reviewed
689 planning floor:

```python
checks, snapshot = check_raid(raid, min_tank_defense_rating=689)
```

```powershell
python scripts/raid_readiness.py --instance raid-b --min-tank-defense-rating 689 --output path/to/audit.json
```

The default is `None` (disabled), preserving the existing compatibility policy.
An enabled floor must be an integer from 1 through 4,294,967,295, matching the
native unsigned rating range; invalid arguments fail before observation. Both
fixture tank specs must have matching declared roles and planned/observed
classes. Only the tanks are subject to this additional gate. An absent, invalid
or explicitly uncertain native `defense_rating` fails as `unknown`, never as
an invented zero. An observed zero is below any allowed floor.

The report records `tank_defense_rating_passed` and a
`tank_defense_rating_policy` object containing the selected minimum, role
errors, and each tank's raw value, status and reason. Its label is **raw rating
planning floor, conditional model; crit protection unverified**. The 689 value
comes from a conditional planning model documented in the survivability audit,
`var/local/workstreams/raid-readiness/survivability-20261206-0407/report.md`,
not a universal defense cap. Passing this gate leaves the effective-defense
unknowns and `combat_suitability_verified=false` intact. Neither a passing raw
rating nor a later sample with zero boss crits proves critical-hit immunity.

Durability defaults to `min_item_durability_fraction=1.0`, requiring full
repair. A runner continuing after ordinary entrance combat can explicitly
select a lower planning threshold:

```python
checks, snapshot = check_raid(raid, min_tank_defense_rating=689, min_item_durability_fraction=0.9)
```

```powershell
python scripts/raid_readiness.py --instance raid-b --min-item-durability-fraction 0.9 --output path/to/audit.json
```

The fraction must be finite, greater than zero and at most one; booleans,
NaN and invalid values are rejected before observation. With 0.9 selected,
79/80 and 72/80 pass, while 71/80 fails. Broken items and unknown durability
fail at every threshold. Omitted current durability with a positive maximum
is zero under the SDK's `omitempty` contract, so it fails as broken. Missing
maximum durability on a slot requiring it stays unknown. Items without
durability, such as rings, have status `not_applicable` and no invented fraction.

The report records `min_item_durability_fraction`. Every observed combat
equipment row includes `durability_check` with `minimum_fraction`, `current`,
`maximum`, `fraction`, `status` and `passed`; failure issues include the same
details. This is a per-item threshold, not an average across the party.

Native source distinguishes wear from breakage:
[`Item::IsBroken`](../server/azerothcore/src/server/game/Entities/Item/Item.h#L257)
requires positive maximum durability and zero current durability.
[`Player::DurabilityPointsLoss`](../server/azerothcore/src/server/game/Entities/Player/Player.cpp#L4798)
removes equipped item modifiers on the transition to zero and restores them
on the transition back above zero. Positive wear does not trigger this
removal. [`_ApplyItemMods`](../server/azerothcore/src/server/game/Entities/Player/Player.cpp#L6669)
skips already broken items and otherwise applies item bonuses, equip spells,
dependent auras and enchantments. This supports allowing small wear under an
explicit continuation policy; it does not predict remaining encounter wear.
Exact installed-source excerpts and hashes are retained in
`var/local/workstreams/raid-readiness/durability-floor/native-source.json`.

Exit status is 0 for passed observations, 1 for failed/incomplete observations,
and 2 for invalid input or an observation/tool failure preventing a report.

The samples are sequential observations, not an atomic pull gate. Check again
after any actor, group, equipment or controller change. A present supply is not
a guarantee of enough supplies for every possible encounter duration; equipped
ammunition selection is not independently observed. This checker does not verify
all active buffs, item-source provenance, tank critical-hit protection, or boss
damage/healing requirements. `combat_suitability_verified` remains false. Those
properties require additional source data or native combat evidence.

In particular, raw defense rating is not effective defense skill. Missing native
skill-bonus words remain unknown; they are never silently treated as zero or
added directly to a rating. Positive role stats and a matching equipment plan
do not establish that the plan is strong enough to win.

## Replay saved evidence

```powershell
python scripts/raid_readiness.py --prepared path/to/prepared.json --plan path/to/plan.json --output path/to/audit.json
```

The pure callable is `audit(plan, snapshot, build_policies)`. It accepts the
same optional `min_tank_defense_rating=689` and
`require_battle_resurrection=True` keywords, plus
`min_item_durability_fraction=0.9` when explicitly selected. It also accepts
an older bare character dictionary such as `prepared.json`; absent identity,
group, spell or pet evidence correctly stays incomplete. Offline results always
say `source.kind=saved_snapshot`, including when replaying a native recording.
They do not establish current readiness.

`--output` saves the audit and adjacent `.snapshot.json`, `.plan.json` and
`.builds.json` inputs, with input hashes in the report. It refuses to overwrite
an input file. Without `--output`, the CLI prints JSON and writes no artifacts.
Repeat the selected optional policy flags when replaying these inputs; the
report records their values but the saved snapshot does not enable them.

## Lessons from the December 5 attempt

The recorded `20261205-214142` attempt had ten level-80 characters with every
planned item in its expected equipment position and fully repaired durable
gear. All ten kits contained green pieces despite the scenario's short blue-gear
description. Both tanks carried the level-105 Mercurial Stone. The audit reports
green items explicitly without changing the fixture's existing quality ceiling.

Native source investigation found an eligibility omission: heroic Hadronox
entry 31611 drops Essence of Gossamer 37220 (rare, item level 200, 111 stamina),
but the source lookup considered only directly spawned creature templates.
Spawned normal Hadronox 28921 on non-raid map 601 references that heroic entry.
The source resolver now follows difficulty variants only from map-eligible
spawned templates, deduplicating aliases and stopping cycles. It retains the
existing map exclusions and bounded shared-loot reference traversal; class,
race, level, rarity, profession and reputation restrictions are unchanged.
Focused regressions cover the real Hadronox relationship, all three variant
fields, shared aliases, missing templates, cycles, excluded roots and the
separate loot-reference depth limit.

Private preview kits under `var/local/workstreams/raid-readiness/kit-preview-after/`
exercise all ten role specifications. The tank previews gain 215 stamina and
1,780 armor in their item-template totals, while losing one raw defense rating.
These are gear-template comparisons, not observed character-health gains or
proof of tank critical-hit protection. Some caster previews trade spell power
for other weighted stats. The source fix expands valid choices; choosing a kit
still requires judging the complete role requirements. No live actor, plan or
shared executable is replaced by generating these previews.

Raw queries, the exact spell-policy DBC validation and source/test receipts are
under `var/local/workstreams/raid-readiness/`. The source change is separate
from adopting a replacement kit on a live party.

Equipment coordinates also matter: `Item.slot` is an inventory type such as
`finger`, `trinket` or `one_hand`. It cannot distinguish two rings or tell which
hand holds a weapon. Use `bag=255` plus `bag_slot` 0 through 18. The SDK's
`equipped=true` also includes bags at slots 19 through 22; common shirts and bags
must not be mistaken for combat gear violating a rare-quality policy.

A later native raid-b preparation demonstrated why the final check belongs
after buffs and healing. Its hunter pet was alive at 15,535/15,720 health after
a stamina buff increased maximum health; an earlier full-health check no
longer described the current state. The readiness gate rejected the pull.
The owning runner added post-buff pet healing followed by final player rest,
then a fresh audit observed 15,720/15,720 and passed. The earlier rejection and
later success are retained separately in
`var/local/workstreams/raid-readiness/post-buff-pet-evidence.json`. This ordering
also applies to other party preparation barriers: finish stat-changing buffs,
settle all affected health/power pools, then observe readiness again.

The raid-b owner later adopted both reviewed tank kits while all ten actors
were offline. Raw before/after records confirm unchanged character progression,
talents, pets and non-gear inventory; only a required axe proficiency/skill was
added. The actual equipped items matched the reviewed plan. With matching aura
spell/stack sets, the prepared warrior gained 2,570 maximum health and 1,709
armor, and the paladin gained 2,600 maximum health and 1,707 armor. Each lost one
raw defense rating. See `adoption-verification.json` and
`upgraded-attempt-comparison.json` in the readiness evidence directory.

The upgraded 90-game-second trial ended with ten living raiders and verified
restoration, with no boss kill. Its controller source also changed: the new
opener established tank threat, gated DPS, filtered engaged guards and regrouped
ranged attackers. The combat improvement therefore belongs to a combined
tactics/gear trial. It does not isolate gear's effect on survival or damage.

Another observed failure involved Rebirth's reagent. Installed `Spell.dbc`
confirms Rebirth 48477 consumes one Flintweed Seed 44614; Gift of the Wild uses
Wild Spineleaf 44605 instead. Future generated druid raid kits and the existing
restoration-druid template now stock ten seeds, alongside the buff reagent.
This does not apply supplies to existing actors. Controllers that depend on
battle resurrection should enable the explicit readiness policy described above.

Focused verification:

```powershell
python -m unittest discover -s scripts -p test_raid_readiness.py -v
go test ./internal/bench/loadout ./cmd/azscenario
```

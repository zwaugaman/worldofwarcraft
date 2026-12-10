# Static liquid checks in supported routes

`world.path(x, y, z)` and `move.to(x, y, z)` use prepared navmesh routes. There
is no dry-route option on these calls. Ordinary water remains eligible; the
navmesh filter excludes magma and slime flags. A water-tagged polygon can also
cover a dry platform and a shallow slime pool, so that filter alone cannot
establish safe contact with its surface.

Preparation now reads the installed WMO `LIQU` grids and classifies actual foot
contact using `LiquidType.dbc`. It checks the final walking/jumping points and
the connections between them, sampled at most 0.25 yards apart. Liquid below
the selected solid floor does not block the upper platform. Magma, slime and
raw spell-bearing liquid are conservatively refused. Harmless water remains
eligible. Missing collision, liquid support or liquid-type metadata remains an
unknown check and cannot authorize movement.

The existing bounded corridor, local-waypoint and jump alternatives also receive
these checks. An unsuccessful search retains its failure; a partial prefix does
not certify a dry detour. This correction does not change the shared mesh flags.

## Reported Naxxramas crossing

The saved route runs from `(3040, -3250, 293.9)` toward
`(3103.86, -3199.29, 294.063)` on map 533. The native report records Slime aura
28801 while crossing `(3050.3475, -3244.4171, 293.3652)`.

The installed crossing polygon has area and flags `8` (`NAV_WATER`). Its WMO
liquid is raw entry 20, DBC kind 3 (slime), level approximately 293.685 above
floor 293.345. The supplied start and destination heights have no WMO contact.
Installed area 3456 overrides slime to entry 21, whose DBC spell is 28801.
The SDK's previous WMO reader discarded liquid records and certified this route.

The corrected check refuses the route. The bounded alternatives tried in this
audit did not establish a dry detour. Ground-only polygon filtering also loses
the start, which shares a coarse polygon with an unsafe section. These results
do not prove that every possible physical route is blocked.

## Failure evidence and scope

`PathCheck.collision.liquid` reports raw entry, DBC kind, raw spell, liquid level,
floor level and `installed_wmo_and_liquid_dbc` provenance. These are static data;
they are not live aura observations or server area-override results. A blocked
route reports `hazardous_liquid` through the existing collision failure path.
Unknown metadata produces `collision_unavailable`.

These checks cover installed static WMO liquids and the existing navmesh hazard
flags. Dynamic objects, environmental spell areas and server phase/area overrides
require separate observations. A verified route does not establish freedom from
every encounter hazard.

Source hashes, the original-code failure control, corrected regressions and the
separately staged Windows candidate are recorded under
`var/local/compatibility/liquid-routing/`. Native adoption remains with the
existing realm/controller owner. The active c675 image, actors, core and assets
were preserved by this workstream.

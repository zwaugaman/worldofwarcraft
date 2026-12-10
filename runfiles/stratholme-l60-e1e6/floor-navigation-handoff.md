# Private Stratholme floor correction

The run owns a private SDK delta, not a caller-only workaround or shared-source change. The overlay maps `azsdk/session/bot.go` to `runfiles/stratholme-l60-e1e6/bot_floor_override.go`; symbol `movementGroundHeightWithSource`. The bounded current-floor preference applies only to map 329 and the outside stone approach (map 0, x3350..3400, y-3420..-3340). A known FloorHeight within -8/+1 yards of the hint precedes the existing GetHeight/terrain fallback. It cannot raise an actor from a lower storey.

Focused check: `var/local/tools/go/bin/go.exe test -overlay runfiles/stratholme-l60-e1e6/floor-overlay.json ./azsdk/session -run ^TestOwnedStrath -count=1` passed five cases. Test source is `runfiles/stratholme-l60-e1e6/floor_owned_test.go`.

Native receipt: `var/local/instances/stratholme-l60-e1e6/scenarios/stratholme/floor-navigation-receipt.json`. The two new noncombat helpers retained z145.1 at the stone, native summons reunited all five originals there, and native area trigger2216 reentered map329. The party has traversed the Bastion doors and stairs onto the z125 cannon gallery without another fall as of this receipt. Full dungeon remains in progress.

The executable and SHA256 are in `runfiles/stratholme-l60-e1e6/private-client.json`; binary is under this owned realm's `private-tools`. Existing shared builds and other realms are untouched. This file provides source/ownership evidence for review; it does not authorize replacing any runtime or promoting the change.

Full-run verification: both Stratholme wings and all ten planned bosses completed. Achievement646 was saved for all five original actors; all five logged out alive at full health. The realm and every owned client/helper/viewer process are stopped. Final report: `var/local/instances/stratholme-l60-e1e6/scenarios/stratholme/completion-summary.json`.

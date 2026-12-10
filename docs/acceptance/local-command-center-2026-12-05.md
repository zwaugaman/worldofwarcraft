# Local command center verification — December 5, 2026

The command center is available at <http://127.0.0.1:8801/command>. It uses the real local SDK at
`http://127.0.0.1:8780/rpc` and the two-character lab's recordings in `var/local/events/`. The separate viewer
process can be restarted with `./command-center.ps1 -Stop` and `./command-center.ps1` without stopping the game.

## Real game verification

| Boundary | Result | Evidence |
|---|---|---|
| Browser → command center | Passed | Both characters displayed separately, with live health, power, party and map positions |
| Browser → SDK commands | Passed | A browser Lua batch returned the names, levels and current health of Leeroymage and Leeroywar |
| SDK → game | Passed | Both sessions reported `in_world`; the real AzerothCore combat packets recorded damage to the same creature |
| Game recordings → viewer | Passed | The combat filter showed Fireball, melee, incoming damage and the kill; roster totals matched the packet evidence |
| Replay → browser | Passed | Seeking and 0.5x playback changed the displayed playhead; Live returned to the latest data |
| Map → PNG download | Passed | Capture map produced a PNG of the live game-state map, downloaded through the browser |
| Local screenshot feed | Passed | The saved real map capture was indexed and displayed at its native 1428 × 1522 size; an isolated image fixture was also checked |
| View link | Passed | Copy view link reported success with the playhead, camera and selection in the URL |

The shared real combat test, recorded at about **11:05 AM Pacific**, killed **Diseased Young Wolf**, entry 299,
GUID `17379390967039132044`, which started with 42 health:

| Character | Observed damage | Breakdown |
|---|---:|---|
| Leeroymage | 23 | Fireball hit 22, periodic Fireball damage 1 |
| Leeroywar | 19 | Melee hits 9 and 10; kill recorded |

Both characters remained alive. This is real server evidence, distinct from the fixture tests below. The source
is `var/local/combat-result.json`, produced by the two-character setup work, and the corresponding game JSONL
files. The command center's `GET /api/command/state` returned the same totals. One measured state response took
189 ms; this is an observation, not a performance guarantee.

Saved local evidence:

- `var/local/command-center-acceptance/live-state.json`: live SDK state, recording totals and the browser command history.
- `var/local/command-center-acceptance/live-combat-events.json`: the viewer API's real combat/cast/kill events.
- `var/local/command-center-acceptance/live-game-map.png`: downloaded live map capture.
- `var/local/screenshots/leeroy-map-2026-12-05T19-07-15-575Z.png`: the same map image, indexed by the screenshot feed.
- `var/local/command-history.jsonl`: command intents and replies, including the real two-character browser query.

## Isolated controls and failure checks

`go test ./cmd/azview` and `go vet ./cmd/azview` pass. Both viewer JavaScript files pass `node --check`.
Tests cover separate standalone character filenames, command batch validation before any delivery, partial SDK
failure, command history persistence, local origin/host/caller boundaries, safe Lua text quoting, screenshot
content/path restrictions, offline recordings and category filtering.

Task pause, resume and stop run against Leeroy's real Lua scheduler in tests. The opt-in browser acceptance
fixture also exercised batch pause/resume, two-character Lua results, inspection, command history, screenshot
display, map rendering and PNG download. Fixture characters are explicitly named **Fixturewar/Fixturemage** and
the page is labeled **BROWSER TEST FIXTURE**. That temporary server was stopped after verification. It did not
control or modify the real lab characters.

Browser verification found and fixed a cold-start loading issue: the initial samples promise was not returned,
so fitting happened before samples arrived, and off-map tile requests could saturate the browser's shared
HTTP connections. Startup now waits for samples before drawing; compact mode limits image concurrency to leave
connections for commands and state. It also omits hidden full-viewer panel requests. Final browser checks
showed no console warnings/errors and no horizontal page overflow at the available desktop viewport.

## Scope and remaining dependencies

The visual feed is the existing game-state map with optional extracted terrain/model assets. Leeroy's headless
SDK does not supply a 3D client camera. The screenshot folder displays PNG/JPEG/WebP images from an external
capture producer or graphical client; the provided saved image is explicitly a **map capture**.

The command center exposes task controls, Lua, party operations, chat and the SDK's ask/answer bridge. It does
not provision a Jev controller, pause model agents, or replace the benchmark supervisor's lifecycle controls.
Simulation speed remains a separate native-lab startup setting; replay speed only changes viewing. Native
game services, data, agents, transcripts and scores must exist for their corresponding views to have content.

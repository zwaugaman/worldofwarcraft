# Local command center

Open <http://127.0.0.1:8801/command> after running `./command-center.ps1`. The command center stays local to this
machine and uses the existing Leeroy viewer, SDK and game recordings.

```powershell
./local.ps1 start             # native game services and the two characters
./command-center.ps1         # independent viewer; reconnects as sessions become ready
./command-center.ps1 -Stop   # closes only this viewer
```

You can start the command center before the game clients are ready, provided the local MySQL/world-data setup
is available. Offline state is explicit; game commands remain disabled. The native lab's original viewer also
has `/command` on port 8800 when built with these changes. `./local.ps1 build` rebuilds that binary.

Select a character, or **Select all**, then use **Commands** for Lua, chat and party actions. **Inspect** shows
quests, gear, party, movement, targets and tasks. **Feed** filters recorded combat, chat, agent transcripts and
API calls. **Full viewer** opens all existing statistics, scores, map layers, routes and replay tools.

**Capture map** now renders and saves a detailed PNG of the current view/playhead on the viewer server, then
opens its preview. It waits for the required map assets rather than copying partially loaded browser tiles.
The saved image also appears in **Screenshots**, which watches `var/local/screenshots/` by default.
To see additional images from a graphical WoW client, point it at that client's screenshot folder:

```powershell
./command-center.ps1 -Screenshots 'D:/Games/WoW/Screenshots'
```

The SDK stays headless. **Screenshots → Capture now** creates an offscreen map snapshot centred on the selected
characters, or on the current map view. Resolution presets run from 1280 × 720 through 2560 × 1440; current-view
captures fit the chosen size while keeping the map framing. Clear/light/full foliage settings help reveal
ground and units. The images use actual extracted terrain/model assets and recorded positions, with readable
names, health bars, nearby units, target lines, a yard scale and recording time. They are labelled **headless
map snapshots**, distinct from native 3D game-camera frames supplied by the optional graphical observer.

**Auto** checks the newest recording every 15–120 seconds, following the selected characters even with the
browser closed. It saves a frame only when the visible scene changes. Repeated timestamps, array arrival order,
and position jitter smaller than a quarter yard do not create duplicate images. Health, targets, deaths, paths,
and stale-position transitions do trigger updates. Automatic capture starts off and remains off after a restart.
Capture runs inside the viewer process and stops when disabled or the viewer is restarted. It never starts a
graphical client or changes the simulation. The latest 24 automatic frames are
retained; manual captures and external images are preserved. Snapshot rendering admits one job at a time,
checks cancellation between tiles, and leaves character commands independent.

**Stop captures** cancels the current manual or automatic capture and turns Auto off. It does not control
characters. Progress reports preparation, rendering, PNG encoding and saving; a cancelled job cannot publish
an image after Stop replies. Older settings responses cannot restart capture or overwrite the stopped state.
Changing selected characters also updates an enabled character-following capture. Errors remain visible until
a new capture action clears them. Saved-image mode identifies the saved recording time and source viewer
instead of displaying the live map clock.

The screenshot pane now includes thumbnails, older/newer navigation, original-image downloads, dimensions and
source labels. Map snapshots also offer JSON metadata: recording time, creation time, positions, source sample
times, view bounds, resolution and detail/fallback counts. Partially written images are omitted until complete.

The same renderer works without opening any browser:

```powershell
./capture-map.ps1 capture -Characters Leeroywar,Leeroymage -Width 1920 -Height 1080
./capture-map.ps1 auto -Every 30
./capture-map.ps1 status
./capture-map.ps1 stop
```

Use `-Port` for another command-center instance. The viewer must already be running with a screenshot folder.
The local API exposes `POST /api/captures`, `GET /api/captures`, `POST /api/captures/auto` and
`GET /api/captures/latest.png`. `POST /api/captures/stop` with `{}` cancels capture work and disables Auto.
Status includes the active stage/progress, change-detection waits, and session/configuration revisions.
Settings clients can send the returned `session` and `revision` with an Auto update to reject stale writes.
POSTs require JSON, `X-Leeroy-Command: 1`, and the same local origin as the existing
command API. Capture uses recordings, so it also works when SDK controls are read-only or disconnected.

Pause/resume controls operate on Lua tasks. Stop cancels selected characters' current Lua work, movement,
attacks and casts. Neither pauses the server or stops an external model from submitting new actions. Replay
speed (0.25x through 300x) affects watching recordings. Simulation speed is configured separately when starting
the native lab; use the simulation-speed documentation maintained by that work.

Leeroy already supplied most observation features: live/replay map, routes, combat, chat, transcripts and scores.
This work adds the local control bridge, simplified dock, live inspection, command history, map captures,
screenshot-directory feed, fractional replay speeds, and recognition of standalone `<character>.events.jsonl`
files so the local warrior and mage appear separately. See [the viewer README](../cmd/azview/README.md) for flags,
API requests and command semantics. The upstream [overview](https://leeroy.dev/docs/) and
[running guide](https://leeroy.dev/docs/running/) describe the components and existing recording workflow.

The Jev party controller is separate work. This command center exposes the SDK's existing `ask`/`answer`
mechanism and party controls; it does not configure your Jev account or claim to implement an autonomous raid
planner. The existing benchmark viewer can display agent transcripts and scores whenever those sources exist.

The [local verification record](acceptance/local-command-center-2026-12-05.md) includes the real warrior/mage
combat evidence, browser checks, isolated control tests and saved capture paths.

## Textured map assets

The full local 3.3.5a texture library is installed: **106,831 nonempty textures**, with their model/terrain
dependencies and 6,307 decoded interface icons. This includes terrain, buildings, trees, dungeon art, characters,
creatures, items, spell effects and interface textures. It uses the client archives already present at
`var/local/wow-client/`; no additional client download or graphical game launch is needed.

All four continents now have their minimaps, detailed terrain, building/tree models and road rasters:

| Map | Continent | Terrain and correctly positioned minimap tiles |
|---|---|---:|
| 0 | Eastern Kingdoms | 687 |
| 1 | Kalimdor | 1,018 |
| 530 | Outland | 800 |
| 571 | Northrend | 1,131 |

Every installed texture was decoded successfully. All four continents passed dependency checks for terrain,
models, model groups and textures. The archive index also lists 4,241 zero-byte placeholder textures; these
contain no image and are recorded as excluded in `data/client-asset-manifest.json`. All 106,831 actual textures
are installed. Original dungeon and character textures are available locally; the viewer continues to display
dungeons as floor plans and actors as recorded map markers.

The initial Eastern Kingdoms import used a pinned community
[extracted asset mirror](https://github.com/Elwynsiaa/wow-3.3.5a-asset-explorer), revision
`f6d364fbdeb43481f4553a511cfc1fcbd76ba2cb`. Its earlier manifests remain as provenance. The full installation's
per-file SHA-256 records are in `data/client-asset-manifest.json`, and its audits are
`data/client-texture-audit.json` and `data/client-terrain-audit.json`. Assets stay in ignored local directories.

To reproduce the viewer's continent data and icon extraction from the installed client:

```powershell
./bin/clientdata.exe -client var/local/wow-client extract data
./bin/clientdata.exe -client var/local/wow-client icons data
./command-center.ps1 -Stop
./command-center.ps1
```

Build that extractor from current source (`go build -o bin/clientdata.exe ./azsdk/cmd/clientdata`) before
repeating the import. Its coordinate parser now treats zero-padded grid names such as `08` and `09` as decimal,
preventing misplaced or overwritten tiles. Model-placement caches distinguish maps and model kinds so switching
continents cannot reuse another map's placed geometry. Viewer cache versions were advanced for these changes.

The pinned `scripts/download_map_assets.py` helper remains available for regional downloads when no local client
is present. It caches downloads and validates staged model groups, textures and terrain before installation.

The renderer now reads original ADT shadow masks at four times the minimap's sampling resolution. Terrain and
model textures use bilinear filtering, including alpha-aware foliage mipmaps, to reduce blocky edges and dark
fringes. The command-center layout is unchanged. Game services are left running during imports/viewer restarts.
Use `-maps 0` with the extractor for Eastern Kingdoms only. Asset imports and viewer restarts leave game
services and saved characters running independently.

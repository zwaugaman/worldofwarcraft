# Map fidelity upgrade — December 5, 2026

The command center at <http://127.0.0.1:8801/command> now uses original 3.3.5a client map assets in the imported
Northshire, Stormwind and Goldshire region. Its ground textures, cobbled paths, buildings/roofs, trees/foliage,
water and model shadows were inspected in the browser with both real local characters still connected.

## Asset download

No local graphical client or MPQ archive was found in the searched game, program, downloads and document
locations. The user authorized finding and downloading the needed data. Assets came from the public
[3.3.5a asset mirror](https://github.com/Elwynsiaa/wow-3.3.5a-asset-explorer), pinned to commit
`f6d364fbdeb43481f4553a511cfc1fcbd76ba2cb`.

- Map: 0, Eastern Kingdoms; server grids 47–50 and 30–33, a 4 × 4 region.
- Converted minimap images: 16.
- Terrain/model/texture dependencies: 3,013 files, 127,574,971 bytes (about 122 MiB).
- Road rasters: 11 grids.
- Failed indexed downloads: 0.
- Data files only: no executable, installer, script or DLL was downloaded or run from the mirror.
- Source and per-file SHA-256 records: `data/map-asset-manifest.json` and staging's `asset-manifest.json`.

The assets are a regional map-data import, not a complete playable WoW client. Other areas retain the terrain
fallback until imported. `scripts/download_map_assets.py` reproduces a pinned import or extends its region,
with `cmd/azassets` using the existing client-data parsers to collect the actual dependency tree. A repeated
single-grid `--prepare-only` run checked the helper and cache without replacing the installed region.

## Rendering and verification

The viewer now advertises `tileVersion: 3`, `detail: [0]` and detail levels up to 4 (about 0.13 yards per pixel).
The existing textured detail renderer is reused. `HasDetail` now checks each continent's own imported directories
so a regional import does not advertise detailed assets for all continents. Canvas smoothing is enabled at high
quality for base tiles, avoiding blocky magnification while detailed tiles load.

Validation passed:

- Client-data, command-center and asset-downloader Go tests; Go vet for the affected packages; JavaScript syntax
  and Python compilation checks.
- `world.TestDetailTile`: actual imported detail tile decodes at 256 × 256 and contains high-resolution detail.
- `world.TestPlacementMatchesVmaps`: the rendered Goldshire inn and Elwynn tree positions match server collision
  geometry within the existing tolerances.
- Blur, thin-texture mip and water-layer rendering checks.
- Browser inspection of textured terrain, cobbled paths, roof surfaces, tree geometry and shadows, plus both live
  characters and the existing combat history; no browser console errors/warnings were reported.
- Browser map capture produced `var/local/command-center-acceptance/textured-map.png`; a copy is in the live
  screenshot folder as `leeroy-textured-map-2026-12-05T19-25-01Z.png`.

Only the owned command-center viewer was restarted to pick up the assets. The game processes, character state,
and other chats' instances were left running.

## Expanded extraction and rendering follow-up

The later request to improve the extracted map data kept the command-center layout and extended the import
from 16 grids to **all 687 indexed terrain tiles on map 0 (Eastern Kingdoms)**. The source revision is unchanged.

The installed `data/map-asset-manifest-0.json` records:

- 687 converted minimap images and 687 parsed terrain tiles.
- 11,693 terrain/model/texture files, 1,160,872,003 bytes (about 1.08 GiB).
- 2,892 unique model files and 4,436,531 model triangles.
- 3,495 decoded material/ground textures.
- 157,565 unique M2 placements (trees, props, fences, etc.) and 1,594 unique WMO placements (buildings, bridges, etc.).
- 165,260 terrain chunks with original packed MCSH shadow masks, and 17,389 WMO liquid tiles in the loaded model definitions.
- Road rasters for 222 grids.
- Zero failed indexed downloads and zero missing or undecodable staged dependencies.

These placement counts exclude repeated placement IDs across neighbouring ADTs. Model triangle and liquid
counts describe distinct model definitions, rather than multiplying them by all placements. These are static
world assets; live character/NPC state continues to come from the existing game recording.

`cmd/azassets` now audits its staged dependency tree before installation. This detects absent WMO groups and
invalid textures even when a permissive model loader would have skipped them. The helper refuses to install a
failed audit and preserves the report in staging. Minimap counts now count actual written PNGs rather than
listed-but-missing source entries.

Detail version 9 reads original terrain shadow masks at 64 samples per chunk (four times the minimap's linear
sampling resolution) and adds their fine detail while retaining the minimap's baked low-frequency colour.
Ground and model textures now use repeating bilinear sampling; alpha-weighted filtering and mipmaps avoid
black fringes around transparent foliage. A resize preserves the viewed world centre and zoom instead of
refitting to the recorded players, so a copied link can explore distant extracted areas.

Verification passed for the importer, client-data and command-center packages, relevant world-rendering tests,
Go vet, JavaScript syntax and Python compilation. New regression checks cover packed shadow extraction,
corrupt shadow offsets, filtered shadows, repeating textures, transparent foliage, missing WMO groups, invalid
textures and accurate minimap counts. An actual newly imported snowy terrain detail tile returned JPEG data
outside the initial region; command-state latency after cold rendering was about 15 ms.

The refreshed command center displayed the improved Northshire terrain/models with both characters
`in_world`. The browser reported no console errors or warnings. Its map capture is
`var/local/command-center-acceptance/expanded-map.png`, with a copy in the screenshot feed named
`leeroy-expanded-map-2026-12-05T19-42-26Z.png`. The state snapshot is `expanded-map-state.json` in the same
acceptance directory.

A separate browser inspection of Booty Bay at `x=-14350, y=517` showed the newly imported textured docks,
roofs and water outside the original 16-tile region. Changing the browser viewport to 960 × 640 and resetting
it preserved the location and zoom (`z=12`) rather than returning to Northshire; no console errors/warnings
were reported. The temporary inspection tab was closed and the default viewport restored. The command-center
tab was refreshed and kept open, displaying both live characters as the other game work continued. Other
continents still use their existing terrain fallback.

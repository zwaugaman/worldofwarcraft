# Full local texture installation

The user's request was to install all textures while preserving headless game operation and the instruction
to stop repeated screenshots. The source is the existing 3.3.5a build-12340 English client in
`var/local/wow-client/`, whose download/integrity records are in `var/local/downloads/wow-12340/`. No additional
game download, game executable launch, gameplay command or production capture was needed.

## Inventory and validation

- Union of archive lists: 204,379 named files, including 111,072 texture names.
- 106,831 nonempty BLP textures extracted and decoded with zero decode errors.
- 4,241 texture names resolve to zero-byte entries in the original archives. Every one was read again and
  confirmed empty before classification as an excluded placeholder; none is counted as an installed image.
- 6,307 interface icon textures decoded to PNG, including icons not referenced by the current DBC tables.
- All original terrain, WDT, WMO, M2 and skin data was extracted alongside the textures.
- Four continent audits found no missing or undecodable terrain, model groups, models or material textures.

| Map | Terrain tiles | Matching minimap tiles | Models audited | Textures audited |
|---|---:|---:|---:|---:|
| Eastern Kingdoms | 687 | 687 | 2,892 | 3,495 |
| Kalimdor | 1,018 | 1,018 | 3,035 | 3,229 |
| Outland | 800 | 800 | 3,604 | 3,480 |
| Northrend | 1,131 | 1,131 | 4,533 | 4,407 |

Counts within continent audits overlap because models and textures can be shared across maps. The global
texture count is unique by normalized archive path.

## Extraction and rendering corrections

Coverage comparison found the extractor used `fmt.Sscan` for zero-padded decimal grid names. `08` and `09`
failed as octal values and became zero, causing misplaced images and Outland collisions. The importer now
uses decimal parsing. Regenerated minimaps match every terrain grid on all four continents, with no extras.
A fixture test covers both coordinates, PNG decoding and selected-grid extraction.

Placed-model caching and deduplication now include the map and model kind. A geometry fixture verifies that
the same placement is reused within its own map, while matching IDs in another map or model kind remain
independent. Tile/detail cache versions were advanced to invalidate earlier browser images.

## Evidence

The ignored local work directory `var/local/map-assets/` contains archive inventory, full extraction logs,
per-file SHA-256 records, texture and continent dependency audits, corrected grid coverage and installation
verification. Installed manifests/audits are in `data/client-asset-manifest.json`,
`data/client-texture-audit.json` and `data/client-terrain-audit.json`. Files publish through unique temporary
names and atomic replacement; identical existing files are reused.

Client-data and viewer Go tests, focused model-placement checks and Go vet passed. Production verification
uses text-only HTTP requests and compares existing capture filenames/sizes. Only the owned viewer on port
8801 is restarted to pick up code/assets; automatic capture stays off. Dungeon textures and actor textures
are installed data, while the viewer's existing dungeon floor plans and actor markers keep their behavior.

The completed installation contains 170,232 client files (12,656,142,309 bytes), plus 3,636 minimap PNGs,
796 road rasters, 6,307 icon PNGs and two icon DBC tables. The final text-only viewer check confirmed detailed
maps `[0, 1, 530, 571]`, tile version 4, detail version 10, preserved controls and both Leeroy characters in
world. Auto was off, capture was idle, and all 11 existing production capture files were unchanged. Evidence:
`var/local/map-assets/all-client-assets/installation-verification.json` and
`var/local/command-center-acceptance/all-textures-verification.json`.

## Independent installed-file recheck

At the user's subsequent request to confirm every texture was installed, a fresh read-only audit reindexed all
18 source MPQs and examined the actual installed files in `data/`, rather than relying on staging results.

- All 106,831 installed textures matched their manifest size/SHA-256, matched the current MPQ bytes exactly,
  and decoded successfully.
- All 4,241 excluded entries were reread from the MPQs and again confirmed zero bytes. Together these account
  for every one of the 111,072 texture names in the fresh archive inventory.
- All 63,401 installed model/terrain files matched their manifest sizes and SHA-256 hashes.
- All 10,741 derived files (minimaps, roads, icons and the two icon DBCs) matched their verified extraction;
  every derived PNG also decoded successfully.
- No missing, altered or undecodable files were found. No repair was necessary.
- Text-only viewer inspection again confirmed detail maps `[0, 1, 530, 571]`, automatic capture off and no
  active capture. The audit made no production capture request and wrote no images.

The audit verified 12,656,142,309 installed client bytes in 236.52 seconds. Evidence:
`var/local/map-assets/all-client-assets/installed-texture-recheck.json` and
`var/local/map-assets/all-client-assets/installed-texture-viewer-recheck.json`.

## Texture-reference coverage and archive lookup check

The continued audit scanned all 39,286 installed ADT, M2 and WMO files, including dungeon data. It checked
30,152 unique statically referenced textures against their installed hashes and decoded them successfully.
No static terrain/model texture installation gaps were found. The 60 empty original model records were
recorded explicitly; 9,012 replaceable texture slots were handled separately from literal texture paths.

Database checks then used the actual record fields for character appearance, creature models/skin variations,
baked NPC skins, spell/item icons and liquid textures. They examined 92,398 bindings and verified 33,417 unique
bound textures, including the numeric frames for seven supplied liquid animation sequences. One procedural
water template has no matching source files. Six older TGA icon names resolve to already installed BLP files.
Raw string-table fragments and relative names are retained as diagnostics rather than treated as literal paths.

No available bound texture was missing, altered or undecodable. There are 307 remaining literal database paths
that are not supplied by the current client. A direct lookup in every one of the 18 physical MPQs, including
archives outside the normal client lookup order, found none of these paths. The pinned mirror's full catalog
also has none. Provider hashes show the selected character, creature, skin and icon DBCs come from the latest
available locale patches; their references were not being read from an older table by mistake. These are
unresolved source references and are not counted as installed textures or hidden by a fabricated replacement.

The available original texture installation is complete. The current viewer still advertises detailed maps
`[0, 1, 530, 571]`; automatic capture remains off. These checks did not launch a graphical client, request a
production capture or change game state. Evidence in `var/local/map-assets/all-client-assets/`:

- `texture-reference-audit.json`: static terrain/model reference coverage.
- `database-texture-audit.json`: resolved skin/icon/liquid bindings and explicit unresolved source paths.
- `archive-lookup-audit.json`: direct archive checks and database provider hashes.
- `texture-coverage-summary.json`: combined results and current text-only viewer verification.

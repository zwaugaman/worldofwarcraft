# Headless screenshots — December 5, 2026

The command center's **Screenshots** pane now has a real offscreen map-capture producer. It renders from the
same extracted client assets and recorded game state as the map, without a graphical WoW client, browser
capture engine, desktop capture or additional game login. This is a labelled 2D map snapshot; native 3D camera
frames remain a separate capability of the optional graphical observer.

The current layout is retained. The pane adds resolution/focus/foliage controls, an automatic feed, thumbnails,
older/newer navigation, PNG downloads and JSON metadata downloads. The existing Capture map button now saves
an offscreen snapshot before opening its preview. Current-view captures preserve the view framing within the
chosen resolution. Labels, health bars and the footer scale with output resolution, with collision avoidance
for characters standing together.

Each saved image's metadata records the viewer URL, SDK endpoint and scene title. The viewer URL also appears
in the image footer. Dynamic actors remain inside their own viewer store and capture worker; matching names
or creature identifiers in separate realms do not merge their state or capture caches. A regression check
uses identical actor names with distinct viewer/SDK endpoints. Source identity and recording/creation times
remain available after downloading the image and metadata.

The worker follows selected characters from the newest recording even when no browser is open. Its interval
is configurable; 24 automatic images are retained, while manual captures and external images are preserved.
Stopping auto cancels an in-progress job between tile renders. There is one admitted capture per viewer,
bounded image/tile work and a 90-second job deadline. The game-record store lock is released before rendering.
Images publish atomically, and the gallery omits incomplete external image containers. Thumbnail decoding is
bounded and serialized independently of game RPC.

## Verification

- All command-center tests, Go vet and JavaScript syntax checks passed. PowerShell parsed successfully.
- New tests cover PNG stitching axes across tile boundaries, saved metadata, gallery publication, thumbnails,
  latest-image access, invalid sizes/views/times, request-origin restrictions, overlapping job rejection,
  cancellation, browser-independent auto work, cancellation of in-progress auto work, retention ownership,
  and omission of incomplete images.
- A real 1600 × 900 capture rendered 28 detail tiles at level 4, with zero fallback tiles, in **4.271 seconds**.
  During that render, six command-state requests completed in **8–61 ms** and both characters stayed in world.
  Evidence: `var/local/command-center-acceptance/headless-capture-verification.json` and
  `headless-capture-metadata.json`; initial image `headless-capture-1600.png`.
- The server's timer produced **six automatic frames** without browser capture requests. Their recording
  timestamps advanced between frames. The test was then stopped explicitly. Evidence:
  `var/local/command-center-acceptance/headless-auto-verification.json`.
- `./capture-map.ps1 capture -Width 1920 -Height 1080` generated an actual 1920 × 1080 image. No `Wow.exe`
  process was running during that CLI check. Evidence: `headless-cli-capture.json` and
  `headless-capture-1920.png` in the acceptance directory.
- Browser verification exercised the 2560 × 1440 preset, character selection, Capture now, the resulting
  gallery image, thumbnails, older/newer navigation, PNG and JSON downloads, enabling/disabling automatic
  captures, and Capture map's saved-preview dialog. Its current-view image was 968 × 1080, preserving the
  tall map pane. No browser console errors or warnings were reported.

Only the owned viewer on port 8801 was restarted. The realm, agents, character sessions, game speed, optional
observer and other viewers were not started/stopped by this work. The game remained headless throughout.

## Reliability follow-up without more screenshots

After the user stopped screenshot-taking, the follow-up was verified using Go fixtures, a pure JavaScript
request controller and text-only local API checks. No browser capture or production map-capture request was
used for these checks. Automatic capture stayed off.

- Stop now cancels manual work as well as auto work, and cannot be undone by delayed settings requests.
- Image publication and Stop share a short commit lock. Prepared files cannot publish after cancellation.
- Status reports stage and completed/total sections, with ordered revisions for progress and configuration.
- Session IDs distinguish viewer restarts; clients ignore replies from retired sessions.
- Automatic checks ignore clock-only updates, sub-quarter-yard jitter and array arrival order, while retaining
  movement, health, target, death, stale-state and source-realm changes.
- Settings changes are serialized and coalesced. Character selection updates an active character-following
  configuration. Stop aborts pending requests and discards queued enables.
- Errors persist across polling, cancellation clears its progress message when finished, and saved screenshots
  keep their saved-time/source context instead of inheriting the live map clock.

New Go tests exercise cancellation/publication, stale enable rejection, progress snapshot concurrency, change
detection and page wiring. Seven Node controller tests cover late replies, queued edits, Stop races, conflicts,
restart sessions, persistent errors and cancellation completion. These checks use simulated data.

The updated viewer was deployed on port 8801. Text-only requests confirmed page/script wiring, the Stop
endpoint and revision change, automatic capture off, no active capture, preserved command controls and both
characters still in world. The 11 existing production PNGs were unchanged across deployment; no new capture
request or browser check was made. Evidence: `var/local/command-center-acceptance/capture-reliability-verification.json`.

# Optional 3D observer on Windows

The AzerothCore realm and Leeroy characters run independently of the stock
3.3.5a graphical client. The client can be closed between screenshots. The live
map, event stream and Stats view remain available while it is off.

```powershell
./observer.ps1 setup
./observer.ps1 on
./observer.ps1 capture
./observer.ps1 off
./observer.ps1 status
```

`on` opens the graphical client. Log in using the local observer account printed
by `status`, choose its observer character, and enter the world. The two agent
accounts stay connected. The observer add-on enables GM invisibility, moves to
`Leeroywar`. Screenshots are manual; there is no automatic capture timer.
In game, `/observer target Leeroymage` moves to another character and
`/observer` saves a frame immediately.

`capture` waits up to 20 seconds for a fresh native screenshot. While it waits,
press Print Screen in the client or enter `/observer` to take a frame; the command
copies it into the realm's screenshot feed. Open the dashboard's **Screenshots** view at
<http://127.0.0.1:8800/command>. Images are preserved under
`var/local/screenshots/`; captures include their realm name. They are renderer
frames, without synchronization to a particular server simulation tick.

Captures publish a complete file using a unique temporary name and retry brief
Windows file locks. A persistent destination lock reports an error while keeping
the previous image. Partly written or disappearing source frames are skipped.

`off` disconnects and confirms logout of only the dedicated observer character,
then stops only its recorded graphical process. It never shuts down the realm,
MySQL, the headless clients, scenarios, map viewer, or another realm's observer.
Closing the game window normally also works. `on` is safe to repeat.

Use `-Target <character>` when opening, and `-Instance <existing-world>` for an
isolated realm. The stock client requires a **1x** realm; the launcher refuses a
scaled world and leaves its speed unchanged. The selected realm must already be
running. It does not automatically create or restart a world.

The shared original client is in `var/local/wow-client/`. Each realm has a private
`observer/client/` folder with hard links to static MPQ assets and the verified
stock executable, plus its own realmlist, WTF, cache, add-on and screenshots.
`-Client <folder>` can select another copy of that stock English 12340 client.
The folder can be on another drive or a filesystem without hard links. The
installer then copies static assets into the private client, using additional
disk space. Interrupted copies can be retried; complete identical copies are
reused, and conflicting files are reported without overwriting them.
The executable is checked against the Blizzard-signed original's SHA-256.
Downloaded launchers, third-party add-ons and patchers are not installed.

The original downloads, integrity records and provenance are in
`var/local/downloads/wow-12340/`. Game assets and local accounts are ignored by Git.

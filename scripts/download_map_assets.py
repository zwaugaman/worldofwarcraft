"""Download pinned 3.3.5a map assets and their dependencies for the local viewer.

python scripts/download_map_assets.py
python scripts/download_map_assets.py --map 0 --region 47:50,30:33

Only data files are fetched. The repository's own Go extractor prepares the
minimap, terrain, model, texture and road files; game services are not restarted.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "Elwynsiaa/wow-3.3.5a-asset-explorer"
REVISION = "f6d364fbdeb43481f4553a511cfc1fcbd76ba2cb"
SOURCE = f"https://raw.githubusercontent.com/{REPOSITORY}/{REVISION}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", type=int, choices=(0, 1, 530, 571), default=0)
    parser.add_argument("--region", default="47:50,30:33", help="server grids gx0:gx1,gy0:gy1")
    parser.add_argument("--prepare-only", action="store_true", help="leave output in staging")
    args = parser.parse_args()
    work = ROOT / "var/local/map-assets"
    work.mkdir(parents=True, exist_ok=True)
    index = work / f"file-index-{REVISION}.json"
    if not index.exists():
        print("Downloading the pinned asset index...", flush=True)
        with urllib.request.urlopen(f"{SOURCE}/file-index.json", timeout=60) as response:
            content = response.read((64 << 20) + 1)
        if len(content) > 64 << 20:
            raise RuntimeError("Asset index is larger than expected")
        json.loads(content)  # validate before saving
        index.write_bytes(content)
    rows = json.loads(index.read_bytes())
    paths = {row["P"].replace("\\", "/").lower(): row["P"].replace("\\", "/") for row in rows}
    path_index = work / f"paths-{REVISION}.json"
    path_index.write_text(json.dumps(paths), encoding="utf-8")
    go = ROOT / "var/local/tools/go/bin/go.exe"
    if not go.exists():
        installed_go = shutil.which("go")
        if not installed_go:
            raise RuntimeError("Install Go or run the local Windows setup first")
        go = Path(installed_go)
    binary = ROOT / "bin/azassets.exe"
    binary.parent.mkdir(exist_ok=True)
    subprocess.run([str(go), "build", "-p", "2", "-o", str(binary), "./cmd/azassets"], cwd=ROOT, check=True)
    prepared = work / f"prepared-{args.map}"
    subprocess.run([str(binary), "-source", SOURCE, "-index", str(path_index), "-cache", str(work / "client"),
                    "-out", str(prepared), "-map", str(args.map), "-region", args.region], cwd=ROOT, check=True)
    manifest_path = prepared / "asset-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    inspection = manifest.get("inspection")
    if manifest["failures"] or not inspection or inspection["problems"]:
        raise RuntimeError(f"Map dependency validation failed; preserving staging at {prepared}")
    if not args.prepare_only:
        for name in ("minimap", "client", "roads"):
            shutil.copytree(prepared / name, ROOT / "data" / name, dirs_exist_ok=True)
        shutil.copy2(manifest_path, ROOT / "data" / f"map-asset-manifest-{args.map}.json")
        print("Map assets installed. Restart and refresh the viewer to load the new coverage.", flush=True)
    else:
        print(f"Prepared assets: {prepared}", flush=True)


if __name__ == "__main__":
    main()

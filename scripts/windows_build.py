"""Stage native Go tools without replacing executables held by running worlds.

build publishes a complete build for subsequent launches, then refreshes bin/
where Windows permits. packages prints the supported native command packages.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]


def go_executable(root):
    downloaded = root / "var/local/tools/go/bin/go.exe"
    found = str(downloaded) if downloaded.is_file() else shutil.which("go.exe")
    if not found:
        raise RuntimeError("Go is missing; install the version in go.work")
    return found


def native_environment(root, go):
    env = os.environ.copy()
    env["GOWORK"] = str(root / "go.work")
    info = subprocess.check_output([go, "env", "-json", "GOHOSTOS", "GOHOSTARCH"],
                                   cwd=root, env=env, text=True, encoding="utf-8",
                                   timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    host = json.loads(info)
    if host["GOHOSTOS"] != "windows":
        raise RuntimeError("This build command requires a native Windows Go toolchain")
    env.update(GOOS="windows", GOARCH=host["GOHOSTARCH"])
    return env


def command_packages(root, go, env):
    output = subprocess.check_output(
        [go, "list", "-f", '{{if eq .Name "main"}}{{.ImportPath}}{{end}}', "./azsdk/cmd/...", "./cmd/..."],
        cwd=root, env=env, text=True, encoding="utf-8", timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    # The benchmark supervisor uses Unix process groups. Every other native
    # command is discovered, including locally added scenario and asset tools.
    packages = [line.strip() for line in output.splitlines()
                if line.strip() and line.strip().rsplit("/", 1)[-1] != "azbench"]
    names = [package.rsplit("/", 1)[-1] for package in packages]
    if not packages or len(set(names)) != len(names):
        raise RuntimeError("Native command packages are empty or have conflicting executable names")
    return packages


def staged_tool(name, root, local):
    """Return a verified candidate; a manifest cannot redirect to arbitrary paths."""
    path = local / "tool-build.json"
    if not path.is_file():
        return None
    # Import lazily: windows_lab also uses this resolver for new launches.
    import windows_lab as lab
    manifest = lab.read_json(path)
    if not isinstance(manifest, dict) or manifest.get("version") != 1 or not isinstance(manifest.get("tools"), dict):
        raise RuntimeError(f"Invalid native tool build manifest: {path}")
    relative = manifest["tools"].get(name)
    if relative is None:
        return None
    if not isinstance(relative, str):
        raise RuntimeError(f"Invalid native tool path for {name}")
    candidate = (root / relative).resolve()
    builds = (local / "tool-builds").resolve()
    if candidate.parent.parent != builds or candidate.name != name + ".exe":
        raise RuntimeError(f"Native tool {name} leaves its build directory: {candidate}")
    if not candidate.is_file():
        raise RuntimeError(f"Native tool {name} is missing: {candidate}; run ./local.ps1 build again")
    return candidate


def mirror_tool(source, destination):
    """An unsuccessful mirror leaves the old executable complete and untouched."""
    temporary = destination.with_name(destination.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        shutil.copy2(source, temporary)
        try:
            temporary.replace(destination)
        except PermissionError:
            return False  # Windows holds loaded images; the staged tool is ready.
        return True
    finally:
        temporary.unlink(missing_ok=True)


def build(root=ROOT):
    import windows_lab as lab
    root = Path(root).resolve()
    local = root / "var/local"
    go = go_executable(root)
    env = native_environment(root, go)
    with lab.file_lock(local / ".tool-build.lock", timeout=0):
        packages = command_packages(root, go, env)
        build_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:12]
        directory = local / "tool-builds" / build_id
        directory.mkdir(parents=True)
        print(f"Building {len(packages)} native tools into {directory}", flush=True)
        subprocess.run([go, "build", "-p", "2", "-o", str(directory) + os.sep, *packages],
                       cwd=root, env=env, check=True, timeout=900,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        tools = {}
        for package in packages:
            name = package.rsplit("/", 1)[-1]
            executable = directory / (name + ".exe")
            with executable.open("rb") as binary:
                if binary.read(2) != b"MZ":
                    raise RuntimeError(f"Build did not produce a Windows executable: {executable}")
            tools[name] = executable.relative_to(root).as_posix()
        # No launch switches to this build until every expected executable exists.
        manifest = {"version": 1, "id": build_id, "created_at": datetime.now(timezone.utc).isoformat(),
                    "tools": tools}
        lab.write_json(local / "tool-build.json", manifest)
        (root / "bin").mkdir(exist_ok=True)
        pending = []
        for name, relative in tools.items():
            try:
                mirrored = mirror_tool(root / relative, root / "bin" / (name + ".exe"))
            except OSError:
                mirrored = False
            if not mirrored:
                pending.append(name)
        print(f"Native build {build_id} is ready for new launches.", flush=True)
        if pending:
            print("Original bin executables kept intact: " + ", ".join(pending), flush=True)
        return {"success": True, "build": build_id, "tools": tools, "pending_bin_tools": pending}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "packages"))
    args = parser.parse_args()
    if args.command == "build":
        result = build()
        print(json.dumps(result, indent=2))
    else:
        go = go_executable(ROOT)
        print("\n".join(command_packages(ROOT, go, native_environment(ROOT, go))))


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Native build failed: {error}") from None

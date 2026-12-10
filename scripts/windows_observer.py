"""An optional stock WoW 12340 renderer, independent of the headless clients.

Client assets use hard links when available, with private copies on other drives
or filesystems. WTF, cache, accounts and captures are private to each realm.
Only the process recorded by this manager can be closed.
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time

import windows_lab as lab

STOCK_CLIENT_SHA256 = "aa63a5750d60ef16746c686b3d5e26876d98953eab08b1c026cd0faf78e88cb8"


def same_contents(original, destination):
    if not destination.is_file() or original.stat().st_size != destination.stat().st_size:
        return False
    with original.open("rb") as left, destination.open("rb") as right:
        while True:
            chunk = left.read(1024 * 1024)
            if chunk != right.read(1024 * 1024):
                return False
            if not chunk:
                return True


def install_asset(original, destination):
    """Keep shared assets intact and publish only complete private copies."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if os.path.samefile(original, destination) or same_contents(original, destination):
            return
        raise RuntimeError(f"An existing private client file differs: {destination}")
    try:
        os.link(original, destination)
        return
    except OSError as error:
        # A different volume, FAT/exFAT, or a share may disallow links but allow
        # ordinary copies. Missing sources and full disks remain real errors.
        if (error.errno not in {errno.EXDEV, errno.EPERM, errno.EACCES, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK}
                and getattr(error, "winerror", None) not in {1, 5, 17, 50, 1142, 1314}):
            raise
    print(f"Copying client asset (hard links unavailable): {original.name}", flush=True)
    descriptor, name = tempfile.mkstemp(prefix=destination.name + ".", suffix=".tmp", dir=destination.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        shutil.copyfile(original, temporary)
        # Windows rename refuses an existing destination, preserving any file
        # that appeared while the copy was in progress.
        temporary.rename(destination)
    finally:
        temporary.unlink(missing_ok=True)


def write_capture(path, data, deadline):
    """Publish a complete frame, allowing short Windows reader/scanner locks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        temporary.write_bytes(data)
        while True:
            try:
                temporary.replace(path)
                return
            except PermissionError as error:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"Screenshot destination stayed locked: {path}") from error
                time.sleep(min(0.05, remaining))
    finally:
        temporary.unlink(missing_ok=True)


def character_name(value):
    if not re.fullmatch(r"[A-Za-z]{2,12}", value):
        raise argparse.ArgumentTypeError("target must be a character name, 2-12 letters")
    return value


class Observer:
    def __init__(self):
        self.directory = lab.LAB / "observer"
        self.path = self.directory / "state.json"
        self.state = lab.read_json(self.path) if self.path.exists() else {}
        self.client = self.directory / "client"

    def save(self):
        lab.write_json(self.path, self.state)

    def running(self):
        process = self.state.get("process", {})
        identity = lab.process_identity(process["pid"]) if process.get("pid") else None
        return bool(identity and identity.get("created") == process.get("created")
                    and Path(identity["exe"]) == Path(process["exe"]).resolve())

    def require_realm(self):
        records = lab.records()
        for service in ("mysql", "auth", "world"):
            if (not lab.owned(service, records)
                    or lab.listener_pid(lab.PORTS[service]) != records[service]["pid"]):
                raise RuntimeError(f"Start the selected realm first: ./local.ps1 start -Instance {lab.INSTANCE}")
        clock = lab.clock_state()
        if clock and clock["speed"] != 1:
            raise RuntimeError("The stock graphical client requires a 1x world. This command does not change the running clock.")

    def online(self):
        if not self.state.get("account_id"):
            return False
        return lab.sql(f"SELECT online FROM acore_characters.characters WHERE name='{self.state['character']}' AND account={self.state['account_id']};") == "1"

    def check_character(self):
        row = lab.sql(f"SELECT account FROM acore_characters.characters WHERE name='{self.state['character']}';")
        if row != str(self.state["account_id"]):
            raise RuntimeError("Observer character ownership does not match its saved account")

    def provision(self, target):
        self.require_realm()
        if not self.state:
            suffix = hashlib.sha256(lab.INSTANCE.encode()).hexdigest()[:4]
            letters = ''.join(chr(97 + int(x, 16)) for x in suffix)
            self.state = {"version": 1, "instance": lab.INSTANCE,
                          "account": "leeroyobserver" if lab.INSTANCE == "default" else "observer" + suffix,
                          "password": "leeroyobserver" if lab.INSTANCE == "default" else "observer" + suffix,
                          "character": "Leeroyeye" if lab.INSTANCE == "default" else "Observer" + letters}
            self.save()
        account = self.state["account"]
        existing = lab.sql(f"SELECT id FROM acore_auth.account WHERE username='{account.upper()}';")
        if existing and existing != str(self.state.get("account_id", "")):
            raise RuntimeError(f"Account {account} exists outside this observer; credentials were left untouched")
        if not existing:
            lab.run([lab.runtime_binary("azaccount"), "-user", account,
                     "-password", self.state["password"], "-gm", "3"], capture_output=True)
            self.state["account_id"] = int(lab.sql(f"SELECT id FROM acore_auth.account WHERE username='{account.upper()}';"))
            self.save()
        if self.state.get("prepared"):
            self.check_character()
            return
        if self.running() or self.online():
            raise RuntimeError("Close the observer before preparing its character")
        name = self.state["character"]
        existing_character = lab.sql(f"SELECT account FROM acore_characters.characters WHERE name='{name}';")
        if existing_character and existing_character != str(self.state["account_id"]):
            raise RuntimeError(f"Character {name} belongs to another account")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        script = self.directory / "prepare.lua"
        script.write_text('chat.command(".gm on")\nchat.command(".gm visible off")\nchat.command(".cheat god on")\n'
                          f'chat.command(".appear {target}")\n', encoding="utf-8")
        print("Preparing the separate observer character (normal logout follows)...", flush=True)
        lab.run([lab.runtime_binary("azsdk"), "-char", name, "-account", account,
                 "-password", self.state["password"], "-race", "1", "-class", "1",
                 "-auth", f"127.0.0.1:{lab.PORTS['auth']}", "-listen", f"127.0.0.1:{port}",
                 "-data", lab.ROOT / "data", "-script", script, "-duration", "18s"],
                capture_output=True, timeout=70)
        self.check_character()
        deadline = time.monotonic() + 20
        while self.online():
            if time.monotonic() > deadline:
                raise RuntimeError("Observer setup has not confirmed logout; graphical launch was withheld")
            time.sleep(0.5)
        self.state["prepared"] = True
        self.save()

    def install(self, source, target):
        if self.running():
            raise RuntimeError("Close this observer before changing its client files")
        source = source.resolve()
        if (source == self.client.resolve() or source in self.client.resolve().parents
                or self.client.resolve() in source.parents):
            raise RuntimeError("Choose the shared original client folder, outside the observer runtime")
        if not (source / "Wow.exe").is_file() or not (source / "Data/enUS").is_dir():
            raise RuntimeError(f"Expected Wow.exe and Data/enUS under {source}")
        if hashlib.sha256((source / "Wow.exe").read_bytes()).hexdigest() != STOCK_CLIENT_SHA256:
            raise RuntimeError("This is not the verified stock Blizzard 3.3.5.12340 Windows executable")
        # Use only stock executable/DLLs and game MPQs, never a downloaded launcher or add-on.
        files = [p for p in source.iterdir() if p.is_file() and
                 (p.name.lower() == "wow.exe" or p.suffix.lower() == ".dll")]
        files += list((source / "Data").rglob("*.MPQ"))
        files += list((source / "Data/enUS").glob("*.html"))
        for original in files:
            destination = self.client / original.relative_to(source)
            install_asset(original, destination)
        realm = f"127.0.0.1:{lab.PORTS['auth']}"
        (self.client / "Data/enUS/realmlist.wtf").write_text(f"set realmlist {realm}\n", encoding="ascii")
        (self.client / "WTF").mkdir(exist_ok=True)
        config = self.client / "WTF/Config.wtf"
        settings = {"realmlist": realm, "accountName": self.state["account"], "locale": "enUS",
                    "gxWindow": "1", "gxMaximize": "0", "gxResolution": "1280x720",
                    "gxApi": "d3d9", "maxFPS": "30", "maxFPSBk": "15", "Sound_EnableAllSound": "0",
                    "screenshotFormat": "jpeg", "screenshotQuality": "10", "cameraDistanceMaxFactor": "2",
                    "checkAddonVersion": "0"}
        contents = config.read_text(encoding="utf-8") if config.exists() else ""
        for key, value in settings.items():
            contents = re.sub(rf'^SET {re.escape(key)} .*\n?', '', contents, flags=re.M | re.I)
            contents += f'SET {key} "{value}"\n'
        config.write_text(contents, encoding="utf-8")
        addons = self.client / "Interface/AddOns/LeeroyObserver"
        addons.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(lab.ROOT / "scripts/observer-addon/LeeroyObserver.toc", addons / "LeeroyObserver.toc")
        shutil.copyfile(lab.ROOT / "scripts/observer-addon/LeeroyObserver.lua", addons / "LeeroyObserver.lua")
        (addons / "Settings.lua").write_text(f'LeeroyObserverTarget = "{target}"\n', encoding="ascii")
        (self.client / "Screenshots").mkdir(exist_ok=True)
        self.state.update(source=str(source), target=target)
        self.save()

    def on(self, source, target):
        self.require_realm()
        if self.running():
            print(json.dumps(self.status(), indent=2))
            return
        self.provision(target)
        self.install(source, target)
        if self.online():
            raise RuntimeError("The observer account is already online; no second login was started")
        process = subprocess.Popen([str(self.client / "Wow.exe"), "-windowed"], cwd=self.client,
                                   env=lab.environment(), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        identity = lab.process_identity(process.pid)
        if not identity:
            raise RuntimeError("Graphical client exited during startup; inspect its Errors folder")
        self.state["process"] = dict(identity, pid=process.pid, started=time.time())
        self.save()
        print(json.dumps(self.status(), indent=2))

    def off(self):
        if not self.running():
            print("Observer is already off.")
            return
        # Disconnect/save only our dedicated character; do not send a server shutdown.
        if self.online():
            self.require_realm()
            self.check_character()
            lab.soap(f"kick {self.state['character']} Observer renderer closing")
            deadline = time.monotonic() + 20
            while self.online():
                if time.monotonic() > deadline:
                    raise RuntimeError("Observer logout was not confirmed; its process was left running")
                time.sleep(0.5)
        process = self.state["process"]
        # Use a handle to the exact creation identity; never terminate by image name.
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x100001, False, process["pid"])
        if not handle:
            if self.running():
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            try:
                if self.running():
                    if not kernel.TerminateProcess(handle, 0):
                        raise ctypes.WinError(ctypes.get_last_error())
                    if kernel.WaitForSingleObject(handle, 10000) != 0:
                        raise RuntimeError("Observer process did not exit")
            finally:
                kernel.CloseHandle(handle)
        self.state.pop("process", None)
        self.save()
        print("Observer off. The realm and headless characters continue running.")

    def capture(self):
        if not self.running():
            raise RuntimeError("Open the observer and enter the world before requesting a 3D capture")
        deadline, requested = time.monotonic() + 20, time.time_ns()
        directory = self.client / "Screenshots"
        while time.monotonic() < deadline:
            candidates = []
            for path in directory.glob("WoWScrnShot_*.jpg"):
                try:
                    captured = path.stat().st_mtime_ns
                except OSError:  # Screenshot cleanup can race with enumeration.
                    continue
                if captured >= requested:
                    candidates.append((captured, path))
            for captured, path in sorted(candidates, reverse=True):
                try:
                    data = path.read_bytes()
                except OSError:  # The game may still hold its new screenshot open.
                    continue
                if not (data.startswith(b'\xff\xd8') and data.endswith(b'\xff\xd9')):
                    continue
                destination = lab.LAB / "screenshots" / f"3d-{lab.INSTANCE}-{path.name}"
                write_capture(destination, data, min(deadline, time.monotonic() + 5))
                lab.write_json(self.directory / "last-capture.json", {
                    "image": str(destination), "source": str(path), "captured_mtime_ns": captured,
                    "requested_ns": requested, "character": self.state["character"], "requested_start_target": self.state.get("target"),
                    "note": "Native renderer frame; target position is not synchronized to a server tick."})
                print(str(destination))
                return
            time.sleep(0.4)
        raise RuntimeError("No fresh 3D frame arrived. Enter the world and take a screenshot with Print Screen or /observer while capture is waiting.")

    def status(self):
        running = self.running()
        return {"instance": lab.INSTANCE, "running": running,
                "pid": self.state.get("process", {}).get("pid") if running else None, "client": str(self.client),
                "account": self.state.get("account"), "password": self.state.get("password"),
                "character": self.state.get("character"), "target": self.state.get("target"),
                "screenshots": str(lab.LAB / "screenshots"),
                "dashboard": f"http://127.0.0.1:{lab.PORTS['viewer']}/command"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("setup", "on", "off", "status", "capture"))
    parser.add_argument("--instance", default="default", type=lab.instance_name)
    parser.add_argument("--target", default="Leeroywar", type=character_name)
    parser.add_argument("--client", type=Path, default=lab.DEFAULT_LAB / "wow-client")
    args = parser.parse_args()
    lab.select_instance(args.instance)
    observer = Observer()
    with lab.file_lock(observer.directory / ".operation.lock", timeout=0):
        if args.action == "setup":
            observer.provision(args.target)
            observer.install(args.client, args.target)
            print(json.dumps(observer.status(), indent=2))
        elif args.action == "on":
            observer.on(args.client, args.target)
        elif args.action == "off":
            observer.off()
        elif args.action == "capture":
            observer.capture()
        else:
            print(json.dumps(observer.status(), indent=2))


if __name__ == "__main__":
    main()

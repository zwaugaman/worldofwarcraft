"""Index append-only native kills without repeatedly decoding large path logs."""
from __future__ import annotations

from dataclasses import dataclass, field
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import threading


_KILL_TYPE = re.compile(rb'"type"\s*:\s*"(?:party_)?kill"')


@dataclass
class _Cursor:
    identity: tuple
    offset: int = 0
    size: int = -1
    modified_ns: int = -1
    events: list = field(default_factory=list)
    pending: dict | None = None


class NativeKillIndex:
    def __init__(self, directory: Path, entries):
        self.directory = directory
        self.entries = set(entries)
        self.files = {}
        self.last_stats = {}
        self.lock = threading.Lock()

    def _kill(self, line):
        # Native envelopes have literal type keys. Also decode escaped JSON so
        # old/imported records keep their behavior. Non-kill path payloads are
        # scanned as bytes rather than expanded into thousands of Python dicts.
        if not _KILL_TYPE.search(line) and b"\\u" not in line:
            return None
        self.last_stats["json_records_decoded"] += 1
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None
        if not isinstance(event, dict) or event.get("type") not in ("kill", "party_kill"):
            return None
        data = event.get("data")
        victim = data.get("victim") if isinstance(data, dict) else None
        entry = victim.get("entry") if isinstance(victim, dict) else None
        return event if type(entry) in (int, float) and entry in self.entries else None

    def read(self):
        with self.lock:
            return self._read()

    def _read(self):
        self.last_stats = {"bytes_read": 0, "json_records_decoded": 0, "files_reset": 0}
        present = set()
        for path in sorted(self.directory.glob("*.events.jsonl")):
            try:
                stream = path.open("rb")
            except FileNotFoundError:
                continue
            with stream:
                stat = os.fstat(stream.fileno())
                identity = (stat.st_dev, stat.st_ino, getattr(stat, "st_birthtime_ns", None))
                cursor = self.files.get(path.name)
                reset = (cursor is None or cursor.identity != identity or stat.st_size < cursor.size
                         or (stat.st_size == cursor.size and stat.st_mtime_ns != cursor.modified_ns))
                if reset:
                    cursor = self.files[path.name] = _Cursor(identity)
                    self.last_stats["files_reset"] += 1
                present.add(path.name)
                if stat.st_size == cursor.size and stat.st_mtime_ns == cursor.modified_ns:
                    continue
                # Capture one EOF so an active writer cannot extend this read
                # indefinitely. A partial tail is retried from its line start.
                end = stat.st_size
                stream.seek(cursor.offset)
                position = cursor.offset
                cursor.pending = None
                while position < end:
                    line = stream.readline(end - position)
                    if not line:
                        break
                    position += len(line)
                    self.last_stats["bytes_read"] += len(line)
                    event = self._kill(line)
                    if not line.endswith(b"\n"):
                        cursor.pending = event
                        break
                    cursor.offset = position
                    if event is not None:
                        cursor.events.append(event)
                cursor.size, cursor.modified_ns = end, stat.st_mtime_ns
        for name in set(self.files) - present:
            del self.files[name]
        return [(name, deepcopy(event)) for name, cursor in sorted(self.files.items())
                for event in cursor.events + ([cursor.pending] if cursor.pending is not None else [])]

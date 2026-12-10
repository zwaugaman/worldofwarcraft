"""Run a newly owned Windows command with timeout and cleanup.

Commands run independently. No host-memory sampling, reservations, shared slot
or prior-owner admission protocol is involved.
"""
from __future__ import annotations
import argparse
import ctypes as C
from ctypes import wintypes as W
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import uuid

def utc():
    return datetime.now(timezone.utc).isoformat()


class Refused(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


class WaitExpired(RuntimeError):
    pass


def check_cancel(cancel):
    if cancel():
        raise Cancelled("Cancellation requested")


def pause(deadline, cancel, message):
    check_cancel(cancel)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise WaitExpired(message)
    time.sleep(min(0.025, remaining))
    check_cancel(cancel)
    if time.monotonic() >= deadline:
        raise WaitExpired(message)


def write_json(path, value):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, allow_nan=False)
            stream.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class StartInfo(C.Structure):
    _fields_ = [("cb", W.DWORD), ("reserved", W.LPWSTR), ("desktop", W.LPWSTR),
                ("title", W.LPWSTR), ("x", W.DWORD), ("y", W.DWORD),
                ("x_size", W.DWORD), ("y_size", W.DWORD), ("x_chars", W.DWORD),
                ("y_chars", W.DWORD), ("fill", W.DWORD), ("flags", W.DWORD),
                ("show", W.WORD), ("reserved_size", W.WORD), ("reserved_data", C.c_void_p),
                ("stdin", W.HANDLE), ("stdout", W.HANDLE), ("stderr", W.HANDLE)]


class StartInfoEx(C.Structure):
    _fields_ = [("startup", StartInfo), ("attributes", C.c_void_p)]


class ProcessInfo(C.Structure):
    _fields_ = [("process", W.HANDLE), ("thread", W.HANDLE),
                ("pid", W.DWORD), ("tid", W.DWORD)]


class BasicLimits(C.Structure):
    _fields_ = [("process_time", C.c_int64), ("job_time", C.c_int64),
                ("flags", W.DWORD), ("minimum_ws", C.c_size_t),
                ("maximum_ws", C.c_size_t), ("active_limit", W.DWORD),
                ("affinity", C.c_size_t), ("priority", W.DWORD), ("scheduling", W.DWORD)]


class IoCounters(C.Structure):
    _fields_ = [(name, C.c_uint64) for name in ("read_ops", "write_ops", "other_ops",
                                             "read_bytes", "write_bytes", "other_bytes")]


class ExtendedLimits(C.Structure):
    _fields_ = [("basic", BasicLimits), ("io", IoCounters),
                ("process_memory", C.c_size_t), ("job_memory", C.c_size_t),
                ("peak_process_memory", C.c_size_t), ("peak_job_memory", C.c_size_t)]


class Accounting(C.Structure):
    _fields_ = [(name, C.c_int64) for name in ("user", "kernel", "period_user", "period_kernel")] + [
        (name, W.DWORD) for name in ("page_faults", "total", "active", "terminated")]


class WinAPI:
    def __init__(self):
        if os.name != "nt":
            raise Refused("Supported only on Windows 10/11; no process was started")
        self.k = C.WinDLL("kernel32", use_last_error=True)
        specs = {
            "CloseHandle": ([W.HANDLE], W.BOOL),
            "GetCurrentProcess": ([], W.HANDLE),
            "OpenProcess": ([W.DWORD, W.BOOL, W.DWORD], W.HANDLE),
            "GetProcessTimes": ([W.HANDLE] + [C.POINTER(W.FILETIME)] * 4, W.BOOL),
            "QueryFullProcessImageNameW": ([W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)], W.BOOL),
            "WaitForSingleObject": ([W.HANDLE, W.DWORD], W.DWORD),
            "CreateJobObjectW": ([C.c_void_p, W.LPCWSTR], W.HANDLE),
            "SetInformationJobObject": ([W.HANDLE, C.c_int, C.c_void_p, W.DWORD], W.BOOL),
            "QueryInformationJobObject": ([W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.c_void_p], W.BOOL),
            "TerminateJobObject": ([W.HANDLE, W.UINT], W.BOOL),
            "ResumeThread": ([W.HANDLE], W.DWORD),
            "GetExitCodeProcess": ([W.HANDLE, C.POINTER(W.DWORD)], W.BOOL),
            "DuplicateHandle": ([W.HANDLE, W.HANDLE, W.HANDLE, C.POINTER(W.HANDLE), W.DWORD, W.BOOL, W.DWORD], W.BOOL),
            "InitializeProcThreadAttributeList": ([C.c_void_p, W.DWORD, W.DWORD, C.POINTER(C.c_size_t)], W.BOOL),
            "UpdateProcThreadAttribute": ([C.c_void_p, W.DWORD, C.c_size_t, C.c_void_p, C.c_size_t, C.c_void_p, C.c_void_p], W.BOOL),
            "DeleteProcThreadAttributeList": ([C.c_void_p], None),
            "CreateProcessW": ([W.LPCWSTR, W.LPWSTR, C.c_void_p, C.c_void_p, W.BOOL,
                                 W.DWORD, C.c_void_p, W.LPCWSTR, C.c_void_p, C.POINTER(ProcessInfo)], W.BOOL),
        }
        for name, (arguments, result) in specs.items():
            function = getattr(self.k, name)
            function.argtypes, function.restype = arguments, result

    def ok(self, result):
        if not result:
            raise C.WinError(C.get_last_error())
        return result

    def identity(self, handle, pid):
        times = [W.FILETIME() for _ in range(4)]
        self.ok(self.k.GetProcessTimes(handle, *(C.byref(item) for item in times)))
        image, size = C.create_unicode_buffer(32768), W.DWORD(32768)
        self.ok(self.k.QueryFullProcessImageNameW(handle, 0, image, C.byref(size)))
        return {"pid": int(pid), "creation_filetime": (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime,
                "image": image.value}

    def exited(self, handle):
        value = self.k.WaitForSingleObject(handle, 0)
        if value not in (0, 258):
            raise C.WinError(C.get_last_error())
        return value == 0


class NativeJob:
    def __init__(self, api, name):
        self.api = api
        self.handle = api.ok(api.k.CreateJobObjectW(None, name))
        self.children = []
        self.owns_children = False

    def active(self):
        value = Accounting()
        self.api.ok(self.api.k.QueryInformationJobObject(self.handle, 1, C.byref(value), C.sizeof(value), None))
        return value.active

    def done(self):
        # Job accounting can reach zero before process teardown releases files.
        return self.active() == 0 and all(self.api.exited(child.process) for child in self.children)

    def configure(self):
        value = ExtendedLimits()
        value.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; no breakaway.
        self.api.ok(self.api.k.SetInformationJobObject(self.handle, 9, C.byref(value), C.sizeof(value)))

    def spawn_suspended(self, command, cwd, stdout, stderr):
        """Atomically attach the new process to the job before any code runs.

        JOB_LIST needs Windows 10+. HANDLE_LIST passes only three stdio handles;
        the job handle cannot reach children.
        """
        import msvcrt
        api, duplicates = self.api, []
        size, attributes, initialized = C.c_size_t(), None, False
        info = ProcessInfo()
        try:
            with open(os.devnull, "rb") as input_stream:
                for stream in (input_stream, stdout, stderr):
                    target = W.HANDLE()
                    api.ok(api.k.DuplicateHandle(api.k.GetCurrentProcess(), msvcrt.get_osfhandle(stream.fileno()),
                                                api.k.GetCurrentProcess(), C.byref(target), 0, True, 2))
                    duplicates.append(target)
                api.k.InitializeProcThreadAttributeList(None, 2, 0, C.byref(size))
                attributes = C.create_string_buffer(size.value)
                api.ok(api.k.InitializeProcThreadAttributeList(attributes, 2, 0, C.byref(size)))
                initialized = True
                stdio = (W.HANDLE * 3)(*(item.value for item in duplicates))
                jobs = (W.HANDLE * 1)(self.handle)
                api.ok(api.k.UpdateProcThreadAttribute(attributes, 0, 0x20002, stdio, C.sizeof(stdio), None, None))
                api.ok(api.k.UpdateProcThreadAttribute(attributes, 0, 0x2000D, jobs, C.sizeof(jobs), None, None))
                startup = StartInfoEx()
                startup.startup.cb = C.sizeof(startup)
                startup.startup.flags = 0x100 | 1  # USESTDHANDLES | USESHOWWINDOW
                startup.startup.stdin, startup.startup.stdout, startup.startup.stderr = stdio
                startup.attributes = C.cast(attributes, C.c_void_p)
                executable = shutil.which(command[0])
                if not executable or Path(executable).suffix.casefold() != ".exe":
                    raise Refused("Command must resolve to a native .exe; use an explicit interpreter for scripts")
                flags = 0x08000000 | 0x00080000 | 0x4  # NO_WINDOW | EXTENDED_STARTUPINFO | SUSPENDED
                api.ok(api.k.CreateProcessW(executable, C.create_unicode_buffer(subprocess.list2cmdline(command)),
                                           None, None, True, flags, None, str(cwd), C.byref(startup), C.byref(info)))
                self.owns_children = True
                self.children.append(info)
                identity = api.identity(info.process, info.pid)
                return info, identity
        finally:
            if initialized:
                api.k.DeleteProcThreadAttributeList(attributes)
            for handle in duplicates:
                api.k.CloseHandle(handle)

    def resume(self, process):
        if self.api.k.ResumeThread(process.thread) == 0xFFFFFFFF:
            raise C.WinError(C.get_last_error())

    def exit_code(self, process):
        if not self.api.exited(process.process):
            return None
        value = W.DWORD()
        self.api.ok(self.api.k.GetExitCodeProcess(process.process, C.byref(value)))
        return value.value

    def stop(self):
        if self.owns_children and self.active():
            self.api.ok(self.api.k.TerminateJobObject(self.handle, 125))

    def close(self):
        for child in self.children:
            self.api.k.CloseHandle(child.thread)
            self.api.k.CloseHandle(child.process)
        self.children.clear()
        if self.handle:
            self.api.k.CloseHandle(self.handle)
            self.handle = None



def run_command(command, *, state_dir=None, cwd=None, run_timeout=3600, cancel=None):
    """Run only this call's new process tree, without reserving host capacity."""
    started = time.monotonic()
    run_id = uuid.uuid4().hex
    directory = Path(state_dir or Path.home() / ".codex" / "leeroy" / "command-runs").expanduser().resolve()
    run_dir = directory / "runs" / run_id
    record = {"schema_version": 1, "run_id": run_id, "state": "error", "started_at": utc(),
              "state_dir": str(directory), "job_name": None, "command": list(command),
              "job_started": False, "cleanup_confirmed": True, "cleanup_errors": [], "report_errors": []}
    job = None
    cancel = cancel or (lambda: False)
    try:
        if not isinstance(run_timeout, (int, float)) or not math.isfinite(run_timeout) or not 0 < run_timeout <= 86400:
            raise Refused("run_timeout must be finite and in (0,86400] seconds")
        if isinstance(command, (str, bytes)) or not command or any(not isinstance(x, str) or "\0" in x for x in command):
            raise Refused("A nonempty native executable command without NUL arguments is required")
        check_cancel(cancel)
        api = WinAPI()
        record["owner"] = api.identity(api.k.GetCurrentProcess(), os.getpid())
        run_dir.mkdir(parents=True)
        job = NativeJob(api, None)  # Anonymous job: never shared with another caller.
        job.configure()
        check_cancel(cancel)
        with (run_dir / "stdout.log").open("wb") as stdout, (run_dir / "stderr.log").open("wb") as stderr:
            child, identity = job.spawn_suspended(command, Path(cwd or Path.cwd()).resolve(), stdout, stderr)
        record.update(state="starting", child=identity)
        write_json(run_dir / "report.json", record)
        check_cancel(cancel)
        job.resume(child)
        record.update(state="running", job_started=True, admitted_at=utc(), admitted_monotonic=time.monotonic())
        deadline = record["admitted_monotonic"] + run_timeout
        write_json(run_dir / "report.json", record)
        while not job.done():
            pause(deadline, cancel, "Owned job execution deadline expired")
        record["exit_code"] = job.exit_code(child)
        record["state"] = "completed" if record["exit_code"] == 0 else "job_failed"
    except Refused as error:
        record.update(state="refused", error=str(error))
    except (Cancelled, KeyboardInterrupt) as error:
        record.update(state="cancelled", error=str(error) or "Interrupted")
    except WaitExpired as error:
        record.update(state="timed_out", error=str(error))
    except Exception as error:
        record.update(state="error", error=f"{type(error).__name__}: {error}")
    finally:
        if job is not None:
            try:
                job.stop()
                cleanup_deadline = time.monotonic() + 5
                while not job.done():
                    pause(cleanup_deadline, lambda: False, "Contained cleanup did not drain")
                record["cleanup_confirmed"] = True
            except Exception as error:
                record["cleanup_errors"].append(f"{type(error).__name__}: {error}")
                record["cleanup_confirmed"] = False
            finally:
                job.close()
        record.update(finished_at=utc(), finished_monotonic=time.monotonic(),
                      elapsed_seconds=time.monotonic() - started, report=str(run_dir / "report.json"))
        if run_dir.exists():
            try:
                write_json(run_dir / "report.json", record)
            except (OSError, ValueError) as error:
                record["report_errors"].append(f"{type(error).__name__}: {error}")
    return record


def run_admitted(command, *, policy=None, wait=None, probe_timeout=None, sampler=None, **kwargs):
    """Compatibility entry point; former memory/slot arguments have no effect."""
    return run_command(command, **kwargs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, help="Directory for per-command logs")
    parser.add_argument("--run-timeout", type=float, default=3600)
    parser.add_argument("--cancel-file", type=Path)
    parser.add_argument("--cwd", type=Path)
    for name in ("wait", "probe-timeout", "min-free-mib", "reserve-mib", "max-commit-percent", "max-page-in", "max-page-out", "max-age"):
        parser.add_argument("--" + name, help=argparse.SUPPRESS)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    cancelled = False
    def stop(_signum, _frame):
        nonlocal cancelled
        cancelled = True
    handlers = {item: signal.signal(item, stop) for item in (signal.SIGINT, signal.SIGTERM)}
    try:
        result = run_command(command, state_dir=args.state_dir, cwd=args.cwd,
                             run_timeout=args.run_timeout,
                             cancel=lambda: cancelled or bool(args.cancel_file and args.cancel_file.exists()))
        print(json.dumps(result, allow_nan=False))
    finally:
        for item, handler in handlers.items():
            signal.signal(item, handler)
    if result["cleanup_errors"] or result["report_errors"]:
        return 125
    return {"completed": 0, "job_failed": 1, "refused": 2, "cancelled": 130, "timed_out": 124}.get(result["state"], 125)


if __name__ == "__main__":
    raise SystemExit(main())

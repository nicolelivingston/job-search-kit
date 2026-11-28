#!/usr/bin/env python3
"""One agent run at a time.

The scheduler starts every run whether or not the last one has ended, and
after the computer wakes from sleep it can start the missed runs together. A
full run that slept through most of the morning can then overlap the quick
runs after it: each reads the tracker before the others have written, and
each writes the same new posting, so one posting gets two or three open rows.

A run takes run.lock (in the data folder) before it does anything and
removes it when it ends. A second process that finds the lock held logs one
line and exits.

The lock can't block forever:
  * its process is gone (a crash, a restart): the lock is cleared and taken;
  * it is older than RUN_LOCK_MAX_HOURS (2): the run was asleep or is stuck,
    so the next run takes over. The old run checks the lock before every
    tracker write (job_search_agent._lock_lost) and stops when it has lost it.

The daily full run waits up to RUN_LOCK_FULL_WAIT seconds for a quick run to
end (a quick run takes about a minute) instead of losing the day's
maintenance; a quick run never waits. Dry runs take no lock: they write
nothing.
"""
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kit_settings import data_dir as _ks_data_dir  # noqa: E402  (agent state lives in the data folder)

LOCK_FILE = _ks_data_dir() / "run.lock"
MAX_HOURS = float(os.environ.get("RUN_LOCK_MAX_HOURS", "2"))
FULL_RUN_WAIT = float(os.environ.get("RUN_LOCK_FULL_WAIT", "300"))
WAIT_STEP = 5
IS_WINDOWS = sys.platform.startswith("win")


def _pid_alive(pid):
    """True when a process with this number is running. On Windows the check
    goes through OpenProcess, since os.kill there would end the process."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if IS_WINDOWS:
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return True
                return code.value == 259   # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except (OSError, AttributeError):
            return True   # unknown counts as running
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _is_agent(pid):
    """True when that process is the job agent (after a restart the number can
    belong to something else). Unknown counts as yes."""
    if IS_WINDOWS:
        return True
    try:
        out = subprocess.run(["ps", "-p", str(int(pid)), "-o", "command="],
                             capture_output=True, text=True, timeout=5)
    except (OSError, ValueError, subprocess.SubprocessError):
        return True
    if out.returncode != 0:
        return False
    return "job_search_agent" in out.stdout


def _read(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and "pid" in data else None
    except (OSError, ValueError):
        return None


def _age_hours(holder, now):
    try:
        return (now - datetime.fromisoformat(holder["started"])).total_seconds() / 3600
    except (KeyError, ValueError, TypeError):
        return None


def _describe(holder, now):
    kind = holder.get("kind") or "agent"
    started = str(holder.get("started", "?"))
    age = _age_hours(holder, now)
    ago = "" if age is None else f", {age * 60:.0f} min ago" if age < 1 else f", {age:.1f} hours ago"
    return f"{kind} run, pid {holder.get('pid')}, started {started[11:16] or started}{ago}"


def _try(kind, path, now, pid, alive):
    """One attempt. Returns (took it, the note for the log, the holder in the way)."""
    me = {"pid": pid, "kind": kind, "started": now.isoformat(timespec="seconds"), "host": socket.gethostname()}
    note = None
    for _ in range(3):
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            holder = _read(path)
            if holder is None:
                note = "stale run lock cleared (the lock file was unreadable)"
            elif holder.get("pid") == pid and holder.get("host") == me["host"]:
                note = None      # this process already holds it
            else:
                age = _age_hours(holder, now)
                same_host = holder.get("host") in (None, me["host"])
                running = alive(holder.get("pid")) if same_host else True
                if running and age is not None and 0 <= age <= MAX_HOURS:
                    return False, f"another run is still going ({_describe(holder, now)})", holder
                why = ("its process is gone" if not running else
                       f"it is {age:.1f} hours old, over the {MAX_HOURS:g}-hour limit, so that run was asleep or is stuck"
                       if age is not None else "its start time is unreadable")
                note = f"stale run lock cleared ({_describe(holder, now)}): {why}"
            try:
                os.unlink(str(path))
            except FileNotFoundError:
                pass
            except OSError as e:
                return False, f"could not clear the run lock ({e})", holder
            continue
        except OSError as e:
            return False, f"could not write the run lock ({e})", None
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(me, f)
        return True, note, None
    return False, "could not take the run lock (another run took it first)", _read(path)


def acquire(kind, lock_file=None, now=None, pid=None, alive=None, wait=0, sleep=None):
    """Take the lock for a `kind` ("full" or "quick") run. Returns (True, a
    note for the log or None) or (False, why not). `wait`: seconds a full run
    will wait for a quick run to end."""
    path = Path(lock_file) if lock_file else LOCK_FILE
    pid = os.getpid() if pid is None else pid
    alive = alive or (lambda p: _pid_alive(p) and _is_agent(p))
    sleep = sleep or time.sleep
    waited = 0
    while True:
        ok, msg, holder = _try(kind, path, now or datetime.now(), pid, alive)
        if ok or not holder or holder.get("kind") != "quick" or kind == "quick" or waited + WAIT_STEP > wait:
            if not ok and waited:
                msg = f"{msg}; waited {waited:.0f}s for it"
            return ok, msg
        sleep(WAIT_STEP)
        waited += WAIT_STEP


def mine(lock_file=None, pid=None):
    """True when the lock file names this process."""
    holder = _read(Path(lock_file) if lock_file else LOCK_FILE)
    return bool(holder) and holder.get("pid") == (os.getpid() if pid is None else pid) \
        and holder.get("host") in (None, socket.gethostname())


def release(lock_file=None, pid=None):
    """Remove the lock if this process holds it. Never raises."""
    path = Path(lock_file) if lock_file else LOCK_FILE
    if not mine(path, pid):
        return False
    try:
        os.unlink(str(path))
        return True
    except OSError:
        return False

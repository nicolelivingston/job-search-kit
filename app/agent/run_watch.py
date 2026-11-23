#!/usr/bin/env python3
"""Missed-run alert.

A computer that is off, asleep, or has lost its schedule can skip a whole
day of runs, and nothing says so: the invariants check runs after the daily
full run, so it can't catch a run that never starts. This check runs at the
start of every run instead. It counts the scheduled runs (the times in
settings/app.json "schedule") that went by since the last recorded run, and
when MISSED_RUNS_ALERT or more were missed it tells the user once for that
gap, and the digest names it.

It can only speak once the agent runs again; a real-time alert while the
computer is off needs something outside the computer.

    python3 app/agent/run_watch.py     # print the latest gap, send nothing
"""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kit_settings import data_dir as _ks_data_dir, setting as _S  # noqa: E402

STATE_FILE = _ks_data_dir() / "run_watch_state.json"
SLACK = timedelta(minutes=10)        # a run a few minutes late is not a miss


def slot_times():
    """The scheduled run times of day, as (hour, minute), from the schedule
    the kit installed (app/schedule.py)."""
    try:
        import schedule
        s = schedule.schedule()
        times = [s["full"]] + list(s.get("quick") or [])
        out = []
        for t in times:
            h, m = str(t).split(":")
            out.append((int(h), int(m)))
        return sorted(set(out))
    except Exception:   # noqa: BLE001  (an unreadable schedule means no check, never a broken run)
        return []


def missed_runs_alert(slots):
    """How many missed runs in a row raise the alert: the user's setting, or
    one day's worth of scheduled runs, so a computer asleep for an afternoon
    stays quiet."""
    n = _S("agent.MISSED_RUNS_ALERT", default=None)
    return int(n) if n else max(1, len(slots))


def scheduled_slots(start, end, slots):
    """Scheduled run times strictly after start (plus slack) and before end."""
    out = []
    day = start.date()
    while day <= end.date():
        for h, m in slots:
            t = datetime(day.year, day.month, day.day, h, m)
            if start + SLACK < t < end - SLACK:
                out.append(t)
        day += timedelta(days=1)
    return out


def latest_gap(run_times, now, slots):
    """(last_run, missed_slots) for the time since the newest recorded run, or
    None when there is no record or nothing was missed."""
    times = sorted(t for t in run_times if t <= now)
    if not times or not slots:
        return None
    last = times[-1]
    missed = scheduled_slots(last, now, slots)
    return (last, missed) if missed else None


def gap_message(last, missed, now):
    hours = (now - last).total_seconds() / 3600
    return (f"The job agent missed {len(missed)} scheduled runs: none ran between "
            f"{last:%a %b %d %I:%M %p} and {now:%a %b %d %I:%M %p} ({hours:.0f} hours). "
            "The computer was probably asleep or off. If it was on and awake, "
            "reinstall the schedule (python3 app/schedule.py install).")


def check(run_times, now, state_file=None, send=None, slots=None, alert_at=None):
    """The alert text when this gap is big enough, else None. Tells the user
    through send(subject, body) at most once per gap (keyed by the last run's
    time)."""
    slots = slot_times() if slots is None else slots
    alert_at = missed_runs_alert(slots) if alert_at is None else alert_at
    gap = latest_gap(run_times, now, slots)
    if not gap or len(gap[1]) < alert_at:
        return None
    last, missed = gap
    text = gap_message(last, missed, now)
    state_file = Path(state_file) if state_file else STATE_FILE
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    key = last.isoformat(timespec="minutes")
    if send and state.get("alerted_gap") != key:
        if send(f"Job agent: {len(missed)} scheduled runs missed", text + "\n"):
            try:
                state_file.write_text(json.dumps({"alerted_gap": key, "sent": now.isoformat(timespec="minutes")}),
                                      encoding="utf-8")
            except OSError:
                pass
    return text


def recorded_run_times(records):
    out = []
    for r in records:
        try:
            out.append(datetime.fromisoformat(r["ts"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


if __name__ == "__main__":
    import run_stats
    now = datetime.now()
    gap = latest_gap(recorded_run_times(run_stats.read_recent(7)), now, slot_times())
    print("No missed runs since the last one." if not gap else gap_message(gap[0], gap[1], now))

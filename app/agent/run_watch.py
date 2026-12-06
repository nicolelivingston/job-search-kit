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

A second check covers full runs that start and don't finish cleanly. A
computer that goes back to sleep partway through the daily full run can
stretch it over hours, and a run stretched past the lock's limit loses its
lock and stops writing, so the day's rescoring and stale close never happen
while the runs themselves keep going. check_full_runs speaks up once two days
have gone by with no full run that kept its lock and ended within an hour.

    python3 app/agent/run_watch.py     # print the latest gap and the full-run check, send nothing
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
FULL_RUN_GAP_HOURS = 48              # two days with no clean full run is an alert
FULL_RUN_MAX_SECONDS = 3600          # a clean full run kept its lock and ended within an hour


def _load_state(state_file):
    try:
        state = json.loads(Path(state_file).read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(state_file, **notes):
    """Add notes to the state file. The two alerts share it, so neither wipes the other's."""
    state = _load_state(state_file)
    state.update(notes)
    try:
        Path(state_file).write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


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
    key = last.isoformat(timespec="minutes")
    if send and _load_state(state_file).get("alerted_gap") != key:
        if send(f"Job agent: {len(missed)} scheduled runs missed", text + "\n"):
            _save_state(state_file, alerted_gap=key, sent=now.isoformat(timespec="minutes"))
    return text


# ---------------------------------------------------------------------------
# Full runs that start and don't finish cleanly
# ---------------------------------------------------------------------------

def _ended(record):
    try:
        return datetime.fromisoformat(record["ts"])
    except (KeyError, TypeError, ValueError):
        return None


def clean_full_run(record):
    """A full run that kept its lock and ended within an hour. A run that lost
    its lock says so in its stats line ("lock_lost"); older lines carry no
    flag, and their run time alone marks them."""
    try:
        seconds = float(record.get("seconds"))
    except (TypeError, ValueError):
        return False
    return (record.get("run") == "full" and not record.get("dry_run") and not record.get("lock_lost")
            and seconds <= FULL_RUN_MAX_SECONDS)


def full_run_gap(records, now):
    """None, or {"last", "hours", "since"} once FULL_RUN_GAP_HOURS have gone by
    with no clean full run. "last": when the last clean one ended (None when
    the record holds none). "since": the full runs after it, oldest first, as
    (ended, record). Quiet when no full run was tried and the agent ran on
    fewer than two later days: that is a computer that was off, which the
    missed-run alert covers."""
    runs = sorted(((t, r) for t, r in ((_ended(r), r) for r in records)
                   if t is not None and t <= now and not r.get("dry_run")), key=lambda x: x[0])
    if not runs:
        return None
    clean = [t for t, r in runs if clean_full_run(r)]
    last = clean[-1] if clean else None
    start = last or runs[0][0]
    hours = (now - start).total_seconds() / 3600
    if hours < FULL_RUN_GAP_HOURS:
        return None
    since = [(t, r) for t, r in runs if r.get("run") == "full" and (last is None or t > last)]
    later_days = {t.date() for t, r in runs if t.date() > start.date()}
    if not since and len(later_days) < 2:
        return None
    return {"last": last, "hours": hours, "since": since}


def _clock(t):
    return t.strftime("%I:%M %p").lstrip("0")


def full_run_message(gap, now, agent_path=None):
    """(the line for the digest and the log, the message body)."""
    days = int(gap["hours"] // 24)
    last = gap["last"]
    if last:
        line = (f"The full run has not finished cleanly in {days} days: the last one that kept its lock and ended "
                f"within an hour was {last:%a %b} {last.day} at {_clock(last)}.")
    else:
        line = (f"The full run has not finished cleanly in {days} days, which is as far back as the run record goes: "
                "none kept its lock and ended within an hour.")
    line += " Rescoring, closing stale rows, and the invariants check are behind."
    body = [line, ""]
    if gap["since"]:
        body.append("Full runs since then:")
        for ended, r in gap["since"]:
            try:
                seconds = float(r.get("seconds") or 0)
            except (TypeError, ValueError):
                seconds = 0.0
            started = ended - timedelta(seconds=seconds)
            body.append(f"- {started:%a %b} {started.day}, started {_clock(started)}, ran {round(seconds / 60)} minutes"
                        + (", lost its lock" if r.get("lock_lost") else ""))
        body += ["", "A run that takes hours means the computer went to sleep partway through it."]
    else:
        body.append("No full run is on record since then, though the other runs kept going.")
    body.append("The next scheduled run that gets through runs as the day's full run, so this clears once one "
                "finishes with the computer awake.")
    if agent_path:
        body += ["", "To run it now, with the computer awake, paste this in a terminal:", "", f'python3 "{agent_path}"']
    return line, "\n".join(body) + "\n"


def check_full_runs(records, now, state_file=None, send=None, agent_path=None):
    """The digest line when two days have gone by with no clean full run, else
    None. Tells the user through send(subject, body) once per stretch (keyed
    by the last clean run); the line stays in the digest until a clean run
    ends it."""
    gap = full_run_gap(records, now)
    if not gap:
        return None
    line, body = full_run_message(gap, now, agent_path)
    state_file = Path(state_file) if state_file else STATE_FILE
    key = gap["last"].isoformat(timespec="minutes") if gap["last"] else "none on record"
    if send and _load_state(state_file).get("full_run_alerted") != key:
        if send(f"Job agent: no clean full run in {int(gap['hours'] // 24)} days", body):
            _save_state(state_file, full_run_alerted=key, full_run_sent=now.isoformat(timespec="minutes"))
    return line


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
    recent = run_stats.read_recent(7)
    gap = latest_gap(recorded_run_times(recent), now, slot_times())
    print("No missed runs since the last one." if not gap else gap_message(gap[0], gap[1], now))
    slow = full_run_gap(recent, now)
    print("A full run has finished cleanly in the last two days." if not slow
          else full_run_message(slow, now, Path(__file__).resolve().parent / "job_search_agent.py")[1])

#!/usr/bin/env python3
"""Post-run invariants for the job search system (Oct 29, 2026).

The rules every run must leave true, checked against the Notion tracker and
the agent's own records, so the bugs the user finds by asking questions get
asked by a script first. Runs at the end of the 8am full run (called from
job_search_agent.main) and on demand:

    python3 Tooling/agent/invariants.py            # check and report
    python3 Tooling/agent/invariants.py --no-email # never email

Output: Tooling/agent/invariants_last.md (always), one email to the user only
when a FAIL is new since the last email (invariants_state.json remembers what
was already sent, so a standing failure nags once a day, not five times).
WARNs go in the file and the agent log, never in email.

Read-only against Notion. Never changes a row.
"""

import json
import re
import smtplib
import statistics
import sys
from datetime import date, datetime
from email.mime.text import MIMEText
from pathlib import Path
import sys as _ks_sys, os as _ks_os
_ks_sys.path.insert(0, _ks_os.path.dirname(_ks_os.path.dirname(_ks_os.path.abspath(__file__))))
from kit_settings import data_dir as _ks_data_dir  # agent state lives in the data folder

import requests

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import job_search_agent as jsa   # noqa: E402
import fit_scoring               # noqa: E402
import run_stats                 # noqa: E402
from ats_tools import request_with_retry, followed_companies, SCRAPER_PLATFORMS   # noqa: E402

LAST_FILE = _ks_data_dir() / "invariants_last.md"
TIER_SINCE_FILE = _ks_data_dir() / "tier_since.json"   # {row id: {"tier", "since"}} for open rows (check 6)
STATE_FILE = _ks_data_dir() / "invariants_state.json"
PENDING_FILE = _ks_data_dir() / "invariants_email_pending.json"   # a failure email that did not send, retried next run
LOG_FILE = _ks_data_dir() / "agent.log"

OPEN = set(jsa.OPEN_STATUSES)
TIER_C = fit_scoring.TIER_NAMES["C"]
TIER_A = fit_scoring.TIER_NAMES["A"]
import sys as _ks_sys, os as _ks_os
_ks_sys.path.insert(0, _ks_os.path.dirname(_ks_os.path.dirname(_ks_os.path.abspath(__file__))))
from kit_settings import setting as _S  # personal settings live in the settings folder, not the code

TRACKING_STARTS = _S("invariants.TRACKING_STARTS")   # version and cycle tracking starts on this date


# ---------------------------------------------------------------------------
# Notion reads (raw API, counted by run_stats like every other call)
# ---------------------------------------------------------------------------

def query(flt=None, database_id=None):
    """Every page matching `flt` in the Applications database (paginated)."""
    if not jsa.NOTION_TOKEN:
        return []
    url = f"https://api.notion.com/v1/databases/{database_id or jsa.NOTION_DATABASE_ID}/query"
    payload, rows = {"page_size": 100}, []
    if flt:
        payload["filter"] = flt
    while True:
        try:
            resp = request_with_retry(requests.post, url, headers=jsa.NOTION_HEADERS, json=payload, timeout=60)
        except requests.RequestException as e:
            print(f"[warn] invariants query failed: {e}", file=sys.stderr)
            return rows
        if resp.status_code >= 300:
            print(f"[warn] invariants query failed: {resp.status_code} {resp.text[:200]}", file=sys.stderr)
            return rows
        data = resp.json()
        rows.extend(data.get("results", []))
        if not data.get("has_more"):
            return rows
        payload["start_cursor"] = data["next_cursor"]


def row(page):
    """Flatten the properties this module reads."""
    p = page.get("properties", {})
    return {
        "id": page.get("id"),
        "company": jsa._rt(p, "Company").strip(),
        "role": jsa._title(p, "Role").strip(),
        "status": (p.get("Status", {}).get("status") or {}).get("name"),
        "verdict": jsa._sel(p, "Overall Verdict"),
        "tier": jsa._sel(p, "Research Tier"),
        "label": jsa._rt(p, "Label Reason"),
        "pay_basis": jsa._sel(p, "Pay Basis"),
        "breakdown": jsa._rt(p, "Score Breakdown"),
        "posted": jsa._date(p, "Posted Date"),
        "verified": jsa._date(p, "Last Verified"),
        "health": jsa._sel(p, "Posting Health"),
        "applied": jsa._date(p, "Date Applied"),
        "drafting_started": jsa._date(p, "Drafting Started"),
        "resume_versions": p.get("Resume Versions", {}).get("number"),
        "override": jsa._rt(p, "Override Reason"),
        "outcome": jsa._sel(p, "Outcome Type"),
        "score": p.get("Role Fit Score", {}).get("number"),
        "url": p.get("Job Posting", {}).get("url"),
        "created": (page.get("created_time") or "")[:10],
        "created_at": page.get("created_time") or "",
        "edited": (page.get("last_edited_time") or "")[:10],
        "edited_by": (page.get("last_edited_by") or {}).get("id"),
    }


def _name(r):
    return f"{r['company']}, {r['role']}"


# ---------------------------------------------------------------------------
# Checks. Each returns a list of (level, text). level is FAIL or WARN.
# ---------------------------------------------------------------------------

def agent_user_id():
    """The Notion integration's own user id, so a row the user closed by hand
    isn't read as the agent's close. None when unknown or not on Notion."""
    if jsa.TRACKER_MODE == "local" or not jsa.NOTION_TOKEN:
        return None
    try:
        resp = request_with_retry(requests.get, "https://api.notion.com/v1/users/me",
                                  headers=jsa.NOTION_HEADERS, timeout=30)
        return resp.json().get("id") if resp.status_code < 300 else None
    except (requests.RequestException, ValueError):
        return None


_SCREEN_DATE_RE = re.compile(r"Qualifications screened (\d{4}-\d{2}-\d{2})")
IN_FLIGHT_STATUSES = ("Applied", "Interviewing")


def update_tier_since(open_rows, today, path=None):
    """{row id: {"tier", "since"}} for today's open rows: the day each row
    took its current Research Tier, as far as these runs have seen. A row
    seen for the first time gets today. Closed rows drop out. Written back to
    `path` (TIER_SINCE_FILE). Never raises."""
    path = path or TIER_SINCE_FILE
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if not isinstance(old, dict):
        old = {}
    out = {}
    for r in open_rows:
        if not r.get("id"):
            continue
        prev = old.get(r["id"]) if isinstance(old.get(r["id"]), dict) else {}
        tier = r.get("tier") or ""
        out[r["id"]] = prev if prev.get("tier") == tier and prev.get("since") else \
            {"tier": tier, "since": today.isoformat()}
    try:
        path.write_text(json.dumps(out, indent=1, sort_keys=True), encoding="utf-8")
    except OSError:
        pass
    return out


def check_rows(open_rows, applied_rows, closed_today, today, fetched_keys=None, covered_boards=None,
               agent_id=None, tier_since=None):
    out = []
    F, W = "FAIL", "WARN"
    today_iso = today.isoformat()
    expiry_start = jsa.expiry_start(today) if jsa.EXPIRE_DAYS else None

    # 14. no refresh screen at a company with an application in flight (Status
    #     Applied or Interviewing) dated on or after the day the user applied
    #     there: a refresh that reads the user's open rows skips that company
    #     while the application is in flight.
    in_flight = {}
    for a in applied_rows:
        if a.get("status") in IN_FLIGHT_STATUSES and a.get("applied"):
            k = jsa.company_key(a.get("company"))
            in_flight[k] = min(in_flight.get(k, a["applied"]), a["applied"])
    for r in open_rows:
        since = in_flight.get(jsa.company_key(r.get("company")))
        if not since or r.get("status") in IN_FLIGHT_STATUSES:
            continue
        late = [d for d in _SCREEN_DATE_RE.findall(r.get("label") or "") if d >= since]
        if late:
            out.append((W, f"screened by the daily refresh on {max(late)} while {r['company']} has an "
                           f"application in flight (applied {since}): {_name(r)}"))

    # 1. one open row per company + title: one line per group, every row id in
    #    full, oldest row first (ids made the same week can share their first
    #    eight characters, so a shortened id didn't say which row to close)
    groups = {}
    for r in open_rows:
        groups.setdefault((jsa.company_key(r["company"]), jsa.norm_title(r["role"])), []).append(r)
    for rows in groups.values():
        if len(rows) > 1:
            rows = sorted(rows, key=lambda r: (r.get("created_at") or r.get("created") or "", r["id"] or ""))
            out.append((F, f"duplicate open rows ({len(rows)}): {_name(rows[0])}: "
                           + ", ".join(str(r["id"]) for r in rows) + " (oldest first)"))

    for r in open_rows:
        current = fit_scoring.RUBRIC_VERSION in (r["breakdown"] or "")
        # 2. hard-rule Poor fit and Passed rows leave the open views (a soft
        #    Poor fit, label "Poor fit (...)", stays open by design, v3.3)
        if r["verdict"] == "Passed" or (r["verdict"] == "Poor fit" and not jsa.SOFT_SKIP_LABEL.search(r["label"] or "")):
            out.append((F, f"{r['verdict']} row still open: {_name(r)} (Status {r['status']})"))
        # 3. v3.3: every scored open row has a verdict, and never a retired one
        if current and not r["verdict"]:
            out.append((F, f"open row with no verdict: {_name(r)}"))
        if current and r["verdict"] in fit_scoring.RETIRED_VERDICTS:
            out.append((F, f"retired verdict {r['verdict']!r} on a rescored row: {_name(r)}"))
        # 4. Strong fit is Tier A only, unless age took the score under 70
        #    (fit scoring v4.4: the tier follows the final score and the label
        #    stays; the breakdown of such a row carries "- stale N after caps")
        if r["verdict"] == "Strong fit" and r["tier"] != TIER_A and "- stale " not in (r["breakdown"] or ""):
            out.append((F, f"Strong fit on a {r['tier'] or 'no-tier'} row with no age deduction: {_name(r)}"))
        # 4b. a Poor fit row reads MIN_CAP_TWO or lower at Tier C. The full run
        #     sets such a row (jsa.cap_poor_fit_rows), so this fires only when
        #     that pass did not reach it.
        if r["verdict"] == "Poor fit":
            too_high = r["score"] is not None and r["score"] > fit_scoring.MIN_CAP_TWO / 10
            if too_high or (r["tier"] and r["tier"] != TIER_C):
                reads = (f"{r['score']}/10" if r["score"] is not None else "no score") + \
                    (f" at Tier {r['tier'][:1]}" if r["tier"] else "")
                out.append((W, f"Poor fit but {reads}: {_name(r)} (a Poor fit row reads "
                               f"{fit_scoring.MIN_CAP_TWO / 10} or lower at Tier C; the full run sets it)"))
        # 5. v2.7: no posted pay means the lowest tier (Applying rows are raised to A on purpose).
        #    A blank Pay Basis reads the same as "Not posted": above Tier C it
        #    fails; on a Tier C row the tier is already right, so it is a WARN.
        no_pay_basis = not r["pay_basis"]
        if ((no_pay_basis or r["pay_basis"] == "Not posted") and r["tier"] and r["tier"] != TIER_C
                and r["verdict"] != "Applying" and fit_scoring.RUBRIC_VERSION in (r["breakdown"] or "")
                and "Tier raised to A" not in (r["breakdown"] or "")):
            out.append((F, (f"Pay Basis is blank on a {r['tier']} row (set Base or Not posted): {_name(r)}"
                            if no_pay_basis else f"no posted pay but {r['tier']}: {_name(r)}")))
        elif no_pay_basis and current:
            out.append((W, f"Pay Basis is blank (set Base or Not posted): {_name(r)}"))
        # 6. research spend on Tier C. A screen's text is kept on purpose when
        #    a rescore drops the row to C, so only a screen dated on or after
        #    the day the row went to C is spend. No tier date, no flag.
        if r["tier"] == TIER_C and "Qualifications screened" in (r["label"] or ""):
            went_c = ((tier_since or {}).get(r.get("id")) or {}).get("since")
            screens = _SCREEN_DATE_RE.findall(r["label"] or "")
            if went_c and screens and max(screens) >= went_c:
                out.append((W, f"Tier C row screened by the daily refresh on {max(screens)}, after it went to "
                               f"Tier C on {went_c} (spend on a C): {_name(r)}"))
        # 7. Posted Date filled once the row is 2 days old
        if not r["posted"] and r["created"] and jsa._days_since(r["created"], today) >= 2:
            out.append((W, f"no Posted Date after {jsa._days_since(r['created'], today)} days: {_name(r)}"))
        # 8. Applying hygiene
        if r["verdict"] == "Applying":
            if r["score"] is not None and r["score"] < 7 and not r["override"]:
                out.append((W, f"Applying under 7 with no Override Reason: {_name(r)} ({r['score']}/10)"))
            if r["created"] and jsa._days_since(r["created"], today) > 14 and not r["applied"]:
                out.append((W, f"Applying older than 14 days, not applied: {_name(r)}"))
        # 13. with agent.EXPIRE_DAYS on, an undecided row past its expiry
        #     should be Closed (the run does it). A day's slack, since this
        #     check runs after the run that closes rows due today.
        if (expiry_start and r["status"] == "Interested" and r["verdict"] not in fit_scoring.HUMAN_VERDICTS
                and not (r["label"] and not jsa.MACHINE_LABEL.search(r["label"]))):
            due = jsa.expiry_date({"created_time": r.get("created_at") or r.get("created") or ""}, expiry_start)
            if due and (today - due).days >= 1:
                out.append((W, f"past its {jsa.EXPIRE_DAYS}-day expiry and still open (due {due.isoformat()}): {_name(r)}"))
        # 9. a fetched-board posting not seen for 7+ days should have closed
        if covered_boards and r["url"]:
            scope = jsa._board_scope(r["url"])
            # only boards the stale closer judges: a job site read by feed and
            # LinkedIn drop older postings while the job is open (jsa.closer_judges)
            if scope in covered_boards and jsa.closer_judges(scope) and r["verified"] \
                    and jsa._days_since(r["verified"], today) >= 7:
                out.append((W, f"on a fetched board but not verified in {jsa._days_since(r['verified'], today)} days: {_name(r)}"))
        # 10. a live posting must not be stamped as verified without being in today's fetch
        if fetched_keys is not None and r["verified"] == today_iso and r["url"]:
            k = jsa.posting_key(r["url"])
            scope = jsa._board_scope(r["url"])
            # Nov 13, 2026: an Unlisted row is verified by asking its board about
            # that one posting, so it is expected to be absent from the fetch.
            if k and scope in (covered_boards or set()) and k not in fetched_keys \
                    and r.get("health") != "Unlisted":
                out.append((F, f"stamped Last Verified today but absent from today's fetch: {_name(r)}"))

    # 11. the agent must never close a posting that is in today's fetch (Oct 27-28 bug class)
    if fetched_keys is not None:
        for r in closed_today:
            if r["verdict"] in ("Poor fit", "Passed") or r["outcome"]:
                continue
            # a row that expired (no decision in agent.EXPIRE_DAYS) is closed
            # while its posting is still live, on purpose
            if jsa.EXPIRED_LABEL.search(r["label"] or ""):
                continue
            # only a close the agent made is this bug, not one the user made by hand
            if agent_id and r.get("edited_by") and r["edited_by"] != agent_id:
                continue
            k = jsa.posting_key(r["url"]) if r["url"] else None
            if k and k in fetched_keys:
                out.append((F, f"closed today while still live on its board: {_name(r)}"))

    # 12. cycle-time fields on recent sends
    for r in applied_rows:
        if r["applied"] and r["applied"] >= TRACKING_STARTS.isoformat():
            if not r["drafting_started"]:
                out.append((W, f"sent without Drafting Started: {_name(r)} (applied {r['applied']})"))
            if r["resume_versions"] is None:
                out.append((W, f"sent without Resume Versions: {_name(r)} (applied {r['applied']})"))
    return out


# ---------------------------------------------------------------------------
# Board health
# ---------------------------------------------------------------------------
# A company can move its jobs to another job site. The old board keeps
# answering, with no postings, so nothing fails and the kit reads an empty
# board for weeks. The check in check_runs for a board that went to zero since
# the previous run fires once, on the day, and never again. board_health reads
# every run in agent.log and reports a board that stays dark.
BOARD_DARK_DAYS = int(_S("invariants.BOARD_DARK_DAYS", default=3))     # no postings for this many days...
BOARD_DARK_MIN = int(_S("invariants.BOARD_DARK_MIN", default=5))       # ...on a board that once listed at least this many: FAIL (a small board can just be empty)
BOARD_NEVER_DAYS = int(_S("invariants.BOARD_NEVER_DAYS", default=7))
BOARD_SMALL_DARK_DAYS = int(_S("invariants.BOARD_SMALL_DARK_DAYS", default=14))   # a board that listed fewer than BOARD_DARK_MIN, dark this long: WARN   # never a posting in this many days of runs: WARN (a wrong address, or a board to check by hand)
ZERO_OK_DAYS = int(_S("invariants.ZERO_OK_DAYS", default=30))          # how long a hand check stands ("zero_ok": "YYYY-MM-DD" on the board's entry)

_RUN_HEADER_RE = re.compile(r"^=== (?:Quick run|Run) started (\d{4}-\d{2}-\d{2})T", re.M)
_BOARD_COUNT_RE = re.compile(r"^  ([^:\n\[]+): (\d+) postings$", re.M)
_BOARD_FAIL_RE = re.compile(r"^\s*\[warn\] ([^:\n]+?) failed: ", re.M)
_BOARD_NOT_FOUND_RE = re.compile(r"^\s*\[warn\] ([^:\n]+?) failed: (?:404|410) Client Error", re.M)


def boards_not_found_today(log_text, today):
    """Names of boards that answered 404 or 410 in a run started today."""
    names = set()
    headers = list(_RUN_HEADER_RE.finditer(log_text))
    for i, h in enumerate(headers):
        if h.group(1) != today.isoformat():
            continue
        end = headers[i + 1].start() if i + 1 < len(headers) else len(log_text)
        names.update(n.strip() for n in _BOARD_NOT_FOUND_RE.findall(log_text[h.end():end]))
    return names


def board_timelines(log_text, names):
    """{board name: [(day, postings, or None for a failed fetch), ...]} in log
    order, one entry per run that fetched the board. Lines written before the
    first run header count as one run dated the first header's day and carrying
    the most postings the board showed in them, so a board's early postings
    are not forgotten."""
    names = set(names)
    headers = list(_RUN_HEADER_RE.finditer(log_text))
    blocks = []
    if headers:
        try:
            blocks.append((date.fromisoformat(headers[0].group(1)), log_text[:headers[0].start()], True))
        except ValueError:
            pass
    for i, h in enumerate(headers):
        try:
            day = date.fromisoformat(h.group(1))
        except ValueError:
            continue
        end = headers[i + 1].start() if i + 1 < len(headers) else len(log_text)
        blocks.append((day, log_text[h.end():end], False))
    out = {}
    for day, block, many_runs in blocks:
        seen = {}
        for m in _BOARD_FAIL_RE.finditer(block):
            n = m.group(1).strip()
            if n in names:
                seen[n] = None
        for m in _BOARD_COUNT_RE.finditer(block):
            n = m.group(1).strip()
            if n in names:
                count = int(m.group(2))
                seen[n] = max(count, seen.get(n) or 0) if many_runs else count
        for n, state in seen.items():
            out.setdefault(n, []).append((day, state))
    return out


def board_health(log_text, today, boards):
    """Findings for boards that have stayed dark. `boards` is the list the
    daily check reads (ats_tools.followed_companies()): dicts with "name" and,
    once a board has been checked by hand and really is empty, "zero_ok":
    "YYYY-MM-DD" (in settings/companies.json)."""
    F, W = "FAIL", "WARN"
    out = []
    timelines = board_timelines(log_text, [b["name"] for b in boards])
    not_found = boards_not_found_today(log_text, today)
    for b in boards:
        name = b["name"]
        obs = timelines.get(name)
        if not obs:
            continue
        last_day, last_state = obs[-1]
        if (today - last_day).days > 2:       # not fetched lately (off the list)
            continue
        if last_state:                         # listing postings now
            continue
        ok = b.get("zero_ok")
        if b.get("platform") in SCRAPER_PLATFORMS:
            ok = None   # a page scraper's 0 proves nothing, so no hand check quiets it
        if ok:
            try:
                if (today - date.fromisoformat(str(ok))).days < ZERO_OK_DAYS:
                    continue
            except ValueError:
                pass
        positives = [(d, s) for d, s in obs if s]
        answered = [d for d, s in obs if s is not None]
        first_day = obs[0][0]
        recent = [s for d, s in obs if (today - d).days < BOARD_DARK_DAYS]
        last_answer = answered[-1] if answered else first_day
        if recent and all(s is None for s in recent) and (today - last_answer).days >= BOARD_DARK_DAYS:
            out.append((F, f"board has failed on every run for {(today - last_answer).days} days: {name}"))
            continue
        # A board that was listing postings and answers 404 or 410 on every
        # run today has most likely closed or moved, so say so the same day
        # instead of waiting for the FAIL above. A timeout or a server error
        # is a hiccup and still waits for that FAIL.
        todays = [s for d, s in obs if d == today]
        if positives and todays and all(s is None for s in todays) and name in not_found:
            last_pos, last_count = positives[-1]
            out.append((W, f"board answered \"not found\" (404 or 410) on every run today (it listed {last_count} "
                           f"postings on {last_pos.isoformat()}); it has likely closed or moved, so check the "
                           f"company's careers page: {name}"))
            continue
        if positives:
            last_pos = positives[-1][0]
            top = max(s for _, s in positives)
            dark = (today - last_pos).days
            if top >= BOARD_DARK_MIN and dark >= BOARD_DARK_DAYS:
                out.append((F, f"board has shown no postings for {dark} days (it listed up to {top}, last on "
                               f"{last_pos.isoformat()}); it has likely moved to another job site: {name}"))
            elif top < BOARD_DARK_MIN and dark >= BOARD_SMALL_DARK_DAYS:
                # a small board can just be empty, so this is a WARN and never a notification
                out.append((W, f"small board has shown no postings for {dark} days (it listed up to {top}, last on "
                               f"{last_pos.isoformat()}): {name} (check the company's careers page; if the board "
                               f"really is empty, add \"zero_ok\" with the date to its entry)"))
            continue
        if (today - first_day).days >= BOARD_NEVER_DAYS:
            out.append((W, f"board has never returned a posting in {(today - first_day).days} days of runs: {name} "
                           f"(check the company's careers page; if the board really is empty, add \"zero_ok\" with the date to its entry)"))
    return out


DARK_BOARD_RE = re.compile(r"^board has (?:shown no postings|failed on every run) for (\d+) days.*: (.+)$")


def notify_dark_boards(findings, state_file=None, notify=None):
    """Tell the user, once per board, that a company's job board has gone
    quiet (a desktop notification and a banner on the tracker page), since
    most users never open the report file. A board that recovers and goes
    dark again is announced again. Returns the names announced."""
    state_file = state_file or STATE_FILE
    try:
        state = json.loads(state_file.read_text())
    except (OSError, json.JSONDecodeError):
        state = {}
    dark = {}
    for level, msg in findings:
        m = DARK_BOARD_RE.match(msg) if level == "FAIL" else None
        if m:
            dark[m.group(2).strip()] = int(m.group(1))
    told = set(state.get("dark_boards") or [])
    new = [n for n in dark if n not in told]
    for name in new:
        (notify or jsa.notify)("A company's job board has gone quiet",
                               f"{name}'s job board has shown no openings for {dark[name]} days. The company may have "
                               f"moved its jobs to another site. Open its careers page, then add it again on the Companies page.")
    if new or told - set(dark):
        state["dark_boards"] = sorted(dark)
        try:
            state_file.write_text(json.dumps(state, indent=1))
        except OSError:
            pass
    return new


def check_runs(today, stats_today=None):
    """Run-level health from run_stats.jsonl and agent.log."""
    out = []
    F, W = "FAIL", "WARN"
    recent = run_stats.read_recent(days=7)
    fulls = [r for r in recent if r.get("run") == "full" and not r.get("dry_run")]
    if stats_today is None and fulls:
        stats_today = fulls[-1]
    if stats_today:
        for v in stats_today.get("violations", []):
            out.append((F, f"run violation: {v}"))
        prior = [r for r in fulls if r is not stats_today and r.get("fetched")]
        if prior and stats_today.get("fetched") is not None:
            med = statistics.median(r["fetched"] for r in prior)
            if med and stats_today["fetched"] < 0.6 * med:
                out.append((F, f"fetched {stats_today['fetched']} postings, under 60% of the 7-day median {int(med)}"))
            calls = lambda r: sum(v for k, v in r.get("calls", {}).items() if k.startswith("notion:"))  # noqa: E731
            med_calls = statistics.median(calls(r) for r in prior)
            if med_calls and calls(stats_today) > 2 * med_calls:
                out.append((W, f"Notion calls {calls(stats_today)} today, over twice the 7-day median {int(med_calls)}"))
    # boards that went to zero since the previous full run
    try:
        text = LOG_FILE.read_text(errors="replace")
    except OSError:
        text = ""
    blocks = re.split(r"^=== Run started ", text, flags=re.M)[1:]
    if len(blocks) >= 2:
        def counts(block):
            return {m.group(1).strip(): int(m.group(2)) for m in re.finditer(r"^  (?:feed )?([^:\n]+): (\d+) postings$", block, re.M)}
        prev, cur = counts(blocks[-2]), counts(blocks[-1])
        for name, n in cur.items():
            if n == 0 and prev.get(name, 0) > 0:
                out.append((W, f"board returned 0 postings (was {prev[name]} last run): {name}"))
    # ...and boards that have stayed dark, which the check above reports only once
    out += board_health(text, today, followed_companies())
    return out


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def write_report(findings, today, context=""):
    fails = [t for lv, t in findings if lv == "FAIL"]
    warns = [t for lv, t in findings if lv == "WARN"]
    lines = [f"# Invariants, {today.isoformat()} {datetime.now().strftime('%H:%M')}", ""]
    if context:
        lines += [context, ""]
    lines.append(f"{len(fails)} FAIL, {len(warns)} WARN")
    if fails:
        lines += ["", "## FAIL"] + [f"- {t}" for t in fails]
    if warns:
        lines += ["", "## WARN"] + [f"- {t}" for t in warns]
    if not findings:
        lines += ["", "All invariants hold."]
    body = "\n".join(lines) + "\n"
    try:
        LAST_FILE.write_text(body)
    except OSError:
        pass
    return body


def _send_failure_email(fails, note=""):
    """One email to the user's own inbox. Returns None when sent, else the error text."""
    body = (note + f"{len(fails)} invariant failure(s) after today's job agent run.\n\n"
            + "\n".join(f"- {f}" for f in fails)
            + "\n\nFull report: invariants_last.md in your data folder\n")
    msg = MIMEText(body)
    msg["Subject"] = f"Job agent invariants: {len(fails)} failure(s)"
    msg["From"] = jsa.GMAIL_ADDRESS
    msg["To"] = jsa.GMAIL_ADDRESS
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
            server.login(jsa.GMAIL_ADDRESS, jsa.GMAIL_APP_PASSWORD)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        return str(e) or e.__class__.__name__
    return None


def _clear_pending():
    try:
        PENDING_FILE.unlink()
    except OSError:
        pass


def _mark_sent(day, fails):
    try:
        state = json.loads(STATE_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        state = {}
    try:
        state.update({"sent_on": day, "fails": fails})   # keeps the other notes in the file (dark boards announced)
        STATE_FILE.write_text(json.dumps(state, indent=1))
    except OSError:
        pass


def email_if_new(fails, today, no_email=False):
    """Email the FAIL list when it holds anything not emailed in the last day.
    An email that fails to send is kept in PENDING_FILE (the finished lines
    only) and retried by the next run (retry_pending_email), so a dropped
    connection doesn't hold a failure back a whole day."""
    if not fails or no_email:
        return False
    try:
        state = json.loads(STATE_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        state = {}
    sent_on = state.get("sent_on")
    sent_set = set(state.get("fails", []))
    new = [f for f in fails if f not in sent_set]
    if sent_on == today.isoformat() and not new:
        return False
    if not (jsa.GMAIL_ADDRESS and jsa.GMAIL_APP_PASSWORD):
        print("[warn] invariants: GMAIL not configured, failure email skipped.", file=sys.stderr)
        return False
    error = _send_failure_email(fails)
    if error:
        print(f"[warn] invariants email failed: {error}; will retry next run", file=sys.stderr)
        try:
            PENDING_FILE.write_text(json.dumps({"day": today.isoformat(), "fails": fails, "error": error,
                                                "failed_at": datetime.now().isoformat(timespec="minutes")}, indent=1))
        except OSError as e:
            print(f"[warn] could not save the pending invariants email: {e}", file=sys.stderr)
        return False
    _clear_pending()
    _mark_sent(today.isoformat(), fails)
    return True


def retry_pending_email():
    """Send an invariants email that failed on an earlier run. Called at the
    start of every run, quick runs included. True when it went out. Never raises."""
    try:
        pending = json.loads(PENDING_FILE.read_text())
        fails, day = list(pending["fails"]), str(pending["day"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if not fails or not (jsa.GMAIL_ADDRESS and jsa.GMAIL_APP_PASSWORD):
        return False
    note = (f"Delayed: this is the invariants email from {day} ({pending.get('failed_at', 'time unknown')}). "
            f"It did not send then ({pending.get('error', 'no reason recorded')}), so this run sent it.\n\n")
    error = _send_failure_email(fails, note)
    if error:
        print(f"[warn] invariants email retry failed: {error}; will retry next run", file=sys.stderr)
        return False
    _clear_pending()
    _mark_sent(day, fails)
    print(f"Invariants email from {day} sent on retry ({len(fails)} failure(s)).")
    return True


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

def gather(today):
    open_rows = [row(p) for p in query({"or": [{"property": "Status", "status": {"equals": s}} for s in jsa.OPEN_STATUSES]})]
    applied_rows = [row(p) for p in query({"property": "Date Applied", "date": {"on_or_after": TRACKING_STARTS.isoformat()}})]
    closed_today = [row(p) for p in query({"and": [
        {"property": "Status", "status": {"equals": "Closed"}},
        {"timestamp": "last_edited_time", "last_edited_time": {"on_or_after": today.isoformat()}}]})]
    return open_rows, applied_rows, closed_today


def run(today=None, all_jobs=None, no_email=False, stats_today=None):
    today = today or date.today()
    open_rows, applied_rows, closed_today = gather(today)
    fetched_keys = covered = None
    if all_jobs is not None:
        urls = [j.get("url") for j in all_jobs if j.get("url")]
        fetched_keys = {jsa.posting_key(u) for u in urls} - {None}
        covered = {jsa._board_scope(u) for u in urls} - {None}
    tier_since = update_tier_since(open_rows, today)
    findings = check_rows(open_rows, applied_rows, closed_today, today, fetched_keys, covered,
                          agent_id=agent_user_id() if closed_today else None, tier_since=tier_since)
    findings += check_runs(today, stats_today)
    context = (f"{len(open_rows)} open rows, {len(applied_rows)} sent since {TRACKING_STARTS}, "
               f"{len(closed_today)} closed today" + ("" if all_jobs is None else f", {len(all_jobs)} postings fetched"))
    report = write_report(findings, today, context)
    fails = [t for lv, t in findings if lv == "FAIL"]
    if not no_email and not run_stats.DRY_RUN:
        try:
            notify_dark_boards(findings)
        except Exception as e:   # noqa: BLE001  (a notice never breaks the checks)
            print(f"[warn] invariants: dark-board notice failed: {e}", file=sys.stderr)
    emailed = email_if_new(fails, today, no_email)
    print(f"Invariants: {len(fails)} FAIL, {len(findings) - len(fails)} WARN"
          + (" (emailed)" if emailed else "") + "; see invariants_last.md")
    return findings, report


def run_after_agent(today, all_jobs):
    return run(today, all_jobs=all_jobs, stats_today=None)


if __name__ == "__main__":
    _, rep = run(no_email="--no-email" in sys.argv[1:])
    print(rep)

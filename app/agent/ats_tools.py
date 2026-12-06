#!/usr/bin/env python3
"""
ATS Detector + Generic Fetchers  (v2 -- with JS-rendered page fallback)
-----------------------------------------------------------------------
CHANGE IN v2: the original detector only scanned static HTML, which missed
JavaScript-rendered career pages (some companies load their job
board client-side, so the ATS link isn't in the initial page source).

detect_ats() now has two stages:
  Stage 1 -- scan the page HTML for known ATS URL patterns (fast, exact)
  Stage 2 -- if stage 1 finds nothing, guess likely company slugs from the
             domain name and probe the Greenhouse/Lever/Ashby/SmartRecruiters
             public APIs directly. A slug that returns real job postings is a
             match.

This catches most JS-rendered sites. It still won't catch companies on a
truly custom portal (e.g. Example Clearing, which self-hosts a Laravel careers
app) -- those genuinely need page-scraping and are flagged as such.

IMPORTANT: a slug probe can occasionally return the WRONG company -- the
generic slug "apex" returns a dental-office job board, not Example Clearing.
Always eyeball the first few job titles to confirm it's really the company
you meant before adding it to CONFIRMED_COMPANIES.

USAGE:
    python3 ats_tools.py detect "https://www.example.com/careers"
    python3 ats_tools.py greenhouse example-slug
    python3 ats_tools.py lever example-slug
    python3 ats_tools.py ashby example-slug
    python3 ats_tools.py smartrecruiters ExampleSlug
    python3 ats_tools.py all          # pull from every followed company
"""

import hashlib
import html
import json
import os
import re
from datetime import datetime
import sys
import time
from urllib.parse import urlparse

import requests

import run_stats


def _host(url):
    """Hostname of url, lowercased, or "" (a substring test would match a query string too)."""
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""

import sys as _ua_sys, os as _ua_os
_ua_sys.path.insert(0, _ua_os.path.dirname(_ua_os.path.dirname(_ua_os.path.abspath(__file__))))
from kit_settings import user_agent as _ks_ua
HEADERS = {"User-Agent": _ks_ua()}


# v4.0 (Nov 7, 2026): every source is fetched on its own daemon thread, at most
# FETCH_WORKERS at a time, and a source that hasn't answered within
# FETCH_SOURCE_BUDGET seconds is abandoned (its thread dies with the process).
# Before this, 80 sources were fetched one after another with 60-second
# timeouts and three attempts each, so a laptop that lost Wi-Fi mid-run spent
# up to three minutes per source: quick runs of 2,100 to 7,600 seconds on
# Nov 5, 2026, and alerts hours late.
FETCH_WORKERS = int(os.environ.get("FETCH_WORKERS", "8"))
FETCH_SOURCE_BUDGET = float(os.environ.get("FETCH_SOURCE_BUDGET", "90"))
FETCH_ATTEMPTS = int(os.environ.get("FETCH_ATTEMPTS", "2"))
FETCH_TIMEOUT = float(os.environ.get("FETCH_TIMEOUT", "30"))


# The budget for one top-level source (all company boards, all feeds,
# Remotive, RemoteOK, LinkedIn alerts) and so for the whole fetch stage,
# since the sources run side by side. The company boards stop themselves
# FETCH_STAGE_SLACK seconds earlier and hand back what they have, so a few
# hanging boards can't cost the run every board.
FETCH_STAGE_BUDGET = float(os.environ.get("FETCH_STAGE_BUDGET", "600"))
FETCH_STAGE_SLACK = 30


def run_concurrently(named_fns, workers=None, budget=None, label="source", total=None):
    """Run [(name, fn)] on daemon threads, at most `workers` at a time, and
    return {name: (result or None, seconds, error or None)} in input order.
    A fn still running `budget` seconds after it started is reported as a
    timeout and left to die with the process; its result is dropped and its
    worker slot goes to the next source. `total`, when given, is the budget
    for the whole call: whatever is unfinished then is reported the same way.
    Exceptions are caught and reported, never raised.

    The budget used to be one deadline for the whole batch (`budget` times
    the number of batches), so one hanging board could hold a run for twenty
    minutes while the log said "abandoned after 90s", and as many hanging
    boards as workers would have lost every board queued behind them. The
    clock is time.monotonic, which doesn't count time asleep on most
    systems, so a run that sleeps mid-fetch picks up where it was."""
    import threading
    workers = workers or FETCH_WORKERS
    budget = budget if budget is not None else FETCH_SOURCE_BUDGET
    clock = time.monotonic
    names = [name for name, _fn in named_fns]
    out, started = {}, {}
    lock = threading.Lock()
    slots = threading.Semaphore(workers)
    wake = threading.Event()

    def runner(name, fn):
        slots.acquire()
        with lock:
            if name in out:              # given up on while it waited for a slot
                slots.release()
                return
            started[name] = clock()
        try:
            res, err = fn(), None
        except Exception as e:   # noqa: BLE001
            res, err = None, e
        with lock:
            if name in out:              # abandoned mid-flight; its slot was already handed on
                return
            out[name] = (res, round(clock() - started[name], 1), err)
        slots.release()
        wake.set()

    for name, fn in named_fns:
        threading.Thread(target=runner, args=(name, fn), daemon=True, name=f"fetch:{name}").start()
    t0 = clock()
    while True:
        with lock:
            now = clock()
            out_of_time = total is not None and now - t0 >= total
            for name in names:
                if name in out:
                    continue
                if name in started and now - started[name] >= budget:
                    out[name] = (None, round(now - started[name], 1),
                                 TimeoutError(f"{label} still running after {budget:.0f}s; abandoned"))
                    slots.release()
                elif out_of_time and name in started:
                    out[name] = (None, round(now - started[name], 1),
                                 TimeoutError(f"{label} still running when the {total:.0f}s stage budget ran out; abandoned"))
                    slots.release()
                elif out_of_time:
                    out[name] = (None, 0.0, TimeoutError(f"{label} not started within the {total:.0f}s stage budget; skipped"))
            if len(out) >= len(set(names)):
                break
        wake.wait(0.05)
        wake.clear()
    return {name: out[name] for name in names}


def request_with_retry(request_fn, url, attempts=3, **kwargs):
    """Call request_fn(url, **kwargs) -- e.g. requests.get/post/patch -- retrying
    up to `attempts` times with exponential backoff (1s, 2s, 4s, ...) on
    network-level failures (timeouts, connection errors). Does not retry on
    HTTP error status codes; callers still handle those via raise_for_status()
    or their own status check."""
    method = getattr(request_fn, "__name__", "get").lower()
    run_stats.STATS.note(method, url, kwargs)
    notion = _host(url) == "api.notion.com"
    if run_stats.DRY_RUN and notion and method in ("post", "patch") \
            and not url.rstrip("/").endswith("/query"):
        # Dry run: Notion reads still happen, writes are recorded, not sent.
        return run_stats.STATS.dry_response(method, url, kwargs)
    if notion:
        local = sys.modules.get("local_tracker")
        if local is not None and local._DATA is not None:
            # Built-in tracker (kit default): answered from local files, no network.
            return local.handle(method, url, kwargs)
    for attempt in range(attempts):
        try:
            return request_fn(url, **kwargs)
        except requests.RequestException as e:
            if attempt == attempts - 1:
                raise
            wait = 2 ** attempt
            print(f"[warn] request to {url} failed ({e}); retrying in {wait}s "
                  f"(attempt {attempt + 1}/{attempts})...", file=sys.stderr)
            time.sleep(wait)


# ---------------------------------------------------------------------------
# CONFIRMED TARGET COMPANIES
# Verified working. Add new ones as you confirm them.
# ---------------------------------------------------------------------------

# "notion_page_id" points at the company's row in the Notion "Companies"
# database -- used to set the "Company Profile" relation on each posting we
# write. None means no Companies page exists for that company yet.
import sys as _ks_sys, os as _ks_os
_ks_sys.path.insert(0, _ks_os.path.dirname(_ks_os.path.dirname(_ks_os.path.abspath(__file__))))
from kit_settings import setting as _S  # personal settings live in the settings folder, not the code

CONFIRMED_COMPANIES = _S("ats_tools.CONFIRMED_COMPANIES")

# Some careers sites have no third-party ATS (a fully custom portal) or block
# automated requests with a bot challenge (Cloudflare, AWS WAF). Those can't be
# probed automatically; list them in CUSTOM_SITE_COMPANIES and check them by
# hand. A slug match on a shared ATS can also be the wrong company (an ATS's
# own test board, or another company with the same name), so verify sample
# titles before trusting one.

# Confirmed to have NO third-party ATS -- don't waste time re-probing these.
CUSTOM_SITE_COMPANIES = _S("ats_tools.CUSTOM_SITE_COMPANIES")

# Companies the user follows closely (setup, or the Companies page): any new
# posting there that passes the user's filters is called out, whatever its fit.
WATCHED_COMPANIES = _S("ats_tools.WATCHED_COMPANIES", default=[]) or []

# Boards the daily check found on its own (company_follow.py). They live in the
# data folder, not the settings folder: the user's settings stay the user's
# own answers, and the kit never writes to them during a run.
from kit_settings import data_dir as _ks_data_dir
FOUND_BOARDS_FILE = _ks_data_dir() / "found_boards.json"


def load_found_boards():
    """{"boards": [...], "queue": [...]} from the data folder; empty when the
    file is missing or unreadable (a damaged file never stops a run)."""
    try:
        data = json.loads(FOUND_BOARDS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data["boards"] = [b for b in data.get("boards") or [] if isinstance(b, dict) and b.get("name") and b.get("platform")]
    data["queue"] = [q for q in data.get("queue") or [] if isinstance(q, dict)]
    return data


def followed_companies():
    """Every board the daily check reads: the user's own picks first, then the
    boards the kit found that are still on. A found board never shadows one of
    the user's picks (same board, or same company name)."""
    out = list(CONFIRMED_COMPANIES)
    boards = {(c.get("platform"), json.dumps(c.get("slug"), sort_keys=True).lower()) for c in out}
    names = {(c.get("name") or "").strip().lower() for c in out}
    for b in load_found_boards()["boards"]:
        key = (b.get("platform"), json.dumps(b.get("slug"), sort_keys=True).lower())
        name = (b.get("name") or "").strip().lower()
        if (b.get("status", "on") != "on" or b.get("platform") not in FETCHERS or b.get("platform") in OPT_IN_PLATFORMS
                or key in boards or name in names):   # an opt-in board (Workday, Rippling) is never followed on its own
            continue
        boards.add(key)
        names.add(name)
        out.append({"name": b["name"], "platform": b["platform"], "slug": b["slug"], "found": True})
    return out


# ---------------------------------------------------------------------------
# DETECTION
# ---------------------------------------------------------------------------

STATIC_PATTERNS = {
    "greenhouse": r"(?:boards|job-boards)\.greenhouse\.io/([a-zA-Z0-9\-]+)",
    "lever": r"jobs\.lever\.co/([a-zA-Z0-9\-]+)",
    "ashby": r"jobs\.ashbyhq\.com/([a-zA-Z0-9\-]+)",
    "workday": r"([a-zA-Z0-9\-]+)\.wd\d+\.myworkdayjobs\.com",
    "smartrecruiters": r"jobs\.smartrecruiters\.com/([a-zA-Z0-9\-]+)",
    "recruitee": r"([a-zA-Z0-9\-]+)\.recruitee\.com",
    # the company's board path; "/j/<code>" (a short job link) and "/api/" name no company
    "workable": r"apply\.workable\.com/(?!(?:j|api)(?:/|$))([a-zA-Z0-9\-]+)",
    # the company's board path, after an optional language part ("/de-DE/"): the
    # name must be followed by "/jobs" or end the address, so "/api/..." and a
    # link to a script or an image name no company
    "rippling": (r"ats\.rippling\.com/(?:[a-z]{2}-[A-Z]{2}/)?(?!(?:api|jobs)(?:[/?#\"'\s<]|$))([a-zA-Z0-9\-]+)"
                 r"(?=/jobs(?:[/?#\"'\s<]|$)|/?(?:[?#\"'\s<]|$))"),
}

# Hints that a JS-rendered page pulls from a given ATS even when the board URL
# isn't in the HTML (e.g. a careers page's Builder.io "useAshbyData" flag).
SOFT_HINTS = {
    "ashby": [r"useAshbyData", r"ashbyhq"],
    "greenhouse": [r"greenhouse", r"grnhse"],
    "lever": [r"lever\.co", r"leverJobs"],
    "smartrecruiters": [r"smartrecruiters"],
}


def guess_slugs(url):
    """Derive plausible ATS slugs from a company's domain."""
    host = urlparse(url).netloc.lower()
    host = re.sub(r"^(www|careers|jobs|about)\.", "", host)
    base = host.split(".")[0]
    guesses = [base, base.replace("-", ""), base.replace("-", "_")]
    parts = host.split(".")
    if len(parts) > 2:
        guesses.append(parts[-2])
    seen, out = set(), []
    for g in guesses:
        if g and g not in seen:
            seen.add(g)
            out.append(g)
    return out


def probe_slug(platform, slug):
    """Return (job_count, sample_titles) if real postings found, else None."""
    try:
        if platform == "greenhouse":
            r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
                             headers=HEADERS, timeout=10)
            if r.ok:
                jobs = r.json().get("jobs", [])
                if jobs:
                    return len(jobs), [j.get("title", "") for j in jobs[:3]]
        elif platform == "lever":
            r = requests.get(f"https://api.lever.co/v0/postings/{slug}?mode=json",
                             headers=HEADERS, timeout=10)
            if r.ok:
                jobs = r.json()
                if isinstance(jobs, list) and jobs:
                    return len(jobs), [j.get("text", "") for j in jobs[:3]]
        elif platform == "ashby":
            r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
                             headers=HEADERS, timeout=10)
            if r.ok:
                jobs = r.json().get("jobs", [])
                if jobs:
                    return len(jobs), [j.get("title", "") for j in jobs[:3]]
        elif platform == "smartrecruiters":
            # An unknown company answers 200 with no postings, not 404.
            r = requests.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=10",
                             headers=HEADERS, timeout=10)
            if r.ok:
                jobs = r.json().get("content", [])
                if jobs:
                    return int(r.json().get("totalFound") or len(jobs)), [j.get("name", "") for j in jobs[:3]]
    except (requests.RequestException, ValueError, TypeError):
        pass
    return None


def detect_ats(url, html=None):
    """Find the job board behind a careers page. Pass `html` to skip the fetch (the wizard
    fetches through its public-host check so a redirect can't reach a private address)."""
    if html is None:
        # Same fetch the wizard uses: public hosts only, every redirect hop checked.
        import wizard
        try:
            html = wizard.safe_fetch(url)
        except (ValueError, OSError) as e:
            return {"error": f"Could not fetch {url}: {e}"}

    # --- Stage 1: exact URL patterns in static HTML ---
    matches = {}
    for platform, pattern in STATIC_PATTERNS.items():
        m = re.search(pattern, html)
        if m:
            matches[platform] = m.group(1)
    if "workday" in matches:
        # A Workday board is read by tenant, instance, and board name; the
        # tenant alone can't be read, so without the full address it is left out.
        params = workday_params_from_url(html)
        if params:
            matches["workday"] = params
        else:
            matches.pop("workday")
    if matches:
        return {"result": "ATS detected (static HTML)", "matches": matches}

    # --- Stage 2: soft hints + slug probing against live APIs ---
    print("  [no static match -- probing APIs for JS-rendered board...]", file=sys.stderr)

    hinted = [p for p, pats in SOFT_HINTS.items()
              if any(re.search(pat, html, re.I) for pat in pats)]
    platforms = hinted + [p for p in ("greenhouse", "lever", "ashby", "smartrecruiters") if p not in hinted]

    for platform in platforms:
        for slug in guess_slugs(url):
            found = probe_slug(platform, slug)
            if found:
                count, samples = found
                return {
                    "result": "ATS detected (API probe)",
                    "matches": {platform: slug},
                    "job_count": count,
                    "sample_titles": samples,
                    "VERIFY": "Check the sample titles above actually belong to the "
                              "company you meant -- generic slugs sometimes hit a "
                              "different company's board.",
                }

    return {
        "result": "No known ATS found",
        "note": "Static scan and API probing both came up empty. This company likely "
                "runs a fully custom careers portal. Verify by opening the careers "
                "page and seeing where the 'Apply' button goes -- if it stays on "
                "their own domain, there's no third-party ATS to query.",
    }


# ---------------------------------------------------------------------------
# FETCHERS
# ---------------------------------------------------------------------------

def clean_posting_url(url, job_id=None):
    """Drop a redundant ?gh_jid= query when the job id is already in the path.
    Some companies' absolute_url (example.com/careers/123/?gh_jid=123)
    doesn't open cleanly; the bare path does. Pages that
    identify the job only by the query (company.com/careers?gh_jid=123) keep it."""
    if not url or "?" not in url or not job_id:
        return url
    path, _, query = url.partition("?")
    jid = str(job_id)
    if jid in path and query == f"gh_jid={jid}":
        return path
    return url


def fetch_greenhouse(slug):
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    resp = request_with_retry(requests.get, url, headers=HEADERS, timeout=FETCH_TIMEOUT, attempts=FETCH_ATTEMPTS)
    resp.raise_for_status()
    return [{
        "source": f"Greenhouse:{slug}",
        "id": f"gh-{slug}-{job['id']}",
        "title": job.get("title", ""),
        "company": slug,
        "url": clean_posting_url(job.get("absolute_url", ""), job.get("id")),
        "location": job.get("location", {}).get("name", ""),
        # Original publish date (YYYY-MM-DD). Survives edits, unlike
        # updated_at, which boards bump in bulk.
        "published": (job.get("first_published") or "")[:10],
        "salary_text": "",
        # Not truncated -- compensation sections typically sit near the end
        # of a JD, well past the old 2000-char cap, and salary extraction
        # needs to see them.
        "description": re.sub("<[^<]+?>", "", job.get("content", "")),
    } for job in resp.json().get("jobs", [])]


def _lever_location(job):
    """Lever's "location" category is a physical place ("United States") and
    says nothing about remote/hybrid/onsite -- that's a separate top-level
    "workplaceType" field the old fetch silently dropped, which meant a
    plainly-remote posting scored as not-remote. Fold it in so downstream
    remote-keyword checks (job_search_agent.py's score_remote et al) see it."""
    location = job.get("categories", {}).get("location", "")
    workplace_type = job.get("workplaceType", "")
    if workplace_type:
        return f"{location} ({workplace_type})".strip()
    return location


def _epoch_ms_to_date(ms):
    """Lever's createdAt is epoch milliseconds; return YYYY-MM-DD or ""."""
    try:
        return datetime.utcfromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def fetch_lever(slug):
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    resp = request_with_retry(requests.get, url, headers=HEADERS, timeout=FETCH_TIMEOUT, attempts=FETCH_ATTEMPTS)
    resp.raise_for_status()
    return [{
        "source": f"Lever:{slug}",
        "id": f"lever-{slug}-{job.get('id', '')}",
        "title": job.get("text", ""),
        "company": slug,
        "url": job.get("hostedUrl", ""),
        "location": _lever_location(job),
        "published": _epoch_ms_to_date(job.get("createdAt")),
        "salary_text": _lever_salary_text(job),
        "description": _lever_description(job),
    } for job in resp.json()]


def _strip_html(text):
    text = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", text or "", flags=re.I)
    return html.unescape(re.sub("<[^<]+?>", "", text)).strip()


# Pay and the whole posting from the board's own fields. Two reader gaps left
# pay as "Not posted" on boards that do post it:
#   Ashby sends pay only when the request adds includeCompensation=true: a
#     "compensation" block whose "Salary" components carry interval "1 YEAR",
#     a currencyCode, minValue, and maxValue (a job with no pay has nulls and
#     empty lists).
#   Lever splits a posting into descriptionPlain (the opening), "lists" (each a
#     heading and HTML items: the responsibilities and the requirements), and
#     additionalPlain (the closing section, where a pay line usually sits).
#     Keeping the opening only meant a Lever posting was scored on its intro:
#     no stated minimums and no pay.
# A pay line is written only for a yearly salary in US dollars, the one kind
# of amount the kit reads anywhere (job_search_agent.extract_salary_min), which
# still falls back to the posting text for anything else. Nothing here raises
# on a block in an unexpected shape: one odd posting must not cost the whole
# board.
def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _base_salary_line(low, high):
    """One line extract_salary_min reads as base pay (it takes the low end)."""
    if _number(high) and high > low:
        return f"Base salary range: ${low:,.0f} - ${high:,.0f} per year"
    return f"Base salary: ${low:,.0f} per year"


def _ashby_salary_text(compensation):
    """The yearly US dollar salary in Ashby's compensation block as one pay
    line, or "". With several pay zones it is the lowest bottom and the highest
    top: the cautious reading for a pay floor."""
    if not isinstance(compensation, dict):
        return ""

    def yearly_usd(parts):
        return [c for c in (parts if isinstance(parts, list) else [])
                if isinstance(c, dict) and c.get("compensationType") == "Salary" and c.get("interval") == "1 YEAR"
                and c.get("currencyCode") == "USD" and _number(c.get("minValue")) and c["minValue"] > 0]

    pay = yearly_usd(compensation.get("summaryComponents"))
    if not pay:
        tiers = compensation.get("compensationTiers")
        pay = yearly_usd([c for t in (tiers if isinstance(tiers, list) else []) if isinstance(t, dict)
                          for c in (t.get("components") if isinstance(t.get("components"), list) else [])])
    if not pay:
        return ""
    low = min(c["minValue"] for c in pay)
    return _base_salary_line(low, max([c["maxValue"] for c in pay if _number(c.get("maxValue"))] + [low]))


def _lever_salary_text(job):
    """Lever's own salaryRange ({min, max, currency, interval}) as one pay
    line, or "". Most boards leave it out and write pay in the closing
    section, which _lever_description keeps."""
    pay = job.get("salaryRange")
    if not isinstance(pay, dict) or str(pay.get("currency") or "").upper() != "USD":
        return ""
    if "year" not in str(pay.get("interval") or "").lower() or not _number(pay.get("min")) or pay["min"] <= 0:
        return ""
    return _base_salary_line(pay["min"], pay.get("max"))


def _lever_description(job):
    """The whole Lever posting as text, in page order: the opening, each list
    (its heading, then one line per item), the closing section, and Lever's
    pay note when there is one."""
    def text_of(*keys):
        for k in keys:
            if isinstance(job.get(k), str) and job[k].strip():
                return _strip_html(job[k])
        return ""

    parts = [text_of("descriptionPlain", "description")]
    lists = job.get("lists")
    for block in (lists if isinstance(lists, list) else []):
        if not isinstance(block, dict):
            continue
        lines = [_strip_html(block[k]) for k in ("text", "content") if isinstance(block.get(k), str)]
        parts.append("\n".join(x for x in lines if x))
    parts += [text_of("additionalPlain", "additional"), text_of("salaryDescriptionPlain", "salaryDescription")]
    return "\n\n".join(p for p in parts if p)


def fetch_ashby(slug):
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
    resp = request_with_retry(requests.get, url, headers=HEADERS, timeout=FETCH_TIMEOUT, attempts=FETCH_ATTEMPTS)
    resp.raise_for_status()
    return [{
        "source": f"Ashby:{slug}",
        "id": f"ashby-{slug}-{job.get('id', '')}",
        "title": job.get("title", ""),
        "company": slug,
        "url": job.get("jobUrl", ""),
        "location": job.get("location", ""),
        "published": (job.get("publishedAt") or "")[:10],
        "salary_text": _ashby_salary_text(job.get("compensation")),
        "description": job.get("descriptionPlain", "") or "",
    } for job in resp.json().get("jobs", [])]



# Workday and SmartRecruiters boards list titles only, so each posting whose
# title is on the user's list gets one more call for its detail page (the
# description, with the pay range in it, and on Workday the real posted date).
# Other titles stay as listings: they never pass the title filter anyway, and a
# large board has hundreds of them.
DETAIL_TITLE_RE = _S("agent.ROLE_TITLE_RE", default=None)
DETAIL_CAP = int(os.environ.get("DETAIL_CAP", "40"))
DETAIL_WORKERS = 4


def _fetch_details(jobs, fetch_one, label):
    """Fill description, link, and posted date on the jobs whose title is on the user's list,
    at most DETAIL_CAP of them, DETAIL_WORKERS at a time. A failed detail leaves
    the listing as it was (title-only), never drops it."""
    from concurrent.futures import ThreadPoolExecutor
    if DETAIL_TITLE_RE is None:
        return jobs
    want = [j for j in jobs if DETAIL_TITLE_RE.search(j.get("title", ""))][:DETAIL_CAP]
    if not want:
        return jobs

    def fill(job):
        try:
            job.update({k: v for k, v in (fetch_one(job) or {}).items() if v})
        except Exception as e:   # noqa: BLE001
            print(f"  [warn] {label} detail for {job.get('title', '')!r} failed: {e}", file=sys.stderr)
    with ThreadPoolExecutor(max_workers=DETAIL_WORKERS) as pool:
        list(pool.map(fill, want))
    return jobs


def workday_params_from_url(url):
    """{'tenant', 'instance', 'board'} from any Workday address, else None:
    https://exampleco.wd5.myworkdayjobs.com/en-US/Exampleco_External/job/Remote-USA/..."""
    m = re.search(r"https?://([a-zA-Z0-9\-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_\-]+)",
                  url or "")
    if not m or m.group(3).lower() in ("wday", "job", "details", "en-us"):
        return None
    return {"tenant": m.group(1), "instance": m.group(2), "board": m.group(3)}


def fetch_workday(tenant, instance, board):
    """Workday's CXS API (undocumented publicly, but stable and widely used
    for exactly this purpose). URL shape:
    https://{tenant}.{instance}.myworkdayjobs.com/wday/cxs/{tenant}/{board}/jobs

    e.g. tenant="exampleco", instance="wd5", board="Exampleco_External".
    Postings whose title is on the user's list then get their detail page
    (/wday/cxs/{tenant}/{board}{externalPath}): the full description, where
    the pay range sits, and startDate, the real posted date.
    """
    base = f"https://{tenant}.{instance}.myworkdayjobs.com"
    url = f"{base}/wday/cxs/{tenant}/{board}/jobs"
    headers = {**HEADERS, "Content-Type": "application/json"}
    jobs = []
    limit = 20
    offset = 0
    total = None

    while total is None or offset < total:
        resp = request_with_retry(
            requests.post, url, headers=headers, timeout=FETCH_TIMEOUT, attempts=FETCH_ATTEMPTS,   # the shared settings, like every other board
            json={"appliedFacets": {}, "limit": limit, "offset": offset, "searchText": ""},
        )
        resp.raise_for_status()
        data = resp.json()
        if total is None:
            # Only trust the first response's count -- later pages sometimes
            # report a stale/zero "total", which would truncate or loop pagination.
            total = data.get("total", 0)
        postings = data.get("jobPostings", [])
        if not postings:
            break
        for job in postings:
            path = job.get("externalPath", "")
            jobs.append({
                "source": f"Workday:{tenant}",
                "id": f"workday-{tenant}-{path}",
                "title": job.get("title", ""),
                "company": tenant,
                "url": f"{base}/{board}{path}",
                "location": job.get("locationsText", ""),
                # Workday only gives relative text ("Posted 30+ Days Ago").
                "posted_text": job.get("postedOn", ""),
                "salary_text": "",
                "description": "",
                "_path": path,
            })
        offset += limit

    def detail(job):
        r = request_with_retry(requests.get, f"{base}/wday/cxs/{tenant}/{board}{job['_path']}",
                               headers=headers, timeout=FETCH_TIMEOUT, attempts=FETCH_ATTEMPTS)
        r.raise_for_status()
        info = r.json().get("jobPostingInfo", {}) or {}
        locs = [info.get("location", "")] + (info.get("additionalLocations") or [])
        text = re.sub("<[^<]+?>", " ", html.unescape(info.get("jobDescription", "") or ""))
        return {"description": re.sub(r"[ \t]+", " ", text).strip(),
                "published": (info.get("startDate") or "")[:10],
                "location": ", ".join(x for x in locs if x) or job["location"]}
    _fetch_details([j for j in jobs if j["_path"]], detail, f"Workday:{tenant}")
    for j in jobs:
        j.pop("_path", None)
    return jobs


def fetch_smartrecruiters(slug):
    """SmartRecruiters' public Posting API (documented, no key needed):
    https://api.smartrecruiters.com/v1/companies/{slug}/postings
    A posting's page is https://jobs.smartrecruiters.com/{slug}/{id}."""
    api = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
    jobs, offset, limit = [], 0, 100
    while True:
        resp = request_with_retry(requests.get, f"{api}?limit={limit}&offset={offset}",
                                  headers=HEADERS, timeout=FETCH_TIMEOUT, attempts=FETCH_ATTEMPTS)
        resp.raise_for_status()
        data = resp.json()
        content = data.get("content", []) or []
        for job in content:
            loc = job.get("location", {}) or {}
            where = ", ".join(x for x in (loc.get("city"), loc.get("region"), loc.get("country")) if x)
            if loc.get("remote"):
                where = f"Remote, {where}" if where else "Remote"
            jobs.append({
                "source": f"SmartRecruiters:{slug}",
                "id": f"sr-{slug}-{job.get('id', '')}",
                "title": job.get("name", ""),
                "company": slug,
                "url": f"https://jobs.smartrecruiters.com/{slug}/{job.get('id', '')}",
                "location": where,
                "published": (job.get("releasedDate") or "")[:10],
                "salary_text": "",
                "description": "",
            })
        offset += len(content)
        if not content or offset >= int(data.get("totalFound", 0) or 0):
            break

    def detail(job):
        pid = job["id"].rsplit("-", 1)[-1]
        r = request_with_retry(requests.get, f"{api}/{pid}", headers=HEADERS,
                               timeout=FETCH_TIMEOUT, attempts=FETCH_ATTEMPTS)
        r.raise_for_status()
        data = r.json()
        sections = ((data.get("jobAd") or {}).get("sections") or {})
        text = "\n".join((sections.get(k) or {}).get("text", "") for k in
                         ("companyDescription", "jobDescription", "qualifications", "additionalInformation"))
        # The detail carries the posting's own page link; it replaces the
        # built one when it is a SmartRecruiters address.
        link = data.get("postingUrl") or ""
        h = _host(link)
        if not (h == "smartrecruiters.com" or h.endswith(".smartrecruiters.com")):
            link = ""
        return {"description": re.sub("<[^<]+?>", " ", html.unescape(text)).strip(), "url": link}
    return _fetch_details(jobs, detail, f"SmartRecruiters:{slug}")


def _workable_location(job):
    """City, state, and country in one line, with remote or hybrid said in
    words ("Remote, Columbus, Ohio, United States")."""
    seen, where = set(), []
    for part in (job.get("city"), job.get("state"), job.get("country")):
        if isinstance(part, str) and part.strip() and part.strip().lower() not in seen:
            seen.add(part.strip().lower())
            where.append(part.strip())
    loc = ", ".join(where)
    kind = str(job.get("workplace_type") or "").lower()
    if (job.get("telecommuting") is True or kind == "remote") and "remote" not in loc.lower():
        loc = f"Remote, {loc}" if loc else "Remote"
    elif kind == "hybrid" and "hybrid" not in loc.lower():
        loc = f"{loc} (Hybrid)".strip()
    return loc


def fetch_workable(slug):
    """Workable's public jobs endpoint, the one its help center gives for
    listing an account's published jobs (no key needed; SOURCES.md):
    GET https://www.workable.com/api/accounts/{slug}?details=true
    -> {"name", "description", "jobs": [...]}. An answer in any other shape
    raises, so the board shows as failed and never as a quiet 0. A job's own
    page is https://apply.workable.com/{slug}/j/{shortcode}/, the company's
    board path, so each company is its own board."""
    url = f"https://www.workable.com/api/accounts/{slug}?details=true"
    resp = request_with_retry(requests.get, url, headers=HEADERS, timeout=FETCH_TIMEOUT, attempts=FETCH_ATTEMPTS)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise ValueError(f"Workable {slug}: unexpected answer {str(data)[:80]}")
    jobs = []
    for job in data["jobs"]:
        if not isinstance(job, dict) or not job.get("shortcode"):
            continue
        code = str(job["shortcode"])
        jobs.append({
            "source": f"Workable:{slug}",
            "id": f"workable-{slug}-{code}",
            "title": job.get("title") or "",
            "company": slug,
            "url": f"https://apply.workable.com/{slug}/j/{code}/",
            "location": _workable_location(job),
            "published": str(job.get("published_on") or job.get("created_at") or "")[:10],
            "salary_text": "",
            "description": _strip_html(job.get("description") if isinstance(job.get("description"), str) else ""),
        })
    if data["jobs"] and not jobs:
        # jobs were listed and none could be read: a failed board, never a quiet 0
        raise ValueError(f"Workable {slug}: {len(data['jobs'])} jobs in an unexpected shape")
    return jobs


def _rippling_location(loc):
    """One Rippling location in one line: its name (or its city, state, and
    country), with remote or hybrid said in words."""
    loc = loc if isinstance(loc, dict) else {}
    name = loc.get("name")
    if not isinstance(name, str) or not name.strip():
        name = ", ".join(x.strip() for x in (loc.get("city"), loc.get("state"), loc.get("country"))
                         if isinstance(x, str) and x.strip())
    name = name.strip()
    kind = str(loc.get("workplaceType") or "").upper()
    if kind == "REMOTE" and "remote" not in name.lower():
        name = f"Remote, {name}" if name else "Remote"
    elif kind == "HYBRID" and "hybrid" not in name.lower():
        name = f"{name} (Hybrid)".strip()
    return name


RIPPLING_PAGE_SIZE = 50
RIPPLING_MAX_PAGES = 40   # 2,000 listings: far past any board the kit expects, so a feed that never ends still does


def fetch_rippling(slug):
    """The feed a Rippling job board page loads in a browser. It is not
    publicly documented, so a Rippling board is read only when the user turned
    it on for that company (OPT_IN_PLATFORMS below; SOURCES.md):
    GET https://ats.rippling.com/api/v2/board/{slug}/jobs?page=N&pageSize=50
    -> {"items": [...], "page", "pageSize", "totalItems", "totalPages"}. A job
    with several locations is listed once per location under the same id, so
    its locations are merged into one posting. Postings whose title is on the
    user's list then get one more call (/jobs/{id}) for the posting text,
    where the pay range sits, and the day it was created. An answer in any
    other shape raises, so the board shows as failed and never as a quiet 0.
    A job's own page is https://ats.rippling.com/{slug}/jobs/{id}, the
    company's board path, so each company is its own board."""
    api = f"https://ats.rippling.com/api/v2/board/{slug}/jobs"
    by_id, listed, page, pages = {}, 0, 0, 1
    while page < pages and page < RIPPLING_MAX_PAGES:
        resp = request_with_retry(requests.get, f"{api}?page={page}&pageSize={RIPPLING_PAGE_SIZE}", headers=HEADERS,
                                  timeout=FETCH_TIMEOUT, attempts=FETCH_ATTEMPTS)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError(f"Rippling {slug}: unexpected answer {str(data)[:80]}")
        for job in data["items"]:
            listed += 1
            jid = (job.get("id") or job.get("uuid")) if isinstance(job, dict) else None
            if not jid:
                continue
            jid = str(jid)
            places = job.get("locations") if isinstance(job.get("locations"), list) else []
            where = [w for w in (_rippling_location(x) for x in places) if w]
            if jid in by_id:
                by_id[jid]["_where"] += [w for w in where if w not in by_id[jid]["_where"]]
                continue
            # The feed's own link is kept only when it sits on this company's
            # board path; anything else is written as that path.
            link = job.get("url") if isinstance(job.get("url"), str) else ""
            path = urlparse(link).path.strip("/").split("/") if _host(link) == "ats.rippling.com" else []
            if not path or path[0].lower() != str(slug).lower():
                link = f"https://ats.rippling.com/{slug}/jobs/{jid}"
            by_id[jid] = {
                "source": f"Rippling:{slug}",
                "id": f"rippling-{slug}-{jid}",
                "title": job.get("name") if isinstance(job.get("name"), str) else "",
                "company": slug,
                "url": link,
                "_where": list(dict.fromkeys(where)),
                "_jid": jid,
                "published": "",
                "salary_text": "",
                "description": "",
            }
        try:
            pages = int(data["totalPages"])
        except (KeyError, TypeError, ValueError):
            # no page count in the answer: read on while the pages come back full
            pages = page + 2 if len(data["items"]) >= RIPPLING_PAGE_SIZE else page + 1
        page += 1
    if listed and not by_id:
        # jobs were listed and none could be read: a failed board, never a quiet 0
        raise ValueError(f"Rippling {slug}: {listed} jobs in an unexpected shape")
    jobs = []
    for j in by_id.values():
        j["location"] = "; ".join(j.pop("_where"))
        jobs.append(j)

    def detail(job):
        r = request_with_retry(requests.get, f"{api}/{job['_jid']}", headers=HEADERS,
                               timeout=FETCH_TIMEOUT, attempts=FETCH_ATTEMPTS)
        r.raise_for_status()
        info = r.json()
        info = info if isinstance(info, dict) else {}
        text = info.get("description")
        parts = list(text.values()) if isinstance(text, dict) else [text]
        return {"description": "\n".join(t for t in (_strip_html(x) for x in parts if isinstance(x, str)) if t),
                "published": str(info.get("createdOn") or info.get("createdAt") or "")[:10]}
    _fetch_details(jobs, detail, f"Rippling:{slug}")
    for j in jobs:
        j.pop("_jid", None)
    return jobs


FETCHERS = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "workday": lambda params: fetch_workday(**params) if params else [],
    "smartrecruiters": fetch_smartrecruiters,
    "workable": fetch_workable,
    "rippling": fetch_rippling,
}

# Boards read by scraping a careers page rather than asking a board's feed.
# A page scraper can read 0 forever after the page changes, so a hand check
# ("zero_ok") never quiets one (invariants.board_health). The kit has no page
# scraper today; a reader added here later is covered from its first run.
SCRAPER_PLATFORMS = frozenset()


# Boards read only when the user turns one on, a company at a time (SOURCES.md).
# The platform's own terms restrict automated tools, and whether they reach
# the job boards companies host there is unclear: Workday (decided Nov 1,
# 2026, career sites on myworkdayjobs.com) and Rippling (decided Dec 6, 2026,
# boards on ats.rippling.com). Such a board is read only when its
# CONFIRMED_COMPANIES entry has "<platform>_ok": true ("workday_ok",
# "rippling_ok"), which the user sets in the setup wizard after reading a
# plain note. Until then the kit neither reads it daily nor uses it to look
# up leads, and the company is one to check by hand.
OPT_IN_PLATFORMS = ("workday", "rippling")


def opt_in_key(platform):
    """The name of the switch on a company's entry: "workday_ok", "rippling_ok"."""
    return f"{platform}_ok"


def board_on(entry):
    """True when the daily check may read this company's board: any platform
    that needs no switch, or an opt-in one the user turned on."""
    platform = entry.get("platform")
    return platform not in OPT_IN_PLATFORMS or entry.get(opt_in_key(platform)) is True


def opt_in_allowed(platform, slug):
    """True when the user turned this opt-in board on for the company."""
    return any(c.get("platform") == platform and c.get("slug") == slug and board_on(c) for c in CONFIRMED_COMPANIES)


def workday_allowed(slug):
    return opt_in_allowed("workday", slug)


def _slug_display(slug):
    """Human-readable form of a company's slug, e.g. for a new Companies-page
    ATS field: "examplecorp", or for Workday's dict slug,
    "exampleco (wd5, Exampleco_External)"."""
    if isinstance(slug, dict):
        return f"{slug.get('tenant')} ({slug.get('instance')}, {slug.get('board')})"
    return slug or ""


# Portfolio companies (one shared ATS board covering several distinct
# brands) whose job titles embed the real brand as a " | Brand" suffix, e.g.
# "Director of Customer Success | Example Brand". Splitting on these matters:
# brands under one parent can have different remote postures and team
# cultures, so lumping them under the parent's name would apply one brand's
# risk profile to another. Settings: {"Parent name": ["Brand", ...]}.
PORTFOLIO_BRAND_SUFFIXES = {k: set(v) for k, v in (_S("ats_tools.PORTFOLIO_BRAND_SUFFIXES", default={}) or {}).items()}


def _split_portfolio_brand(job, parent_name):
    """If job's title ends in " | <known brand>" for a tracked portfolio
    company, return (title_without_suffix, brand_name). Otherwise return
    (title, parent_name) unchanged -- covers corporate/unbranded roles
    (e.g. "Director of Engineering, Agentic Workflows", internal-team
    suffixes like "| Corporate Technology") that really do belong to the
    parent, not a consumer brand."""
    known_brands = PORTFOLIO_BRAND_SUFFIXES.get(parent_name)
    title = job.get("title", "")
    if known_brands and " | " in title:
        base, _, suffix = title.rpartition(" | ")
        if suffix.strip() in known_brands:
            return base.strip(), suffix.strip()
    return title, parent_name


SLOW_BOARD_SECONDS = 20   # a board slower than this is named in the run log


def _fetch_company(company):
    jobs = FETCHERS[company["platform"]](company["slug"])
    for j in jobs:
        title, brand = _split_portfolio_brand(j, company["name"])
        j["title"] = title
        j["company"] = brand
        j["notion_page_id"] = company.get("notion_page_id") if brand == company["name"] else None
        j["ats_platform"] = company["platform"]
        j["ats_slug"] = _slug_display(company["slug"])
    return jobs


def fetch_all_confirmed():
    """Pull postings from every followed company (the user's picks, then the
    boards the daily check found), concurrently (run_concurrently), in that
    order. Failed and abandoned boards are warned about and skipped; the
    slowest boards are named."""
    def _on(c):
        # The kit reads a Workday or Rippling board only when the user turned it on (see SOURCES.md),
        # and never a kind of board it has no reader for (it would fail on every run).
        return c.get("platform") in FETCHERS and board_on(c)
    companies = followed_companies()
    for company in companies:
        if company.get("platform") not in FETCHERS:
            print(f"  {company['name']}: skipped (the kit has no reader for a {company.get('platform')} board; "
                  "check its careers page by hand)", file=sys.stderr)
        elif not _on(company):
            print(f"  {company['name']}: skipped ({str(company.get('platform')).title()} board is off; "
                  "turn it on in Setup if you want it read)", file=sys.stderr)
    results = run_concurrently([(c["name"], (lambda c=c: _fetch_company(c))) for c in companies if _on(c)],
                               label="board", total=max(FETCH_SOURCE_BUDGET, FETCH_STAGE_BUDGET - FETCH_STAGE_SLACK))
    all_jobs, failed, slow = [], [], []
    for company in companies:
        if not _on(company):
            continue
        jobs, seconds, err = results[company["name"]]
        if err is not None:
            failed.append(company["name"])
            print(f"  [warn] {company['name']} failed: {err}", file=sys.stderr)
            continue
        if seconds >= SLOW_BOARD_SECONDS:
            slow.append(f"{company['name']} {seconds:.0f}s")
        all_jobs.extend(jobs)
        print(f"  {company['name']}: {len(jobs)} postings", file=sys.stderr)
    if failed:
        print(f"  boards failed or abandoned ({len(failed)}): {', '.join(failed)}", file=sys.stderr)
    if slow:
        print(f"  slow boards: {', '.join(slow)}", file=sys.stderr)
    return all_jobs


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    command = sys.argv[1]

    if command == "detect":
        print(json.dumps(detect_ats(sys.argv[2]), indent=2))
    elif command in FETCHERS:
        slug = sys.argv[2] if len(sys.argv) > 2 else None
        for j in FETCHERS[command](slug):
            print(f"- {j['title']} ({j['location']}) -> {j['url']}")
    elif command == "all":
        jobs = fetch_all_confirmed()
        print(f"\n{len(jobs)} total postings across "
              f"{len(followed_companies())} followed companies.")
    else:
        print(f"Unknown command: {command}")
        print(__doc__)

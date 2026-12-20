# Testing

Bugs are cheaper to catch with a script than by poking around. Three pieces:

1. **Regression tests**, `agent_tests/`. Plain `unittest` scripts, no extra
   tools. Run everything:
   `cd app/agent && KIT_SETTINGS_DIR=../../dev-settings python3 agent_tests/run_all.py`
   Rule: a bug found by hand isn't fixed until a test here would have caught
   it. Write the test from the real case, then fix the code.
   The same files run as each made-up test person in `examples/`
   (`KIT_SETTINGS_DIR=../../examples/<person>/settings`). A test that needs
   a posting the person would want gets it from `agent_tests/person.py`; a
   check that depends on one person's own answers (a remote-only search, an
   on-call rule, product titles) says so and is skipped by name for the others.
2. **Invariants**, `invariants.py`: rules every run must leave true, checked
   at the end of the full run. A new failure raises an alert; warnings go to
   `invariants_last.md` in the data folder.
3. **Profiler and dry run**, `run_stats.py`: every run prints a `Profile:`
   line and appends to `run_stats.jsonl`. `AGENT_DRY_RUN=1` runs the whole
   pipeline with tracker writes recorded to `dry_run_writes.jsonl` instead of
   made.

Before a change reaches a user, it also passes the pull request checks
(the tests as the made-up test people in `examples/`, plus a Windows
install on a fresh machine) and a beta release. See `RELEASING.md`,
"Test before it reaches anyone".

## The invariants (FAIL unless marked WARN)
- one open row per company and normalized title (each group of duplicates is one line, with every row id in full, oldest first)
- hard-rule Poor fit and Passed rows are closed; a soft Poor fit (label "Poor fit (...)": no pay, two or more missing requirements, weak fit) stays open by design
- every rescored open row has a fit label (Strong fit, Possible fit, Poor fit) and never a retired one (Watch, Watch (no decision), Ask me first)
- Strong fit only on Tier A rows, unless the age deduction took the score under 70 (the tier follows the final score; the label stays)
- no posted pay means Tier C, except rows the user marked Applying; a blank Pay Basis counts as not posted (WARN on a Tier C row)
- WARN: a Tier C row screened by the daily refresh on or after the day it went to Tier C (a screen from before the drop is kept on purpose and is not spend; the day each row took its tier is kept in `tier_since.json` in the data folder)
- WARN: an open row screened by the daily refresh on or after the day the user applied at the same company, while that application is in flight (Applied or Interviewing)
- WARN: with `agent.EXPIRE_DAYS` on, an undecided row past its expiry that is still open (a day's slack)
- WARN: no Posted Date two days after the row was created
- WARN: Applying under 7 with no override reason; Applying older than 14 days with no application
- WARN: a row on a fetched board not verified in 7 or more days (only boards the stale closer judges: a job site read by feed, or a LinkedIn link, drops older postings while the job is open, so those rows are left alone by both)
- a row stamped Last Verified today is in today's fetch, unless it is marked Unlisted (off its board's public list, checked by asking the board about that one posting)
- a row closed today isn't live in today's fetch (with Notion as the tracker, a row the user closed by hand is skipped; a row that expired is closed while live on purpose)
- the agent never writes Applying or Passed
- fetched postings under 60% of the 7-day median
- WARN: tracker calls over twice the 7-day median
- WARN: a board that returned 0 postings after returning some last run
- a board that listed 5 or more postings and has shown none for 3 days (it has likely moved to another job site), or that has failed on every run for 3 days. The user is told once per board, with a notification and a banner on the tracker page
- WARN: a board that listed fewer than 5 postings and has shown none for 14 days (a small board can just be empty, so there is no notification)
- WARN: a board that has never returned a posting in 7 days of runs. After checking the company's careers page by hand, `"zero_ok": "YYYY-MM-DD"` on its entry in `settings/companies.json` quiets it for 30 days, then it is asked about again. A hand check quiets only a board read from a feed; a board read by scraping a page (`ats_tools.SCRAPER_PLATFORMS`, none today) can read 0 forever after the page changes, so nothing quiets it

A failure email that doesn't send is kept and sent by the next run.

Add one whenever a bug shows a rule the system was quietly assuming.

## Runs
- One run at a time: a run takes `run.lock` in the data folder; a second run
  logs one line and exits. A lock whose process is gone, or that is over two
  hours old, is taken over, and the old run stops writing. It also skips the
  invariants: its fetch is older than rows the newer run wrote.
- Each top-level source has a 600-second budget and each company board 90
  seconds, counted from its own start, with the shared timeout on every fetch.
- A day's worth of missed scheduled runs is reported once, by the next run.
- The digest covers the whole day: every run adds to it.
- A full run that lost its lock is not the day's full run, and a quick run
  after the hour following the scheduled full run becomes the full run on a
  day none has finished. Two days with no clean full run is one alert.
- A run on a Mac asks to stay awake and gives the request and the lock back
  whatever happens (`agent_tests/test_run_upkeep.py`; `run_all.py` runs every
  file with `KEEP_AWAKE_MINUTES=0`).
- An open Poor fit row reads 4.9 or lower at Tier C after every full run; the
  invariants warn on one that doesn't.
- A board that was listing postings and answers 404 or 410 on every run of
  the day is a WARN the same day.
- Fit scoring 4.6: a years range counts from its low end, the optional firm
  years line, and an unresearched company row (`agent_tests/test_scoring_v46.py`).
- Fit scoring 4.7: every result carries a rank score (the tracker's Uncapped
  Score column), and the optional pay-under-target cap and lane rule
  (`agent_tests/test_scoring_v47.py`).
- With `agent.EXPIRE_DAYS` on, undecided rows close after that many days and
  the user's own rows are never touched (`agent_tests/test_expiry.py`).
- An app named in `app.notifier_app` posts Mac alerts, and a missing or failing
  app falls back to the kit's own alert (`agent_tests/test_notifier_app.py`).
- A row whose copy named no place ("Remote - Anywhere"), when another copy of
  the same role names a place the user doesn't work from, gets one
  "Location in doubt" line in Role Red Flags and stays open. A role is
  flagged once, so a line the user removes stays removed
  (`agent_tests/test_location_doubt.py`).

## Tracker discipline for chat sessions
- Orient from `tracker_snapshot.md` in the data folder, which is rewritten
  after every run. Each row ends with its row id.
- With Notion as the tracker: verify a row with one page fetch before writing
  to it, batch every change to a row into one update, and leave bulk reads to
  the agent.
- A row whose Role Red Flags has a sentence starting "Location in doubt"
  stays open and keeps that sentence. Never close a row for it alone; the
  user checks where the role can be done.

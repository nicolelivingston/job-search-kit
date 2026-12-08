# Job Search Kit

[![Checks](https://github.com/nicolelivingston/job-search-kit/actions/workflows/checks.yml/badge.svg)](https://github.com/nicolelivingston/job-search-kit/actions/workflows/checks.yml)

A job-search system you install on your own computer. It watches the job boards you pick, scores every posting against your own criteria, keeps a tracker, and, with the Claude plugin, builds your evidence bank and tailored resumes from it. Everything stays on your computer. Nothing is sent anywhere except the job boards you ask it to read and, when you use the plugin, the Claude app you already pay for.

**Beta.** Free, provided as is, and built for a friend first. You review and confirm everything before you send it; the kit never sends anything for you. Windows installer now, Mac later. MIT licensed.

## Install on Windows

**[Download the installer](https://github.com/nicolelivingston/job-search-kit/releases/latest/download/JobSearchKit-Setup.exe)** (one file, about 37 MB, for Windows 10 or 11). It's always the newest version, and that link is the only thing you need from this page. The green Code button gives you the source code, which isn't the installer.

1. Click **Download the installer** above. If your browser says the file isn't commonly downloaded, choose Keep (you may need to click Show more or the ... button first).
2. Open the file. It's in your Downloads folder, and its name starts with JobSearchKit-Setup.
3. A blue box may say Windows protected your PC. Click More info, then Run anyway. It shows up because the kit is a new, free program, so Windows doesn't know it yet.
4. Read the short page on what stays on your computer, then click Next and Install. You won't need a password.
5. Leave Set up the Job Search Kit now ticked and click Finish. A setup page opens in your browser and walks you through the rest, one step at a time.

That's the whole install. To come back later, open the Start menu and look for Job Search Kit. To remove it, use Windows Settings, Apps; your Job Search folder stays.

If Windows says it found a virus or a threat, stop there, leave your antivirus on, and report it (see [SUPPORT.md](SUPPORT.md)).

**For resumes and cover letters** (not needed for the daily job checks or the tracker), you need the Claude desktop app on a paid plan, with the kit's plugin: **[download the plugin](https://github.com/nicolelivingston/job-search-kit/releases/latest/download/job-search-kit.plugin)**, then in Claude open Customize, Plugins, Add plugin, Upload plugin, and choose that file (the buttons may be named a little differently). Then open your Job Search folder in Claude and type `/start-here`.

**Optional:** [LibreOffice](https://www.libreoffice.org/download/) (free) lets the kit count your resume's pages by itself. Having Word doesn't replace it for that, because the kit can't run Word in the background. Without LibreOffice, your resume and cover letter are still built and checked; open them in Word to see how many pages they run.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/tracker-dark.png">
  <img alt="The tracker page with six postings, each with a fit score from 0 to 100, a Possible fit or Poor fit label, base pay, work arrangement, company verdict, and Glassdoor rating" src="docs/images/tracker-light.png">
</picture>

*The tracker for a made-up retail analyst, with six postings from made-up companies. The three Poor fits closed on their own.*

## What it does
- **Setup in plain words.** A wizard walks you through eight short steps: the work you want, where and how you work, rules that rule a job out, pay, fields and companies, your resume, how it runs, and how Claude works for you (your tools, resume format, writing voice, what Claude can do or must ask first, and what stays private). Every answer is a setting you can change later, and none of the defaults assume a field.
- **Daily board checks.** A scheduled run reads five job sites and the job boards of the companies you follow (Greenhouse, Lever, Ashby, SmartRecruiters, and Workable), scores each posting from 0 to 100 against your criteria (titles, level, pay, where and how you work, direct reports, travel, industries you won't work in, benefits), reads each posting's required section item by item against your own evidence, labels every posting Strong fit, Possible fit, or Poor fit with the reason in plain words, and never decides for you. Applying and Passed are yours to set. Benefits and equal-opportunity lines are never read as requirements. A posting that drops off a company's public list but still opens stays open, marked Unlisted.
- **Each job site's own terms.** The kit reads public job feeds for your own search. Each site has its own terms. Don't schedule more runs than the defaults, don't share or republish the listings, and don't add sites that ask you not to read them by tool. The kit does its part: Remotive, Himalayas, and We Work Remotely are read once a day, by the morning run; a site that says "too many requests" is left alone until the next run; and a We Work Remotely posting keeps its link, not its text. [SOURCES.md](SOURCES.md) lists every site, what its terms say, and how the kit follows them.
- **Companies it finds for you.** Name the companies you'd most like to work for in setup and the kit follows them closely: every new opening on your title list is called out, whatever its fit. For everyone else, when a job site turns up a posting that fits you, the kit finds that company's own job board and reads it every day from then on, so your list of companies grows on its own. Say "research my companies" to Claude and it looks up the ones that matter most, shows you what it found with links, and saves only what you approve.
- **Tracker.** A local page (127.0.0.1 only) with your applications (a sortable table grouped by status, or a board), your companies and the research you or Claude add for each, your search profile, contacts, a skills watch, and a Health page, in light or dark. Paste any link you find elsewhere and it gets scored like the daily finds. No Notion needed (it's optional).
- **Evidence bank and resumes.** The Claude plugin (`plugin/`) starts from the resume you already have: it reads it, checks every bullet against the kit's guidelines (what you did, what it caused, why it mattered), and suggests improvements or asks you about anything thin. Then it interviews you over four short sessions and builds your North Star, evidence bank, rules, and master resume in your words. For each posting it selects approved bullets into a tailored resume and cover letter, builds the Word files (Word can save a PDF copy), and runs a pre-send gate that traces every bullet back to your bank. Every draft comes with a tailoring table: each requirement in the posting, the resume line that answers it or "honest gap", and a count. Versions are numbered, the time and the number of versions for each application are tracked, and older drafts are archived once you send. Nothing goes on a page that you didn't say.
- **Health.** One page that shows how the search is going: applications in progress, interviews, sent in the last 30 days, what needs you today (interviews, follow-ups due, open drafts, no reply after a while), applications sent by week against your own weekly target, and whether drafts are taking fewer rounds over time. You set the targets on the page.
- **Skills watch.** Once a week the kit counts which skills the postings in your search ask for and ranks them, with your own status on each (Skilled, Partial gap, or Gap) and the change since last week. A gap near the top is where to collect more examples or build more experience. It starts from your evidence bank's keyword groups, and you edit the list on the Skills page.
- **Daily backups.** After each daily run, your tracker, contacts, evidence bank, and settings are zipped into the data folder's `backups/`, 14 days kept, on your computer only. `app/backup.py restore` puts them back (and backs up first, so a restore can be undone).
- **Updates that never touch your data.** The app checks GitHub releases daily and installs signed updates quietly, 72 hours after each release comes out (the maintainer can pause every update with an `UPDATES_PAUSED` file in this repository); your bank, applications, and tracker are never changed by an update. When a new version needs a settings change, it backs up your settings first and only adds or removes the kit's own keys. Beta versions never reach you through automatic updates.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/skills-dark.png">
  <img alt="The Skills page ranking nine skills by share of matching postings, each marked Skilled, Partial gap, or Gap, with the change since last week and the closest evidence" src="docs/images/skills-light.png">
</picture>

*The skills watch for a made-up retail analyst. Machine learning is a gap that moved up a place this week.*

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/health-dark.png">
  <img alt="The Health page with six headline numbers, a list of what needs attention today, applications sent by week against a target of three, and a note that drafts are taking fewer rounds" src="docs/images/health-light.png">
</picture>

*The Health page for a made-up senior software engineer, with every company made up too.*

## Layout
- `app/` the code: `agent/` (job board agent, fit scoring, built-in tracker, skills watch, Health page numbers, tests), `resume/` (bank index, resume builder, pre-send gate, reviewer prompts), `kit_settings.py` (loads a user's settings), `first_run.py` (chooses and creates the user's folder), `wizard.py` and `wizard_page.html` (setup wizard and tracker page), `schedule.py` (daily runs), `tracker_cli.py` (tracker access for the plugin), `error_report.py` (scrubbed error reports), `updater.py` (auto-update), `platform_support.py` (notifications, LibreOffice lookup)
- `plugin/` the Claude plugin: `start-here`, `application-materials`, `evidence-interview`, `approval-session`, `kit-basics`, and two reviewer agents
- `templates/` the files a new user's Job Search folder starts from, including a neutral `settings/` folder
- `examples/` three made-up test people with planted traps (see `examples/README.md`); the tests run as each of them. Test data is made up end to end, and a leak test checks that job IDs and page IDs stay in made-up shapes
- `docs/images/` the screenshots in this README (made-up people and companies, no real data)
- `installer/` the Windows installer build (Inno Setup) and release pipeline inputs
- `SETTINGS.md` every user setting, grouped by setup question. A test fails if the code reads a setting that isn't listed there

## Privacy
Your settings, evidence bank, applications, and tracker are plain files in a folder you choose (the wizard asks, and warns when your Documents folder is synced to OneDrive). The kit connects to no email or other accounts. The only data that leaves your computer: requests to the job sites the kit reads and the job boards of the companies you follow (including boards the kit finds for companies whose postings fit you), a once-a-day check of this project's GitHub releases page for updates (GitHub sees your computer's internet address and nothing else; turn it off in the setup wizard under How it runs), and what you yourself put in front of Claude when you use the plugin (when you ask Claude to research a company, it searches the web for that company by name, with nothing about you in the search). Error reports are opened in your own mail app, hold only a scrubbed run log, and go nowhere until you press Send. Logs are kept about 30 days, and the Privacy page has a Delete your data button (records only, or everything the kit made). There is no telemetry: the kit collects no usage data, analytics, or crash reports on its own. The public repository holds code only; a leak test runs on every commit.

## Code signing policy
Windows installers are built only by this repository's Release workflow on GitHub's machines, from the tagged source, and every release is approved by hand before it is signed. Installers are not code-signed yet, so Windows may show a SmartScreen warning the first time (More info, then Run anyway). Separately, each release's `SHA256SUMS.txt` is signed with the maintainer's own key, and the kit's updater installs nothing without that signature.

Team roles (a one-person project):
- Committers and reviewers: the owner of [nicolelivingston/job-search-kit](https://github.com/nicolelivingston/job-search-kit)
- Approvers: the owner of [nicolelivingston/job-search-kit](https://github.com/nicolelivingston/job-search-kit)

Privacy: see [Privacy](#privacy). This program sends no information to other networked systems except the job sites it reads and the job boards of the companies the user follows, the daily update check (which the user can turn off), and what the user chooses to share with Claude or in an error report they send themselves.

## Help
`SUPPORT.md` says how to report a problem and how to go back to the previous version. `CONTRIBUTING.md` says how to suggest an idea or send a change, and `CODE_OF_CONDUCT.md` is how everyone taking part treats each other. `SECURITY.md` says how to report a security problem privately. `CHANGELOG.md` says what's new in each release, in plain words. `RELEASING.md` is the go or no-go checklist for every release. `SOURCES.md` lists the job sources and how the kit reads them. `THIRD_PARTY_NOTICES.md` lists the bundled software.

## Running the tests
    cd app/agent && KIT_SETTINGS_DIR=../../examples/priya-healthtech-pm/settings python3 agent_tests/run_all.py

Needs `python-docx`, `python-dotenv`, `requests`, and LibreOffice for page counts. Swap in `dana-retail-analytics` or `marcus-customer-success` to run as the other two test people. GitHub runs the tests as all three on every pull request and before every release. Every pull request also builds the Windows installer on a clean Windows machine, installs it, runs setup's first step and a dry run, and uninstalls it, so a broken installer shows up before it merges.

## Releases
Pushing a tag like `v1.2.3` runs the tests, builds the Windows installer on GitHub's Windows machines, scans it (Microsoft Defender, plus VirusTotal when a key is set; a Microsoft flag or three other engines stop the release), attaches it with the packaged plugin, SHA-256 checksums, and a software bill of materials (CycloneDX) to the GitHub release once the maintainer approves it, and the installed app picks it up on its next daily check after 72 hours. A tag with a dash, like `v0.2.0-beta.1`, runs the same checks and publishes a pre-release that automatic updates never see, so a beta reaches only a computer it's installed on by hand. Every push also runs a code scan (bandit), a check of every pinned package against known vulnerabilities (pip-audit), and a secret scan of the whole history (gitleaks). If something goes wrong, `INCIDENTS.md` is the plan.

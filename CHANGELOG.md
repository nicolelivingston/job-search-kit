# What's new

Plain-words notes for each release, newest first. A kit that's already installed updates itself; your Job Search folder, settings, evidence bank, and tracker are never changed by an update, except where a note below says a setting is updated (after a backup).

## Next release
(Rename this heading to the version number when you tag the release.)

**New**
- **Workable boards.** A company whose jobs are on Workable can be followed like the others. Add it in setup or on the Companies page with its careers page or board link, and the daily check reads its board every day.
- **Pay from Ashby and Lever boards.** When a company posts a salary range in its board's own pay field, the kit reads it, so those postings stop showing pay as "Not posted". A row already in your tracker gets its pay on the next full run and is scored again in that run.
- **The computer stays awake while a run works (Mac).** A run asks macOS to hold off sleep until it ends, for 20 minutes at most, and gives the request back when it's done. A run that a sleeping laptop stretched over hours used to stop partway. `agent.KEEP_AWAKE_MINUTES` sets the limit, and 0 turns it off.
- **A warning when the full run keeps not finishing.** If two days go by with no full run that ended cleanly, the kit tells you once and the digest says so until one does.
- **Rows that turn Strong fit in a rescore are in the digest.** A row already in your tracker that a rescore turns Strong fit gets its own section at the top of the day's digest.
- **A firm line for years asked (optional).** Set `fit_scoring.YEARS_FIRM_OVER` to a number of years, and a posting that asks for that many years or more over what you can claim is Poor fit (left open) instead of one missed requirement.
- **Rows tied at a cap get an order.** Several rows can read the same score under one cap (69, say). The kit now keeps each row's score before the caps, less any age deduction, in a new Uncapped Score column, and the Applications page sorts rows with the same fit by it, so the closest one comes first. The built-in tracker has the column; with Notion, add a Number column named Uncapped Score and the next full run fills it.
- **Undecided rows can expire (optional).** Set `agent.EXPIRE_DAYS` to a number of days, and a row you haven't marked Applying or Passed closes that many days after the kit added it, with "Expired" and the date at the front of its reason. Rows you decided, are drafting, or wrote your own reason on are never touched, nothing expires in the first week after you turn it on, and the digest lists good fits three days before they go. Marking a row Applying brings it back.
- **A cap for pay under your target (optional).** Set `cap` in `fit_scoring.PAY_UNDER_TARGET`, and a posting that pays at least your floor but under your target is capped there unless nothing required is missing and you marked the company Pursue. With `"outside_lane": "hide"` and a lane set, such a posting outside your lane is Poor fit (fit scoring 4.7).
- **A flag when a row's location is in doubt.** Some job sites list a role as "Remote - Anywhere" while another copy of the same role names a country you don't work from. When every copy that passed the location check named no place and another copy names somewhere else, the row gets one "Location in doubt" line in Role Red Flags, saying where each copy came from, and stays open so you can check. Good fits are listed in the day's digest. A flag you delete stays deleted.
- **Alerts through your own app (Mac, optional).** Set `app.notifier_app` to an app that posts notifications, and the kit's alerts carry its icon. If the app is missing or fails, the kit's own alert is used.
- **Each job site's terms, in one place.** SOURCES.md says what each site's terms say, with the date they were read, and how the kit follows them. Setup's How it runs step and the README remind you of your part: don't schedule more runs than the defaults, don't share or republish the listings, and don't add sites that ask not to be read by tool.

**Changed**
- **Job sites are asked no more often than they ask.** Remotive, Himalayas, and We Work Remotely are read once a day, by the morning run, and the quick checks during the day skip them. The weekly skills watch counts the morning run's postings instead of asking every site again, and the check that you're online before a run no longer asks Remotive.
- **We Work Remotely postings keep their link, not their text.** We Work Remotely's terms bar saving its listings, so the kit scores each posting while it reads the feed and keeps the title, company, location, date, pay, and link. The score's reasons point you to the posting instead of quoting it. Text an earlier version saved is removed on the first full run (an open row is scored once more from it first).
- **A site that says "too many requests" is left alone until the next run.** The run log says so in one line. With Notion as your tracker, a "too many requests" answer from Notion is waited out for as long as Notion asks, and then the change is tried again.
- **Workday boards are no longer read.** Workday's terms bar robots and data mining on its sites and its APIs, and a company's Workday job board loads its jobs from those APIs, so the kit stops reading them, even ones you turned on. A company on Workday is one to check by hand, and its open rows stay as they are. Links to LinkedIn and Workday are never opened either: when you add one of those postings, paste its text too.
- **Stretch rows follow where you said you'd work.** If you turned on stretch rows (`fit_scoring.STRETCH`) and you accept hybrid or onsite work, those postings now count without a second switch. For a remote-only search nothing changes, and if you set `remote_only` yourself, it stays as you set it.
- **The day's full run is made up the same day.** When the scheduled full run slept, was skipped, or stopped partway, the first run after the following hour runs as the full run, so the day's rescoring and stale close don't wait for the next morning. A full run that stopped partway no longer counts as the day's full run.

**Fixed**
- **A years range counts from its low end.** "7-10 years" asks for 7, not 10, so a range no longer reads as a requirement you miss (fit scoring 4.6; open postings are rescored on the first full run).
- **A company nobody has researched scores as unresearched.** A company row the kit made on arrival, with nothing filled in yet, scored a few points more than no row at all. Both score the same now and say "no company research yet".
- **A Poor fit row reads Poor fit.** An open row marked Poor fit (by the kit or by the daily refresh) is set to 4.9 and Tier C on every full run, so it no longer sorts with the good fits. The verdict and your notes are left as they are.
- **One row per role from We Work Remotely.** Some of its items name a company as "<Company> Job Board". That copy became a second row beside the company's own; the name is read as the company now.
- **A LinkedIn alert with a long title keeps its company.** When a title wrapped onto a second line, the second half was read as the company and the company as the location, so the role was left out.
- **A travel statistic is no longer read as a travel requirement.** A line such as "60% of our customers are travelers" or "travel bookings grew 40%" could leave a posting out as if the job needed that much travel. Now a percent counts only when the posting words it as travel you'd do ("travel up to 25%", "10-15% travel"), and a range counts as its high end (fit scoring 4.5; open postings are rescored on the first full run).
- **"Remote" somewhere else is no longer shown as remote for you.** A posting listed as "Brazil - Remote" or "Remote (Poland)" is left out unless that place is one of yours, and a posting that lists several places ("Remote, United Kingdom; Remote, United States") is kept when one of them is. The places you work from are still yours to set (`agent.US_LOCATION_KEYWORDS` in SETTINGS.md).
- **The whole Lever posting is read.** Lever postings were scored on their opening paragraphs only, so their requirements and pay were missed. The lists and the closing section are read now, and rows already in your tracker catch up on the next full run.
- **A job board the kit can't read no longer fails every day.** A company whose careers page points at a kind of board the kit has no reader for is added as one to check by hand. Before, it was added as a board, failed on every run, and raised a notification after three days.

**Behind the scenes**
- A company board that was listing postings and answers "not found" on every run of the day is named in the run report the same day, instead of after three days.
- The run report's "not verified" note follows the same rule as the check that closes old postings, so rows from job sites and LinkedIn links are no longer named.
- A Tier C row is named for research spend only when it was screened on or after the day it dropped to Tier C.
- A run that slept and lost its turn to a newer run no longer runs the end-of-run checks against its old fetch.
- A "checked by hand" mark quiets only a board read from a feed.
- Remotive requests carry the kit's name, like every other request.
- A board lookup made while a job board was asking the kit to slow down isn't remembered as "no board found", so that company is looked up again later.

## 0.4.0

**New**
- **The digest covers the whole day.** Every run, quick ones too, adds what it found, so the digest no longer says "0 new matches" on a day the quick runs wrote rows.
- **You're told when the computer missed a day of runs.** If a whole day of scheduled runs went by with none of them running (the computer was off or asleep), the next run says so once, with a notification and a line at the top of the digest.
- **Optional stretch rows.** In `fit_scoring.STRETCH` (off unless you set a pay line), a posting missing exactly two requirements that pays at least your line, and is known to be remote, is shown as "Possible fit, stretch" instead of sinking with the Poor fits. Applying is still not recommended, and the label says so.
- **Optional lane bonus.** In `fit_scoring.LANE` (off unless you set points), a posting in a kind of work you most want (by the company's field, its title, or two or more of your lane phrases) earns a few points before the score caps.

**Changed**
- **Capital words on your never list count only in capitals.** In setup, "Never show me titles with these words" now treats a short word typed in capitals, such as IT or QA, as that word only. "IT Data Analyst" is left out; "Data Analyst, Make It Count" isn't. Every other word on the list matches in any capitalization, as before. The Try a title box follows the same rule.

**Fixed**
- **"No direct reports" no longer reads as a people-manager role.** If you skip roles that manage people, a posting that says "no direct reports", "will not have direct reports", or "people management is not required" is no longer left out. Player-coach roles, and roles with a team that reports to you, now count as managing people; your settings are backed up, then updated on the next run.
- **"First line of defense" isn't defense work.** If "defense" is on your list of industries you won't work in, the risk wording banks use ("first line of defense", "three lines of defense") no longer drops or closes a posting. Defense work still does.
- **An old posting's tier follows its score.** Since old postings started losing points for age, a posting could drop below a newer, lower-tier one and still show the higher tier. Now the tier is set after the age deduction. The fit label still never changes because of age (fit scoring 4.4; open postings are rescored on the first full run).
- **One run at a time.** When the computer wakes and several scheduled runs start together, the second one now waits or steps aside, so one posting can't get two or three rows in your tracker.
- **A hanging job board can't hold up the run.** Each board gets 90 seconds and each source 10 minutes, counted from its own start, and every fetch uses the same timeout. Before, one slow board could hold the whole check for many times its budget.
- **A job-site copy of a posting you already have is not new.** When a job site lists a posting that the company's own board listed weeks ago, the company's posting is checked in its place, with its own link and date, so it isn't written as a fresh posting at the top of your list.
- **A Possible fit from the daily refresh no longer sorts above your Strong fits.** When the daily refresh reads a requirement the keywords missed and turns a Strong fit into a Possible fit, the row's score is capped the way one missing requirement is, and its breakdown calls it a near miss.
- **Rows with no Pay Basis get one.** A row made by hand, or before the kit wrote Pay Basis, is filled in on its next rescore (Base, or Not posted).
- **A hiring or benefits line about military service no longer hides a posting.** If your list of industries you won't work in has "military" or "defense", lines such as "including military members and their spouses", "military leave", or "military service" no longer drop a posting or close it. Postings about defense work still do.
- **One more kind of repost is left out.** A job-site copy that opens "(a staffing firm) is collaborating with (the employer) to connect them with exceptional professionals" is a reposter's copy, so it's left out like the others, and an open copy in your tracker is closed unless you marked it Applying or Passed.
- **One passing mention of a domain word no longer hides a posting.** A word on your list of technical domains to avoid now leaves a posting out when it's in the job title, or when the description uses it at least twice. A single "you'll work with the X team" line doesn't count.

**Behind the scenes**
- When the daily check leaves out a posting with one of your job titles, its log says why, including the word that left it out.
- The run report lists every row id of a duplicate in full, skips a row you closed by hand when it checks closes, notes a small board that has shown nothing for two weeks, and a failure email that didn't send goes out with the next run.
- The tracker snapshot ends each row with its row id.
- Company names are tidied up in a way that can't stall on a very long, odd name typed into setup. Which names match each other is unchanged.

## 0.3.0

**New**
- **Start from the resume you have.** Setup step 6 keeps a copy of your current resume in your Job Search folder. In Start Here, Claude reads it, checks every bullet against the kit's guidelines (what you did, what it caused, why it mattered), suggests a tighter wording where everything is already there, and asks you a question where a result or a reason is missing. Your stories and fixed facts (jobs, dates, education) start from it instead of a blank page. Nothing is added to your evidence bank until you approve it.
- **The kit follows companies on its own.** When a job site turns up a posting that fits you, the daily check finds that company's own job board and reads it every day from then on. It only follows a board it can confirm is that company's, and you can stop any of them on the Companies page or turn this off in setup.
- **Companies to follow closely.** In setup, type the names of the companies you'd most like to work for. The kit finds each one's job board (no careers link needed), and every new opening there on your title list is called out, whatever its fit score.
- **Company research.** Say "research my companies" to Claude. It looks up the companies you follow closely and the ones with a top-fit posting, shows you what it found with links, and saves only what you approve. It never opens Glassdoor or other review sites.
- **SmartRecruiters boards** are read alongside Greenhouse, Lever, Ashby, and Workday.
- **A board that goes quiet is called out.** If a company you follow stops listing jobs on its board for three days after listing five or more (it has usually moved to another job site), or its board fails on every check, you get one notification and a banner on your tracker.
- **Workday postings come with their details.** For a Workday board you turned on, each posting on your title list is read in full: the description, the pay range in it, and the real posted date. A Workday careers link now gives the kit the board's full address, so the board can be read once you turn it on.
- **A cover letter that repeats the resume is flagged.** The checker compares a letter with the resume beside it and flags any run of four or more words they share. The letter says why; the resume says what.

**Changed**
- **Setup explains itself.** Step 1 says how job titles are matched, with examples, and has a Try a title box that shows what the daily check would do with any title. Step 3 explains what "industries you won't work in" means, with examples, and says it's optional. Step 5 lists every place the kit looks.
- The privacy page says what's new in what goes out (boards the kit finds, and company research), so setup asks you to confirm it once more.
- In Claude Code, a web search in your Job Search folder now asks you first instead of being refused, so company research can run. Opening web pages there is still off.
- **Old postings sink.** A posting open more than 60 days loses 10 points, and one open more than 90 days loses 15, even when its score is capped. Its fit label doesn't change because of age. Your settings are backed up, then updated on the next run, and open postings are rescored on the first full run (fit scoring 4.3).
- **An abbreviation the posting uses is fine.** The checker keeps an abbreviation on your spell-out list when the saved posting uses it too.

**Fixed**
- **Reposters are not employers.** More reposter sites are on the kit's list, a posting from a job site that never names the employer ("for our client, we are seeking") is left out, and copies like that already open in your tracker are closed unless you marked them Applying or Passed.

## 0.2.0

**New**
- **Health page.** One screen on the tracker that shows how the search is going: applications in progress, interviews, applications sent by week against your own weekly target, what needs you today, and whether drafts are taking fewer rounds over time.
- **Skills watch.** Once a week the kit ranks the skills the postings in your search ask for, with your own status on each (Skilled, Partial gap, or Gap) and the change since last week. You edit the list on the Skills page.
- **Tailoring table.** Every resume draft from the Claude plugin comes with a table: each requirement in the posting, the resume line that answers it or "honest gap", and a count.
- **Work column.** The tracker shows Hybrid or Onsite when a posting clearly says so. Before, it only ever showed Fully Remote.

**Fixed**
- Benefits, time off, and equal-opportunity lines are no longer read as requirements, or as a reason to rule a job out. The first full run after this update reads closed postings again and reopens any that were closed for that reason; the digest lists them.
- A requirements heading with more words on its line ("What You Bring To The Team") is read as a heading, so its items count.
- Remote with a catch also covers wording like "not remote-only" and required in-person sessions.
- A posting that drops off a company's public list but still opens stays open, marked Unlisted.
- The weekly skills report runs. Before, the daily run looked for it in the wrong folder.

**Changed**
- Setup assumes no field. Job titles, experience wording, and the rule about managing people come from your own answers.
- Finished resumes and cover letters are Word files (Word can save a PDF copy).
- Two optional scoring rules and one job feed that never worked are gone. Your settings are backed up, then updated on the next run.
- Open postings are rescored on the first full run (fit scoring 4.2).
- The installer is named `JobSearchKit-Setup.exe` in every release, and the README starts with how to install it.

**Behind the scenes**
- The tests run as three made-up people, every pull request builds the installer and installs it on a clean Windows machine, and a beta release can be tried by hand before anyone's kit updates to it.
- Bundled packages are up to date.

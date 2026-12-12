# Partner Report Review

**Problem:** Sensitive records (Track A: monthly partner reports)
**Built at:** Houston Claude Code Impact Lab, December 12, 2026

## In one line

The Programs Manager uploads the month's partner reports to Claude and, in minutes, gets the reports that look wrong, the reason for each, a question for each partner, and reminders for partners who haven't reported.

## Who it's for

**The Programs Manager at Montgomery County Food Bank**, who owns and runs this tool. The Programs Facilitator and Senior Manager of Programs use its output too.

Today, about 90 partners report each month: households, people, ages, veterans, ethnicity and people by ZIP code. Staff check every report by eye, comparing households with people and ZIP totals with the total, and chase missing reports by text, email and phone, all before totals go to leadership on the **8th**. A typo like 189,400 for 1,894 can slip through and end up in the numbers leadership and Houston Food Bank see.

With this tool, the Programs Manager starts the week with a short list: the 12 reports that need a look out of 90, why each one was flagged, and a drafted question for each partner. The hours go into following up, not hunting for problems.

## What it does

Staff upload the monthly report export (CSV) to Claude and say *"Review this month's partner reports."* A check script runs 15 checks on every report. Claude then walks staff through each flagged report in plain English: what's wrong, the numbers, a possible cause, what to check, and a draft question for the partner. **It never fixes a number, suggests a "right" value, or sends anything.** A person checks every flag.

## How to try it

**As one plugin in the Claude desktop app (no API key):**

1. Download [`dist/mcfb-reports.zip`](dist/mcfb-reports.zip).
2. In the Claude desktop app, click **+**, then **Plugins**, then **Manage plugins**, and upload the file.
3. In a chat, click **+** and attach the CSVs from `data/`.
4. Click **+**, then **Plugins**, then **mcfb-reports**, and pick **monthly-reports-menu**. Claude asks whether to check the reports, see who hasn't reported, or both.

The check scripts run inside Claude, so code execution may need to be turned on in Settings. The plugin leaves out the people count, so visit data is never uploaded. After changing a skill, run `py tools/build_plugin.py` to rebuild the zip, then upload it again.

**Or add just the review skill:**

1. Add the `partner-report-review` skill to Claude: upload the `.claude/skills/partner-report-review/` folder as a skill. If skills aren't available, make a Claude Project, paste `SKILL.md` into its instructions and attach the script.
2. Start a chat and upload the CSVs from `data/`:
   - `p4a_partner_reports_nov.csv` (required)
   - `p4a_partner_reports_nov_by_zip.csv`, `p4a_expected_reports_nov.csv` and `shared_partners.csv` (optional; each turns on more checks)
3. Type: **"Review this month's partner reports."**
4. Read the overview, then say **"next"** to go through each flag. Ask *"why is this flagged?"*, *"show only the ZIP problems"* or *"draft all the partner questions."*
5. Say **"export"** to get `flagged_errors.csv`/`.xlsx` (with a blank `staff_note` column), `partner_questions.md` and a short summary for leadership.

**Count people once (Claude Code on the staff computer, so visit rows stay there):**

1. Open this folder in Claude Code.
2. Say: **"How many different people did we reach by ZIP code in data/p4a_visits_deidentified.csv?"**
3. Claude runs the count script and shows ZIP totals. You get `unique_people_by_zip.csv`.

Don't upload the visit file into a chat.

**For developers (Claude Code or the command line, standard-library Python only):**

```
py .claude/skills/partner-report-review/scripts/check_reports.py ^
  --reports data/p4a_partner_reports_nov.csv ^
  --by-zip data/p4a_partner_reports_nov_by_zip.csv ^
  --expected data/p4a_expected_reports_nov.csv ^
  --partners data/shared_partners.csv ^
  --out output/flagged_reports.csv

py .claude/skills/unique-people-by-zip/scripts/count_people.py --visits data/p4a_visits_deidentified.csv --zips data/shared_zip_codes.csv --out output/unique_people_by_zip.csv

py tests/run_tests.py            # 112 regression tests
py tests/eval_consistency.py     # fresh Claude sessions must match the script
```

(Use `python` instead of `py` on Mac or Linux, and `\` instead of `^` for line breaks.)

## What came out on the November sample

**In:** 90 November reports, ZIP rows, the list of who owed a report, and the partner list.

**Out:** *"I reviewed 90 November reports: 6 likely errors, 6 worth a look, 78 look fine. 3 partners haven't reported."* Then one card per flag, for example:

> **#1 · R30113 · P-014 · Likely error**
> **What's wrong:** Total people is 189,400, but the age groups add up to 1,894. This one problem also explains: the ethnicity groups don't match; the ZIP rows don't match; the totals look out of proportion.
> **Possible cause:** Total people is far larger than every breakdown: possibly extra zeros in the total.
> **What to check:** total people vs the age, ethnicity and ZIP numbers
> **Question for the partner:** "Your November report shows 189,400 people served, but your breakdowns add up to 1,894. Can you check the total?"

It also drafts reminders for the 3 partners who owe a report (P-010, P-061, P-081).

**Count people once, in:** 11,874 de-identified visits, September to November, from 19 Link2Feed partners.

**Out:** ZIP totals. In November, 1,814 different people made 3,963 visits (193 more visits were anonymous and can't be counted as people). Over the three months, 2,600 different people.

**What a person still decides:** whether each flag is a real error, what the right number is (only the partner can confirm it), whether to send each drafted question or reminder, and when the totals are final.

## What's real and what's faked

**Works today:**

- **The report checker:** 15 checks (C01–C15) on every report:
  - Households vs people.
  - Ages and ethnicity that don't add up.
  - Veterans vs adults.
  - ZIP totals, and ZIPs outside the 21-ZIP service area.
  - Extra-zero typos and sizes out of line for the site.
  - Missing fields, percentages over 100, duplicates.
  - Reports that weren't owed, late reports, numbers that look estimated or copied, and holiday or out-of-month distribution dates.
- **The November sample:** all 15 planted mistakes are caught, with 0 false alarms.
- **Who hasn't reported:** compares what was owed with what came in, and drafts a reminder for each missing partner.
- **Consistent results:** the script decides every flag, so the same files always give the same flags. 112 regression tests (including one planted mistake per check) and a consistency eval that runs fresh Claude sessions and checks that each shows exactly the script's flags.
- **Guardrails:**
  - Treats cell text as data and reports instruction-like text instead of following it.
  - Escapes formulas in the CSV export so Excel won't run them.
  - Approved per-partner exceptions (`reference/exceptions.csv`) need an `approved_by`.
  - Refuses to "fix it", "mark it done" or "send it".

- **Count people once:** different people per ZIP code, each person counted once even across partners. Counts under 5 show as `<5`.

**Limits of the people count:**

- It covers only the 19 Link2Feed partners in the visit file. The 71 November reports from forms can't be de-duplicated.
- The spreadsheet column "People who signed in" counts each person recorded at a visit once. "Everyone in their homes" adds their household members, about 6,001 for November, and is an estimate. Food bank staff need to say which number they mean.

**Not built yet:**

- **Comparison with Link2Feed partners' Sep and Oct visit data.**

**Data:** All data is invented sample data from the event repo, in `data/`. No real records were used.

## How it works

The design separates **deciding** from **explaining**:

- **`scripts/check_reports.py`** (standard-library Python) decides everything:
  - Validates the files: expected columns, numbers that parse, a single month.
  - Runs all 15 checks and sets each verdict and severity.
  - Writes the card text, the CSV export and the partner questions.
- **`SKILL.md`** tells Claude how to present those results. Claude shows the cards word for word, answers questions using the rulebook (`reference/rules-and-errors.md`) and collects staff feedback about the tool. **It can't add, drop or re-rank a flag,** which is why two runs on the same file always show the same problems.

The people count works the same way: `count_people.py` does all the counting and prints totals only, and Claude explains them.

Improvements go through a feedback loop:
1. Triage each staff report of a false alarm or a miss.
2. Change a check, or add an approved exception.
3. Rerun the tests and the consistency eval.
4. Log it in `reference/feedback-log.md`.

## Data handling

- **What reaches Claude:** only the files staff choose to upload: partner report rows by `partner_id`, with totals by age, ethnicity, veterans and ZIP code. These are partner business records and totals, which MCFB's rules allow. No names, contact details, benefits or health information.
- **What stays local:** **visit-level data (`p4a_visits_deidentified.csv`) is never uploaded.** The people count runs in code on the staff member's machine. Claude sees only the ZIP totals the script prints, with counts under 5 shown as `<5`.
- **No API key, no integrations:** the tool has no credentials for Airtable or Link2Feed and can't write to them. Everything it produces is a draft or a flagged list for staff.
- **Audit trail:** in this upload design, what Claude saw is exactly the files uploaded to that chat. An API version would write every payload to `output/sent_to_claude.jsonl`.
- **Owner:** the **Programs Manager** owns and runs the tool. Approved exceptions record who approved them.
- **A real rollout would need:** an agreed list of which exports staff may upload, a named owner, and (for any API version) API keys managed by MCFB.

## What the food bank would need to use this

- **An export:** the monthly partner reports as CSV from Airtable (and Link2Feed), with the same columns as `p4a_partner_reports_nov.csv`. Optional: people by ZIP, who owed a report, and the partner list with `families_per_week`.
- **How often:** about once a week from the 1st to the 8th, as reports come in.
- **Who runs it:** the Programs Manager, in their existing Claude account with the skill added.
- **What has to be true:**
  - Programs leadership agrees which files may be uploaded.
  - Someone approves per-partner exceptions.
  - Staff send staff-note feedback to whoever maintains the skill, so false alarms get fixed.

## What we'd build next

1. **The ZIP-level file due to Houston on the 15th:** combine the people count (Link2Feed partners) with the ZIP rows from form reports, once staff say whether Houston wants people or visits.
2. **Month-over-month checks:** compare each partner with its own previous months, including Link2Feed partners' Sep and Oct visit data.
3. **Feedback tracking for all three skills:** today only the report review collects staff feedback (`feedback_for_the_tool.md`) and has an exceptions file. The next step is a feedback step in the follow-up and people-by-ZIP skills, one shared log with a `Skill:` tag on each entry, and a CSV register (skill, item, outcome, who decided, change, test).

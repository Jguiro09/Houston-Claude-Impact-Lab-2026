# How to run it

**As one plugin in the Claude desktop app (no API key):**

1. Download [`dist/mcfb-reports.zip`](../dist/mcfb-reports.zip).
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

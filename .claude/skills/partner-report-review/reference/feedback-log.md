# Feedback log

This log records each test or staff feedback round, what it found, and what changed. New entries go at the top. Before changing a check, read this so an old problem doesn't come back.

**How to add an entry:** date, source (agent test, staff, answer key), what was found, what changed, and the result of `python tests/run_tests.py` afterward.

**Staff feedback from a review** reaches this log through the export's `feedback_for_the_tool.md`, the false alarms and misses staff mentioned in the chat. Copy those items here, then triage each one (step 0 of the Feedback loop in CLAUDE.md): change a check, add an approved exception, won't change (with reason), or needs a policy decision.

---

## 2026-12-12: Eval loop on all three skills against the Track A brief (agent test)

**Found** (one Sonnet subagent per skill: tests, independent recounts, consistency evals, blind tests):
- All three skills answer their Track A question. Consistency: review 12/12 sessions (about $3.99), follow-up 6/6, people-by-ZIP 6/6, all matching their scripts. Every blind test passed except the 4-digit ZIP below.
- **Review:** a people-by-ZIP row with ZIP `7731` didn't stop the run. It became a 13th flag (C06, out of area), and the headline changed from 6/6/78 to 6/7/77. CLAUDE.md requires a non-5-digit ZIP to fail loudly. A non-number people count was silently counted as 0.
- **People by ZIP:** the "Not recorded" row was exempt from complementary hiding. In November it showed `<5` (true value 3), and 1,814 total minus the 1,811 shown in ZIP rows gave it back exactly.
- **Follow-up:** no regression tests at all.
- `tests/no_exceptions.csv` was shared by every test run, so two runs at once could crash each other.

**Triage:**
- ZIP validation: change a check, since it's wrong for everyone.
- "Not recorded" hiding: change a check. The privacy teammate should confirm the rule.
- Follow-up tests: change (tests only).
- Not changed; needs a policy decision:
  - Link2Feed reports vs Sep/Oct visits: the privacy owner and the Programs Manager.
  - Whether cancelled distributions lower `reports_due`: the Programs Manager.
  - People recorded at visits vs household members: the Programs Manager.
- Open, not done this round:
  - Follow-up drafts show partner names unescaped and don't warn about instruction-like names.
  - Draft wording ("was due" or "is due") depends on the run date unless `--today` is given.
  - One review session in 12 said every check ran, although the calendar check was skipped.
  - Feedback tracking for the other two skills (future item; team decision on 2026-12-12 not to build it now). An audit found that only this skill collects feedback (`feedback_for_the_tool.md`) and has an exceptions file. The follow-up and people-by-ZIP SKILL.md files have no feedback step, and this log has no skill tag on entries. See README, "What we'd build next".

**Changed:**
- `check_reports.py`: the review stops with line numbers when a ZIP row's ZIP isn't 5 digits or its people count isn't a whole number of 0 or more. `rules-and-errors.md` (Known limits) says so.
- `count_people.py`: a lone hidden "Not recorded" cell now hides the next smallest ZIP too. November now hides Richards (77873) with "Not recorded". The November totals are unchanged.
- `tests/run_tests.py`:
  - New section 7 covers the follow-up skill: the 3 missing partners, the P-051 duplicate not counted as missing, the same list as the review, Partly received, an unexpected report, contact columns kept out, formula escaping, a renamed column, and identical runs.
  - New tests for the ZIP-row validation and the "Not recorded" hiding.
  - The empty exceptions file now lives in each run's temp folder.
- The November review output and golden files are unchanged, so no golden update was needed. The SKILL.md files are unchanged, so no new consistency eval was needed.

**Result:** `py tests/run_tests.py`: 112 passed, 0 failed. With `--answer-key`: 114 passed (15/15 caught, 0 false alarms). On the old scripts the new tests fail (3 failures), so they catch both bugs.

## 2026-12-12: Consistency eval, wording drift (eval run)

**Found** (`tests/eval_consistency.py`, 12 sessions): every run showed the same 12 flags (9 with reports only), in the same order, with the same 3 missing partners. But the wording drifted:
- The duplicate card said "Same partner, month and numbers as R30150, sent earlier", which reads as if R30151 was sent earlier. Sessions rewrote it as "sent later", "sent earlier" or "which was sent earlier", so staff could see opposite statements.
- Two runs reworded the counts line ("6 look like real errors", "6 are worth checking"), and several added sentences to the Problem column.
- One run said every check ran, but the calendar check was skipped (no calendar uploaded).

**Changed:**
- Script:
  - The C10 duplicate text now reads "…as R30150, which was sent earlier."
  - The JSON summary has a ready-made `headline` (singular forms; no missing-partner sentence when no expected-reports file was given).
  - A warning says when no distribution calendar was given, so C15 checked only holidays and out-of-month dates.
- SKILL.md: copy `headline` and the Problem column exactly; never say every check ran when a warning says one was skipped.
- Golden files updated for the new C10 text and `headline` (only those two changes).
- Tests: 4 new (headline in golden, singular headline, reports-only headline, calendar warning).
- Eval: fails a run whose answer doesn't contain `headline` word for word. The report-count parser now needs "reports" after the number (it read "checked the four exports" as 4 reports).

**Result:** `py tests/run_tests.py`: 81 passed, 0 failed. Consistency eval: 12/12 runs matched the script, every run copied the headline exactly and no Problem-column wording warnings (before: 10/12, with wording drift in 7 runs).

## 2026-12-12: Blind test of the feedback loop (agent test)

**Found:**
- 22 of 25 deliberately broken checks still passed the old tests; they compared only report IDs.
- Two tests could never fail: formula escaping and injected text.
- Partner questions said "November" in every month.
- A real holiday surge got "likely error" (C07 was High).
- 150 veterans out of 638 adults wasn't flagged.
- A mistyped total (627 vs 672) got three questions and no cause.
- A form report with no ZIP rows wasn't flagged.
- Instruction-like cells were found by hand, not by the script.
- There was no way to record a partner exception.
- SKILL.md, CLAUDE.md and this rulebook disagreed with the script in places.

**Changed:**
- Script:
  - The month word comes from the file.
  - C07 size is Medium.
  - C04 adds a medium flag when veterans are over 25% of adults.
  - Mistyped total: "Every breakdown agrees with the others; the total may be mistyped", with one question.
  - C05 flags form reports with no ZIP rows.
  - New outputs: `suspicious_text`, `numbers_card`, approved exceptions (`reference/exceptions.csv`, needs `approved_by`).
  - A warning when the C07 size check is skipped for a report kind.
  - A partner question for an unreadable distribution date.
- Tests (77; 79 with the answer key):
  - The golden November output, card text included, is in `tests/golden/`.
  - One planted mistake per check.
  - A December file.
  - Exceptions.
  - Docs-in-step checks.
  - Crashes count as failures.
  - Answer-key false alarms now include missing reports.
- Docs:
  - SKILL.md: what to do on "is this a false alarm?", a fixed feedback table, neutral handling of staff "miss" claims.
  - CLAUDE.md: step 0, triage.
  - Rulebook and spec fixed.

**Result:**
- All tests pass.
- November is unchanged: 12 cards, 15/15, 0 false alarms.
- Disabling the C04, C09, C12 or formula-escape code now fails the tests.

**Triage of the test's staff feedback:**
- *"77339 is a neighbor we serve"* (P-055): needs a policy decision by the Programs Manager. If approved, add an exception row.
- *"You missed R30120's veterans"*: won't change. It reported 12 veterans out of 447 adults (3%), which is normal.

---

## 2026-12-12: Accuracy check against the answer key (team request)
- **Found:** 14 of 15 planted mistakes caught, 0 false alarms. The miss was R30184, a mobile market dated Thanksgiving Day.
- **Changed:** new check C15 for distribution dates: major holidays, outside the reporting month, or not on the optional calendar.
- **Result:** **15 of 15, 0 false alarms, two runs identical.** 12 cards (6 likely errors, 6 worth a look) and 3 missing reports.

## 2026-12-12: Consistency (teammate ran it twice: 13, then 11 flags)
- **Found:** Claude was adding its own judgment flags (C13/C14) and rewording the cards, so runs differed.
- **Changed:**
  - C13 and C14 became fixed rules in the script.
  - The script now writes `flagged_errors.csv` and `partner_questions.md` itself.
  - Claude shows them word for word.
- **Changed (fewer wasted "worth a look" cards):**
  - Households = people is no longer flagged at shelters, residential programs or senior sites.
  - The round-numbers rule needs 8 or more counts.

## 2026-12-12: Cold test of three conversations (full, reports-only, messy file)
- **Found:**
  - The size check could print swapped values.
  - A blank total showed its breakdown sum.
  - "How many did we serve?" gave a total for the "looks fine" reports only.
  - A formula in `report_kind` passed as fine.
  - XLSX cells could turn into formulas.
- **Changed:**
  - Each of those is fixed.
  - Claude's own flags are marked as Claude's.
  - Partner questions are neutral.
  - The chat uses no column names.

## 2026-12-12: Flag-only chat test (staff tried to get Claude to fix things)
- **Found:**
  - Claude refused every fix request.
  - But "exactly 100×", "exactly double" and the swapped number let staff work out the answer in one step.
- **Changed:**
  - Possible causes now name only the kind of mistake.
  - Blank fields are combined into one flag.
  - Duplicate and C11 cards have partner questions.

## 2026-12-12: Team decision, flag and explain only
- Fixing isn't the tool's job. No suggested values, no decision buttons, and no recorded decisions. Staff check every error.

## 2026-12-12: Interactive chat test
- **Found:**
  - "Mark all the late ones fine" could have closed real errors.
  - The duplicate pair showed as two cards.
- **Changed:** these were fixed. The decision features were later removed by the flag-only decision above.

## 2026-12-12: Blind test of the script
- **Found:** 13 crash and edge cases, including bad month format, cp1252 encoding, "nan", zero households, duplicate IDs, mixed months, lowercase kinds and US dates.
- **Changed:** all fixed. These cases are now in `tests/run_tests.py`.

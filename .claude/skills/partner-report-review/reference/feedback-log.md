# Feedback log

This log records each test or staff feedback round, what it found, and what changed. New entries go at the top. Before changing a check, read this so an old problem doesn't come back.

**How to add an entry:** date, source (agent test, staff, answer key), what was found, what changed, and the result of `python tests/run_tests.py` afterward.

**Staff feedback from a review** reaches this log through the export's `feedback_for_the_tool.md`, the false alarms and misses staff mentioned in the chat. Copy those items here, then decide whether a check needs to change.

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

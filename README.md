# Partner Report Review

**Team:** MoCo
**Problem:** Sensitive records (Track A: monthly partner reports)
**Built at:** Houston Claude Code Impact Lab, December 12, 2026

## In one line

The Programs Manager uploads the month's partner reports to Claude and, in minutes, gets the reports that look wrong, the reason for each, a question for each partner, and reminders for partners who haven't reported.

## Who it's for

**The Programs Manager at Montgomery County Food Bank**, who owns and runs this tool.

About 90 partners report each month. Today staff check every report by eye and chase the missing ones, with totals due to leadership on the **8th**. A typo like 189,400 for 1,894 can slip through.

## A month with the tool

*An example using invented November data.*

- **Fri, Dec 4:** the Programs Manager uploads the report exports to Claude. Instead of 90 reports to read, there are 12 to look at, plus 3 partners who haven't reported.
- **Same day:** they decide which flags are real and send the questions and reminders themselves.
- **Mon, Dec 7:** partners answer. Staff correct Airtable, export again and rerun the review.
- **Tue, Dec 8:** totals go to leadership, then Houston Food Bank's survey by the 10th.

## What it does

A script runs 15 checks on every report. Claude explains each flag in plain English, with what to check and a question for the partner. It drafts reminders for missing partners and counts different people by ZIP code. **It never fixes a number or sends anything.**

One flag from the sample:

> **R30113 · P-014 · Likely error**
> Total people is 189,400, but the age groups add up to 1,894.
> *Question for the partner:* "Can you check the total?"

## How to try it

1. Download [`dist/mcfb-reports.zip`](dist/mcfb-reports.zip).
2. In the Claude desktop app, click **+**, **Plugins**, **Manage plugins**, and upload it. No API key needed.
3. Attach the CSVs from `data/`, then pick **mcfb-reports**, **monthly-reports-menu**.

**The ZIP code people count is not in this plugin for now.** It reads the visit file, which is never uploaded. Run it in Claude Code on the staff computer: see [how to run it](docs/how-to-run.md).

## What's real and what's faked

**Works today:**

- All 15 planted mistakes in the November sample are caught, with 0 false alarms.
- 3 missing partners are found, with a drafted reminder for each.
- 1,814 different people counted in November (3,963 visits; 193 anonymous visits not counted as people).
- 112 regression tests. The same files always give the same flags.

**Faked or stubbed for the demo:**

- All data is invented sample data in `data/`.
- CSV files stand in for Airtable and Link2Feed exports. Nothing connects to either.
- Reminders and questions are drafts. Nothing is sent.

**Limits:** the people count covers only the 19 Link2Feed partners in the visit file. The ZIP-level file due to Houston on the 15th is still done by hand.

## How it works

The script decides; Claude explains. Claude can't add, drop or re-rank a flag.

**Key:** 🟨 staff · 🟦 script (code) · 🟧 Claude

**Report review and reminders**

```mermaid
%%{init: {"themeVariables": {"fontSize": "20px"}}}%%
flowchart TD
    A["<b>1. Staff</b><br/>upload the CSV exports"]:::staff
    B["<b>2. Script</b><br/>decides what to flag"]:::script
    C["<b>3. Claude</b><br/>explains each flag"]:::claude
    D["<b>4. Staff</b><br/>check, then send"]:::staff
    A --> B --> C --> D
    classDef staff fill:#FFE8A3,stroke:#8A6100,stroke-width:2px,color:#111
    classDef script fill:#CFE3FF,stroke:#1D4F91,stroke-width:2px,color:#111
    classDef claude fill:#FFD9C7,stroke:#A0431C,stroke-width:2px,color:#111
```

**Count people once** (visit rows are never uploaded)

```mermaid
%%{init: {"themeVariables": {"fontSize": "20px"}}}%%
flowchart TD
    E["<b>1. Staff</b><br/>keep the visit file<br/>on their computer"]:::staff
    F["<b>2. Script</b><br/>counts each person once"]:::script
    G["<b>3. Claude</b><br/>sees only ZIP totals"]:::claude
    E --> F --> G
    classDef staff fill:#FFE8A3,stroke:#8A6100,stroke-width:2px,color:#111
    classDef script fill:#CFE3FF,stroke:#1D4F91,stroke-width:2px,color:#111
    classDef claude fill:#FFD9C7,stroke:#A0431C,stroke-width:2px,color:#111
```

## How we decide the rules

- **Where they came from:** the problem brief's example checks, our own testing, and one miss found against the event's answer key (a distribution dated on Thanksgiving).
- **Our judgment calls:** cut-offs such as "veterans over 25% of adults" are our choices. MCFB staff still need to confirm them.
- **When staff disagree with a flag,** we pick one outcome and log it: change the check, add an approved exception for that partner, leave it as is with a reason, or ask who decides the policy.
- **Before a change counts,** the tests must pass. Each check has a planted mistake, so a broken check gets noticed.

Every check is listed in the [rulebook](.claude/skills/partner-report-review/reference/rules-and-errors.md), and every round in the [feedback log](.claude/skills/partner-report-review/reference/feedback-log.md).

## Data handling

- **Claude sees** the files staff upload: partner totals by `partner_id`. No names or contact details.
- **Visit-level data is never uploaded.** Claude sees only ZIP totals, with counts under 5 shown as `<5`.
- **No API key or integrations.** The record of what Claude saw is the files in that chat.
- **Owner:** the Programs Manager.

## What the food bank would need to use this

- The monthly reports as a CSV export from Airtable, with the same columns as the sample.
- Leadership's agreement on which files may be uploaded.
- Someone to approve partner exceptions and someone to maintain the checks.

## What we'd build next

1. **The ZIP-level file for Houston**, due on the 15th.
2. **Store the audited data** with flags and staff notes, to define the rules more explicitly: which flags were real errors, which were fine and why.
3. **Feedback tracking for all three tools**, not only the report review.
4. **Offer the ZIP code people count without Claude Code.** It isn't in the plugin, so staff need a simple way to run it that still keeps the visit file on their computer.

## Team

- [Khushi Shah](https://www.linkedin.com/in/khushisinhashah/)
- [Adam Do](https://www.linkedin.com/in/adam-do-627177443/)
- [Jacob Guiro](https://www.linkedin.com/in/jacobguiro/)
- [Paul Pham](https://www.linkedin.com/in/paulpham-son-ss)

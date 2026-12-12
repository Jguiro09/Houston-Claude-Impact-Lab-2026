"""Who hasn't reported: compare reports owed with reports received.

Writes a follow-up tracker (one row per partner still missing a report) and returns reminder
drafts in the summary, for staff to copy and send. It never sends anything and never changes an input file.

Usage:
  python follow_up.py --reports partner_reports_nov.csv \
      --expected expected_reports_nov.csv \
      [--partners shared_partners.csv] [--month 2026-11] [--due-date 2026-12-03] [--today 2026-12-12] \
      [--out follow_up_tracker.csv]

Exit codes: 0 ok, 2 needs the user. A JSON summary is always printed.
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import sys

COUNT_COLUMNS = [
    "total_households", "total_individuals", "age_0_17", "age_18_64", "age_65_plus",
    "veterans", "eth_black", "eth_hispanic", "eth_white", "eth_asian", "eth_other",
]
# The reminded and notes columns are left blank for staff to fill in.
# (field, column heading staff see), in the order they appear in the tracker.
TRACKER_COLUMNS = [
    ("partner_id", "Partner ID"), ("partner_name", "Partner name"), ("status", "Status"),
    ("reminded_on", "Reminded on"), ("reminded_by", "Reminded by"), ("staff_note", "Notes"),
    ("report_kind", "Report type"), ("reports_due", "Reports owed"),
    ("reports_received", "Reports received"), ("last_submitted", "Last submitted"),
    ("how_they_report", "How they report"), ("site_type", "Site type"), ("reporting_month", "Month"),
]
STATUS_ORDER = {"Missing": 0, "Partly received": 1, "Received": 2}


def fail(msg):
    print(json.dumps({"ok": False, "error": msg}, indent=2))
    sys.exit(2)


def read_table(path, label, required):
    """Return (header, rows). Header names are lower-cased."""
    if not os.path.exists(path):
        fail(f"{label}: file not found at {path}")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            with open(path, newline="", encoding=enc) as f:
                raw = [r for r in csv.reader(f) if any(c.strip() for c in r)]
            break
        except UnicodeDecodeError:
            continue
    else:
        fail(f"{label}: can't read the text encoding. In Excel, use Save As > 'CSV UTF-8'.")
    if not raw:
        fail(f"{label}: the file is empty.")
    header = [h.strip().lower() for h in raw[0]]
    missing = [c for c in required if c not in header]
    if missing:
        fail(f"{label}: this doesn't look like the right file. Missing columns: {', '.join(missing)}.")
    rows = [{h: (r[i].strip() if i < len(r) else "") for i, h in enumerate(header)} for r in raw[1:]]
    return header, rows


def parse_date(raw):
    s = (raw or "").strip()[:10]
    for f in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


def excel_safe(value):
    """Stop spreadsheet formula injection when staff open the file in Excel."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def key_of(row):
    return (row.get("partner_id", "").strip(), row.get("report_kind", "").strip().casefold())


def numbers_of(row):
    return tuple(row.get(c, "").replace(",", "") for c in COUNT_COLUMNS)


def draft(name, month_word, due, today, how):
    day = f"{due:%A, %B} {due.day}"
    due_line = f"It was due {day}." if today > due else f"It is due {day}."
    where = " through the Airtable form" if how.casefold() == "airtable form" else ""
    return (f"Hi {name} team,\n\nWe haven't seen your {month_word} report come in yet. {due_line} "
            f"When you have a moment, could you send it{where}? "
            f"If you've already sent it, just let us know and we'll track it down.\n\nThank you!")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reports", required=True)
    ap.add_argument("--expected", required=True)
    ap.add_argument("--partners", help="Partner list, for names and how each partner reports.")
    ap.add_argument("--month", help="YYYY-MM. Needed only if the reports file mixes months.")
    ap.add_argument("--due-date", help="YYYY-MM-DD. Default: the 3rd of the month after the reporting month.")
    ap.add_argument("--today", help="YYYY-MM-DD. Default: today.")
    ap.add_argument("--out", default="follow_up_tracker.csv")
    a = ap.parse_args()

    _, reports = read_table(a.reports, "Monthly reports",
                            ["partner_id", "reporting_month", "report_kind", "total_households", "total_individuals"])
    expected_header, expected = read_table(a.expected, "Expected reports",
                                           ["partner_id", "report_kind", "reports_due"])
    partners = {}
    if a.partners:
        _, rows = read_table(a.partners, "Partner list", ["partner_id"])
        partners = {r["partner_id"]: r for r in rows}

    months = sorted({r["reporting_month"] for r in reports if r["reporting_month"]})
    month = a.month
    if not month:
        if len(months) != 1:
            fail(f"Which month is this? The reports file shows: {', '.join(months) or 'none'}. Rerun with --month YYYY-MM.")
        month = months[0]
    m = re.match(r"^(\d{4})-(0?[1-9]|1[0-2])$", month)
    if not m:
        fail(f"Month {month!r} isn't YYYY-MM. Rerun with --month.")
    year, mon = int(m.group(1)), int(m.group(2))
    month_word = dt.date(year, mon, 1).strftime("%B")

    due = parse_date(a.due_date) if a.due_date else dt.date(year + (mon == 12), mon % 12 + 1, 3)
    today = parse_date(a.today) if a.today else dt.date.today()
    if due is None or today is None:
        fail("--due-date and --today must be YYYY-MM-DD.")

    warnings = []
    # The checklist export names its month only in a column such as distributions_expected_nov.
    for h in expected_header:
        hm = re.match(r"^distributions_expected_([a-z]{3})$", h)
        if hm and hm.group(1) != month_word[:3].lower():
            warnings.append(f"The expected-reports file looks like it is for '{hm.group(1)}', not {month_word}. Check it is the right file.")

    received, unreadable = {}, 0
    for r in reports:
        if r["reporting_month"] != month:
            continue
        if not r["partner_id"]:
            unreadable += 1
            continue
        received.setdefault(key_of(r), []).append(r)
    if unreadable:
        warnings.append(f"{unreadable} report row(s) have no partner ID and were not counted.")

    due_by, kind_name = {}, {}
    for e in expected:
        k = key_of(e)
        try:
            n = int(e["reports_due"] or 0)
        except ValueError:
            warnings.append(f"{e['partner_id']}: reports_due is {e['reports_due']!r}, so this row was skipped.")
            continue
        due_by[k] = due_by.get(k, 0) + n
        kind_name[k] = e["report_kind"]

    rows = []
    for k in sorted(due_by):
        owed = due_by[k]
        if owed <= 0:
            continue
        pid = k[0]
        p = partners.get(pid, {})
        name = p.get("partner_name") or p.get("name") or p.get("label") or ""
        how = p.get("reports_monthly_by", "")
        got_rows = received.get(k, [])
        got = len({numbers_of(r) for r in got_rows})  # identical resubmissions count once
        status = "Received" if got >= owed else ("Partly received" if got else "Missing")
        reminder = "" if status == "Received" else draft(name or pid, month_word, due, today, how)
        rows.append({
            "reporting_month": f"{month_word} {year}", "partner_id": pid, "partner_name": name,
            "report_kind": kind_name[k], "reports_due": owed, "reports_received": got,
            "status": status,
            "last_submitted": max((r.get("submitted_on", "") for r in got_rows), default=""),
            "how_they_report": how, "site_type": p.get("type", ""),
            "draft_reminder": reminder,
            "reminded_on": "", "reminded_by": "", "staff_note": "",
        })
    if not rows:
        fail("Expected reports: no partner owes a report in this file.")

    not_owed = sorted({k[0] for k in received if due_by.get(k, 0) <= 0})
    if not_owed:
        warnings.append(f"Reports came in that the checklist didn't expect from: {', '.join(not_owed)}.")
    if a.partners:
        unnamed = [r["partner_id"] for r in rows if not r["partner_name"]]
        if unnamed:
            warnings.append(f"No name found for: {', '.join(unnamed)}.")
    else:
        warnings.append("No partner list given: names and how each partner reports are blank.")

    rows.sort(key=lambda r: (STATUS_ORDER[r["status"]], r["partner_id"]))
    outstanding = [r for r in rows if r["status"] != "Received"]
    out = os.path.abspath(a.out)
    stem, ext = os.path.splitext(out)
    copy = 2
    while os.path.exists(out):  # never overwrite a tracker staff may have written in
        out, copy = f"{stem}_{copy}{ext}", copy + 1
    out_dir = os.path.dirname(out)
    os.makedirs(out_dir, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([heading for _, heading in TRACKER_COLUMNS])
        for r in outstanding:
            w.writerow([excel_safe(r[field]) for field, _ in TRACKER_COLUMNS])

    keep = ["partner_id", "partner_name", "report_kind", "status", "how_they_report",
            "draft_reminder"]
    print(json.dumps({
        "ok": True,
        "reporting_month": month,
        "due_date": due.isoformat(),
        "owed": sum(r["reports_due"] for r in rows),
        "partner_rows": len(rows),
        "received_rows": len(rows) - len(outstanding),
        "outstanding": [{k: r[k] for k in keep} for r in outstanding],
        "warnings": warnings,
        "tracker": out,
    }, indent=2))


if __name__ == "__main__":
    main()

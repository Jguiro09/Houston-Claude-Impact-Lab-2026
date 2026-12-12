"""Count different people reached in each ZIP code, from de-identified visits.

Runs on the staff member's own computer. It reads the visit export, writes ZIP-level
totals only, and prints a summary that holds totals only: no person keys, visit IDs
or visit rows ever appear in the output, the summary or an error message.

Usage:
  python count_people.py --visits visits_deidentified.csv \
      [--zips shared_zip_codes.csv] [--month 2026-11] [--out unique_people_by_zip.csv]

Exit codes: 0 ok, 2 needs the user. A JSON summary is always printed.
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import sys
from collections import Counter

# The 21 ZIP codes in MCFB's service area (shared_zip_codes.csv).
SERVICE_ZIPS = {
    "77301", "77302", "77303", "77304", "77306", "77316", "77318", "77354",
    "77355", "77356", "77357", "77362", "77365", "77378", "77380", "77381",
    "77382", "77384", "77385", "77386", "77873",
}
REQUIRED_COLUMNS = [
    "visit_id", "visit_date", "person_key", "partner_id", "home_zip",
    "household_size", "anonymous_visit",
]
KNOWN_COLUMNS = REQUIRED_COLUMNS + ["program"]
NO_ZIP = "Not recorded"
SMALL = 5  # counts under this are shown as "<5"
HIDDEN = f"<{SMALL}"

# (field, column heading staff see)
COLUMNS = [
    ("zip", "ZIP code"), ("town", "Town"), ("area", "In our service area?"),
    ("people_month", "People who signed in ({month})"),
    ("household_members", "Everyone in their homes, estimate ({month})"),
    ("visits_month", "Total visits, including repeats ({month})"),
    ("anonymous_month", "Visits with no person recorded ({month})"),
    ("people_all", "People who signed in ({period})"),
]
COUNT_FIELDS = ["people_month", "visits_month", "anonymous_month", "people_all"]


def fail(msg):
    print(json.dumps({"ok": False, "error": msg}, indent=2))
    sys.exit(2)


def read_table(path, label, required):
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
    if len(raw) < 2:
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


def load_visits(rows):
    """Validate and clean. Errors name line numbers and columns, never cell values."""
    visits, problems, seen, repeats = [], [], set(), 0
    for line, r in enumerate(rows, start=2):
        date = parse_date(r["visit_date"])
        key, zip_code = r["person_key"], r["home_zip"]
        anonymous = r["anonymous_visit"].casefold()
        bad = []
        if not r["visit_id"]:
            bad.append("visit_id")
        if date is None:
            bad.append("visit_date")
        if zip_code and not re.fullmatch(r"\d{5}", zip_code):
            bad.append("home_zip")
        if not re.fullmatch(r"\d{1,2}", r["household_size"]) or int(r["household_size"] or 0) < 1:
            bad.append("household_size")
        if anonymous not in ("yes", "no") or (anonymous == "no" and not key) or (anonymous == "yes" and key):
            bad.append("anonymous_visit / person_key")
        if bad:
            problems.append(f"line {line} ({', '.join(bad)})")
            continue
        if r["visit_id"] in seen:
            repeats += 1
            continue
        seen.add(r["visit_id"])
        visits.append((date, key, zip_code, int(r["household_size"])))
    if problems:
        more = f" and {len(problems) - 10} more" if len(problems) > 10 else ""
        fail(f"Visits: {len(problems)} row(s) can't be read: {'; '.join(problems[:10])}{more}. "
             "Fix the export and run again; counting around them would give wrong totals.")
    return visits, repeats


def count(visits, month):
    """Per-ZIP totals. Each person counts once, in their most recently recorded ZIP."""
    home, seen_zips = {}, {}
    for date, key, zip_code, _ in sorted(visits, key=lambda v: v[0]):
        if key and zip_code:
            home[key] = zip_code
            seen_zips.setdefault(key, set()).add(zip_code)

    in_month = [v for v in visits if v[0].strftime("%Y-%m") == month]
    size = {}  # latest household size per person this month
    for date, key, _, household in sorted(in_month, key=lambda v: v[0]):
        if key:
            size[key] = household

    totals = {name: Counter() for name in COUNT_FIELDS + ["household_members"]}
    for key, household in size.items():
        totals["people_month"][home.get(key, NO_ZIP)] += 1
        totals["household_members"][home.get(key, NO_ZIP)] += household
    for _, key, zip_code, _ in in_month:
        # A visit belongs to the ZIP written on it, or the person's known ZIP if it was left blank.
        where = zip_code or home.get(key, NO_ZIP)
        totals["visits_month"][where] += 1
        if not key:
            totals["anonymous_month"][where] += 1
    for key in {v[1] for v in visits if v[1]}:
        totals["people_all"][home.get(key, NO_ZIP)] += 1

    moved = sum(1 for zips in seen_zips.values() if len(zips) > 1)
    return totals, moved


def suppress(rows):
    """Hide counts under 5. If only one cell in a column is hidden, hide the next smallest
    too, so it can't be worked out by subtracting the other rows from the total."""
    for field in COUNT_FIELDS:
        hidden = [r for r in rows if r[field] < SMALL]
        # "Not recorded" too: the headline total is shown, so a lone hidden "Not recorded" count
        # could be worked out as the total minus every ZIP row.
        if len(hidden) == 1 and hidden[0][field] > 0:
            rest = [r for r in rows if r[field] >= SMALL]
            if rest:
                hidden.append(min(rest, key=lambda r: r[field]))
        for r in hidden:
            r[field] = HIDDEN
            if field == "people_month":
                r["household_members"] = HIDDEN


def excel_safe(value):
    """Stop spreadsheet formula injection when staff open the file in Excel."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--visits", required=True)
    ap.add_argument("--zips", help="Service-area ZIP list, for town names.")
    ap.add_argument("--month", help="YYYY-MM. Default: the latest month in the file.")
    ap.add_argument("--out", default="unique_people_by_zip.csv")
    a = ap.parse_args()

    header, rows = read_table(a.visits, "Visits", REQUIRED_COLUMNS)
    towns = {}
    if a.zips:
        _, zip_rows = read_table(a.zips, "ZIP list", ["zip", "town"])
        towns = {r["zip"]: r["town"] for r in zip_rows}
    visits, repeats = load_visits(rows)

    months = sorted({v[0].strftime("%Y-%m") for v in visits})
    month = a.month or months[-1]
    if month not in months:
        fail(f"No visits for month {month}. Months in the file: {', '.join(months)}")
    names = [dt.datetime.strptime(m, "%Y-%m").strftime("%b %Y") for m in months]
    month_label = names[months.index(month)]
    period_label = names[0] if len(names) == 1 else f"{names[0]} to {names[-1]}"

    totals, moved = count(visits, month)
    outside = sorted(set().union(*totals.values()) - SERVICE_ZIPS - {NO_ZIP})
    zips = sorted(SERVICE_ZIPS) + outside
    if any(t[NO_ZIP] for t in totals.values()):
        zips.append(NO_ZIP)
    table = [{
        "zip": z, "town": towns.get(z, ""),
        "area": "" if z == NO_ZIP else ("Yes" if z in SERVICE_ZIPS else "No"),
        **{name: counter[z] for name, counter in totals.items()},
    } for z in zips]
    overall = {name: sum(counter.values()) for name, counter in totals.items()}
    suppress(table)

    warnings = [
        "Covers only the partners in this visit export (Link2Feed). Partners who report by form or paper are not in these counts.",
    ]
    unknown = [h for h in header if h not in KNOWN_COLUMNS]
    if unknown:
        warnings.append(f"{len(unknown)} extra column(s) in the file were ignored. "
                        "The export should not carry names, addresses or contact details.")
    if repeats:
        warnings.append(f"{repeats} repeated visit row(s) were counted once.")
    if moved:
        warnings.append(f"{moved} people had more than one ZIP; each is counted once, in the latest one.")
    if outside:
        warnings.append(f"ZIP codes outside the service area: {', '.join(outside)}.")

    out = os.path.abspath(a.out)
    stem, ext = os.path.splitext(out)
    copy = 2
    while os.path.exists(out):  # never overwrite a file staff may have written in
        out, copy = f"{stem}_{copy}{ext}", copy + 1
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([heading.format(month=month_label, period=period_label) for _, heading in COLUMNS])
        for r in table:
            w.writerow([excel_safe(r[field]) for field, _ in COLUMNS])

    partners = len({r["partner_id"] for r in rows if r["partner_id"]})
    print(json.dumps({
        "ok": True,
        "month": month_label,
        "period": period_label,
        "partners_in_file": partners,
        "totals": {
            "different_people_month": overall["people_month"],
            "household_members_estimate_month": overall["household_members"],
            "visits_month": overall["visits_month"],
            "anonymous_visits_month": overall["anonymous_month"],
            "different_people_period": overall["people_all"],
        },
        "by_zip": table,
        "warnings": warnings,
        "output": out,
    }, indent=2))


if __name__ == "__main__":
    main()

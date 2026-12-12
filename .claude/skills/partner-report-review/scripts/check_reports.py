"""Code checks (C01-C12) for MCFB monthly partner reports.

Reads the monthly report export (CSV, or XLSX if openpyxl is installed) plus
optional supporting files, runs exact arithmetic checks, and writes one row
per report with a verdict, the numbers behind each flag and a plain template
reason. It also lists partners that owed a report but sent none.

It never changes a report value. Claude adds judgment on top (C13, C14,
better wording, questions for partners); staff make every decision.

Usage:
  python check_reports.py --reports partner_reports_nov.csv \
      [--by-zip partner_reports_nov_by_zip.csv] \
      [--expected expected_reports_nov.csv] \
      [--partners shared_partners.csv] \
      [--month 2026-11] [--due-date 2026-12-03] [--out flagged_reports.csv]

Exit codes: 0 ok, 2 needs the user (wrong/missing/empty file, mixed months,
bad date argument). A JSON run summary is always printed to stdout.
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import statistics
import sys
from collections import defaultdict

# The 21 ZIP codes in MCFB's service area (shared_zip_codes.csv).
SERVICE_ZIPS = {
    "77301", "77302", "77303", "77304", "77306", "77316", "77318", "77354",
    "77355", "77356", "77357", "77362", "77365", "77378", "77380", "77381",
    "77382", "77384", "77385", "77386", "77873",
}

REQUIRED_COLUMNS = [
    "report_id", "partner_id", "reporting_month", "report_kind", "submitted_on",
    "total_households", "total_individuals", "age_0_17", "age_18_64",
    "age_65_plus", "veterans", "eth_black", "eth_hispanic", "eth_white",
    "eth_asian", "eth_other",
]
REQUIRED_NUMBERS = REQUIRED_COLUMNS[5:]
AGE_COLS = ["age_0_17", "age_18_64", "age_65_plus"]
ETH_COLS = ["eth_black", "eth_hispanic", "eth_white", "eth_asian", "eth_other"]
WEEKS_PER_MONTH = 4.33
SIZE_LOW, SIZE_HIGH = 0.4, 2.5

SEVERITY_RANK = {"high": 3, "medium": 2, "low": 1}
OUTPUT_COLUMNS = [
    "report_id", "partner_id", "report_kind", "source_line", "verdict", "severity",
    "checks_failed", "numbers", "reason", "possible_cause", "what_to_check",
    "question_for_partner", "reviewed_by", "staff_note",
]
# What staff should look at for each check (plain language).
CHECK_WHAT = {
    "TOTAL": "total people vs the age, ethnicity and ZIP numbers",
    "TOTAL_NOZIP": "total people vs the age and ethnicity numbers",
    "C01": "households vs total people",
    "C02": "the three age numbers vs total people",
    "C03": "the five ethnicity numbers vs total people",
    "C04": "veterans vs adults (ages 18-64 + 65+)",
    "C05": "the people-by-ZIP rows vs total people",
    "C06": "the ZIP codes listed",
    "C07": "the totals vs the site's size and people per household",
    "C08": "the blank or unreadable fields",
    "C09": "the share of food from MCFB",
    "C10": "whether this report was sent more than once",
    "C11": "whether this partner owed this report",
}
ALSO_WORDS = {
    "C01": "households is higher than people",
    "C02": "the age groups don't match",
    "C03": "the ethnicity groups don't match",
    "C05": "the ZIP rows don't match",
    "C07": "the totals look out of proportion",
}
HAVE = {"zip": False}
NUMBER_RE = re.compile(r"^\d+(\.\d+)?$")
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y")


class NeedsUser(Exception):
    pass


# ---------- loading ----------

def _read_csv(path):
    for enc in ("utf-8-sig", "cp1252"):
        try:
            with open(path, newline="", encoding=enc) as f:
                return list(csv.reader(f))
        except UnicodeDecodeError:
            continue
    raise NeedsUser(f"{os.path.basename(path)}: can't read the text encoding. In Excel, use Save As > 'CSV UTF-8'.")


def read_table(path, label, required=None):
    """Return a list of dict rows (keys lower-cased), each with '_line'."""
    if not path:
        return None
    if not os.path.exists(path):
        raise NeedsUser(f"{label}: file not found at {path}")
    if path.lower().endswith((".xlsx", ".xlsm")):
        try:
            import openpyxl
        except ImportError:
            raise NeedsUser(f"{label}: is an Excel file, which this tool can't open here. Export it as CSV and upload that.")
        ws = openpyxl.load_workbook(path, read_only=True, data_only=True).active
        rows = [["" if v is None else (v.date().isoformat() if isinstance(v, dt.datetime) else str(v)) for v in r]
                for r in ws.iter_rows(values_only=True)]
    else:
        rows = _read_csv(path)
    rows = [r for r in rows if any(str(c).strip() for c in r)] if rows else []
    if not rows:
        raise NeedsUser(f"{label}: the file is empty. Please upload the {label.lower()} export.")
    header = [str(h).strip().lower() for h in rows[0]]
    if required:
        missing = [c for c in required if c not in header]
        if missing:
            raise NeedsUser(
                f"{label}: this doesn't look like the right file. Missing columns: {', '.join(missing)}. "
                f"Found: {', '.join(h for h in header if h) or '(none)'}"
            )
    data = []
    for line_no, r in enumerate(rows[1:], start=2):
        d = {header[i]: str(v) for i, v in enumerate(r) if i < len(header) and header[i]}
        d["_line"] = line_no
        data.append(d)
    return data


def parse_number(raw, allow_percent=False, whole=True):
    """Return (value, problem). Commas and spaces are allowed: '3,000' -> 3000."""
    s = "" if raw is None else str(raw).strip().replace(",", "").replace(" ", "")
    if allow_percent:
        s = s.rstrip("%")
    if s == "":
        return None, "blank"
    neg = s.startswith("-")
    body = s[1:] if neg else s
    if not NUMBER_RE.match(body):
        return None, f"not a number ({str(raw).strip()!r})"
    v = float(body) * (-1 if neg else 1)
    if v < 0:
        return v, "negative"
    if whole and not v.is_integer():
        return v, f"not a whole number ({str(raw).strip()})"
    return v, None


def parse_date(raw):
    s = (raw or "").strip()[:10]
    for f in DATE_FORMATS:
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


def fmt(v):
    if v is None:
        return "blank"
    return f"{int(v):,}" if float(v).is_integer() else f"{v:,.1f}"


def excel_safe(value):
    """Stop spreadsheet formula injection when staff open the file in Excel."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def norm(s):
    return (s or "").strip().casefold()


# ---------- checks ----------

def run_checks(reports, by_zip, expected, partners, due_date):
    results = []
    unreadable = []
    warnings = []
    zip_rows = defaultdict(list)
    for z in by_zip or []:
        zip_rows[(z.get("report_id") or "").strip()].append(z)

    def usual_households(p):
        if not p:
            return None
        fpw, problem = parse_number(p.get("families_per_week"))
        return fpw * WEEKS_PER_MONTH if fpw and not problem else None

    # Peer baseline: households vs the partner's usual size, per report kind.
    ratios_by_kind = defaultdict(list)
    for r in reports:
        base = usual_households((partners or {}).get((r.get("partner_id") or "").strip()))
        hh, problem = parse_number(r.get("total_households"))
        if hh and base and not problem:
            ratios_by_kind[norm(r.get("report_kind"))].append(hh / base)
    kind_median = {k: statistics.median(v) for k, v in ratios_by_kind.items() if len(v) >= 3}

    ids_seen = defaultdict(list)
    for r in reports:
        rid = (r.get("report_id") or "").strip()
        pid = (r.get("partner_id") or "").strip()
        line = r.get("_line")
        if not rid or not pid:
            unreadable.append({"line": line, "why": "no report_id or partner_id"})
            continue
        kind = (r.get("report_kind") or "").strip()
        kind_problem = None
        if not re.match(r"^[A-Za-z][A-Za-z /&-]{0,40}$", kind):
            kind_problem = kind
            kind = ""
        flags = []  # (check_id, severity, numbers, reason, possible_cause, question)

        num = {}
        field_problems = []
        for c in REQUIRED_NUMBERS:
            v, problem = parse_number(r.get(c))
            label = {"eth_black": "Black (ethnicity)", "eth_hispanic": "Hispanic (ethnicity)", "eth_white": "White (ethnicity)", "eth_asian": "Asian (ethnicity)",
                     "eth_other": "other ethnicity", "age_0_17": "ages 0-17", "age_18_64": "ages 18-64",
                     "age_65_plus": "ages 65+", "total_households": "total households",
                     "total_individuals": "total people"}.get(c, c.replace("_", " "))
            if problem:
                shown = fmt(v) if problem == "negative" else problem.replace("'", "")
                field_problems.append((c, label, shown))
                v = None  # don't do arithmetic with an unreadable value
            num[c] = v
        if kind_problem is not None:
            field_problems.append(("report_kind", "report kind", "blank" if kind_problem == "" else "unreadable"))
        if field_problems:
            def and_join(xs):
                return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]
            labels = [lab for _, lab, _ in field_problems]
            blanks = [lab for _, lab, sh in field_problems if sh == "blank"]
            others = [f"{lab} is {sh}" for _, lab, sh in field_problems if sh != "blank"]
            parts = ([f"{and_join(blanks)} {'is' if len(blanks) == 1 else 'are'} blank"] if blanks else []) + others
            text = "; ".join(parts)
            flags.append(("C08", "medium", "; ".join(f"{lab}: {sh}" for _, lab, sh in field_problems),
                          text[0].upper() + text[1:] + ".", "",
                          f"Your November report is missing or unclear for {and_join(labels)}. Could you send those numbers?"))
        hh, ind = num["total_households"], num["total_individuals"]

        # Zeros: nothing served, or people without households.
        if hh == 0 and ind == 0:
            flags.append(("C08", "medium", "total_households=0; total_individuals=0",
                          "The report says no households and no people were served.", "",
                          "Your November report shows zero people served. Did you distribute food in November?"))
        elif hh == 0 and ind:
            flags.append(("C01", "high", f"households=0; individuals={fmt(ind)}",
                          f"Households is 0 but people is {fmt(ind)}. People can't be served without a household.",
                          "", f"Your report shows {fmt(ind)} people but 0 households. How many households was that?"))
        elif ind == 0 and hh:
            flags.append(("C01", "high", f"households={fmt(hh)}; individuals=0",
                          f"People is 0 but households is {fmt(hh)}.", "",
                          f"Your report shows {fmt(hh)} households but 0 people. How many people was that?"))

        # C01 households > individuals (and detect a swap)
        swapped = False
        age_sum = sum(num[c] for c in AGE_COLS) if all(num[c] is not None for c in AGE_COLS) else None
        if hh and ind and hh > ind:
            swapped = age_sum == hh
            cause = ("Households and people may be swapped: the age groups add up to the households number, not total people."
                   if swapped else "")
            flags.append(("C01", "high", f"households={fmt(hh)}; individuals={fmt(ind)}",
                          f"More households ({fmt(hh)}) than people ({fmt(ind)}). Every household has at least one person."
                          + (" The age groups add up to the households number, so the two totals look swapped." if swapped else ""),
                          cause, f"Your report shows {fmt(hh)} households but {fmt(ind)} people. Could those two be swapped or mistyped?"))

        # C02 / C03 groups add up to individuals
        for cid, cols, name in (("C02", AGE_COLS, "age groups"), ("C03", ETH_COLS, "ethnicity groups")):
            vals = [num[c] for c in cols]
            if ind and all(v is not None for v in vals):
                total = sum(vals)
                if total != ind:
                    off = abs(total - ind) / ind
                    sev = "high" if off > 0.10 else "medium"
                    parts = "; ".join(f"{c}={fmt(num[c])}" for c in cols)
                    cause, how_off = "", f"{off:.0%} off"
                    other = [num[c] for c in (ETH_COLS if cid == "C02" else AGE_COLS)]
                    if all(v is not None for v in other) and sum(other) == ind:
                        other_name = "ethnicity groups" if cid == "C02" else "age groups"
                        cause = f"Total people matches the {other_name}, so the problem is probably in the {name}."
                    if swapped and total == hh:
                        how_off = "they match the households number instead (see C01)"
                    elif total:
                        for k in (10, 100, 1000):
                            if ind == total * k:
                                cause = f"Total people is far larger than every breakdown: possibly {'an extra zero' if k == 10 else 'extra zeros'} in the total."
                                how_off = None
                    question = (f"Your November report shows {fmt(ind)} people served, but your breakdowns add up to {fmt(total)}. Can you check the total?"
                                if "extra zero" in cause else
                                f"Your {name} add up to {fmt(total)} but total people is {fmt(ind)}. Can you check these numbers?")
                    flags.append((cid, sev, f"{parts}; sum={fmt(total)}; individuals={fmt(ind)}",
                                  (f"Total people is {fmt(ind)}, but the {name} add up to {fmt(total)}." if how_off is None else
                                   f"The {name} add up to {fmt(total)}, but total people is {fmt(ind)} ({how_off})."),
                                  cause, question))

        # C04 veterans > adults
        vet = num["veterans"]
        if vet is not None and num["age_18_64"] is not None and num["age_65_plus"] is not None:
            adults = num["age_18_64"] + num["age_65_plus"]
            if vet > adults:
                flags.append(("C04", "high", f"veterans={fmt(vet)}; adults={fmt(adults)}",
                              f"More veterans ({fmt(vet)}) than adults ({fmt(adults)}).", "",
                              f"Your report shows {fmt(vet)} veterans but {fmt(adults)} adults. Could the veterans number be mistyped?"))

        # C05 / C06 ZIP rows (form reports only; Link2Feed reports carry no ZIP rows)
        zrows = zip_rows.get(rid, [])
        if by_zip is not None and zrows:
            zsum, bad, parsed = 0, [], []
            for z in zrows:
                p, _ = parse_number(z.get("people"))
                zsum += p or 0
                code = (z.get("zip") or "").strip()
                parsed.append((code, p or 0))
                if code not in SERVICE_ZIPS:
                    bad.append(f"{fmt(p)} people in ZIP {code}")
            if ind is not None and zsum != ind:
                cause = ""
                for code, p in parsed:
                    if p and p % 2 == 0 and zsum - p / 2 == ind:
                        cause = f"The ZIP rows add up to more than total people; the gap is in ZIP {code}, which may have been entered twice."
                        break
                flags.append(("C05", "medium", f"zip_rows_sum={fmt(zsum)}; individuals={fmt(ind)}",
                              f"People by ZIP code add up to {fmt(zsum)}, but total people is {fmt(ind)}.", cause,
                              f"Your ZIP code breakdown adds up to {fmt(zsum)} but total people is {fmt(ind)}. Can you check it?"))
            if bad:
                flags.append(("C06", "medium", "outside_service_area=" + ", ".join(bad),
                              f"Outside MCFB's service area: {', '.join(bad)}.", "",
                              f"Your report lists {', '.join(bad)}, which is outside our service area. Is that ZIP code right?"))

        # C07 far from the expected size for this site (estimate, not the partner's own history)
        base = usual_households((partners or {}).get(pid))
        med = kind_median.get(norm(kind))
        hh_for_size = hh
        if hh_for_size and base and med and not swapped:  # a swap is already flagged; don't show swapped values
            expected_hh = base * med
            rel = hh_for_size / expected_hh
            if rel > SIZE_HIGH or rel < SIZE_LOW:
                cause = ""
                for k in (10, 100, 1000):
                    if SIZE_LOW <= (hh_for_size / k) / expected_hh <= SIZE_HIGH:
                        cause = f"Households may have {'an extra zero' if k == 10 else 'extra zeros'}."
                        break
                flags.append(("C07", "high",
                              f"households={fmt(hh_for_size)}; estimate_for_this_site~{fmt(round(expected_hh))} (families_per_week x 4.33 x typical ratio for {kind})",
                              f"Households ({fmt(hh_for_size)}) is about {rel:.1f}x what we'd expect for this site (~{fmt(round(expected_hh))}, estimated from its weekly families).",
                              cause, f"Your November report shows {fmt(hh_for_size)} households, which is {'well above' if rel > 1 else 'well below'} what we'd expect for your site. Is that right?"))
        if hh and ind and not swapped and ind / hh > 8:
            flags.append(("C07", "high", f"individuals={fmt(ind)}; households={fmt(hh)}; people_per_household={ind / hh:.1f}",
                          f"{ind / hh:.1f} people per household is far higher than normal. One of the two totals is probably mistyped.",
                          "", f"Your report shows {fmt(ind)} people in {fmt(hh)} households. Could one of those be mistyped?"))

        # C09 percent from MCFB (blank is allowed)
        pct_raw = r.get("pct_food_from_mcfb")
        pct, problem = parse_number(pct_raw, allow_percent=True, whole=False)
        if problem and problem != "blank":
            flags.append(("C08", "medium", f"pct_food_from_mcfb={problem} (line {line})",
                          f"Share of food from MCFB is {problem}.", "", "What share of your food came from MCFB?"))
        elif pct is not None and pct > 100:
            flags.append(("C09", "medium", f"pct_food_from_mcfb={fmt(pct)}",
                          f"Share of food from MCFB is {fmt(pct)}%, which must be between 0 and 100.", "",
                          f"Your report says {fmt(pct)}% of your food came from MCFB. What should it be?"))

        # C12 late (informational)
        sub = (r.get("submitted_on") or "").strip()
        if due_date and sub:
            d = parse_date(sub)
            if d is None:
                flags.append(("C08", "medium", f"submitted_on={sub!r} (line {line})",
                              f"Submitted date {sub!r} isn't a date we can read.", "", ""))
            elif d > due_date:
                flags.append(("C12", "low", f"submitted_on={d.isoformat()}; due={due_date.isoformat()}",
                              f"Submitted {(d - due_date).days} day{'s' if (d - due_date).days != 1 else ''} after the due date.", "", ""))

        ids_seen[rid].append(len(results))
        results.append({"report_id": rid, "partner_id": pid, "report_kind": kind, "line": line,
                        "month": (r.get("reporting_month") or "").strip(),
                        "submitted": parse_date(r.get("submitted_on")) or dt.date.max,
                        "date": (r.get("date_of_distribution") or "").strip(),
                        "numbers": tuple(num[c] for c in REQUIRED_NUMBERS), "flags": flags})

    # Repeated report_id
    for rid, idxs in ids_seen.items():
        if len(idxs) > 1:
            lines = ", ".join(str(results[i]["line"]) for i in idxs)
            warnings.append(f"report_id {rid} appears {len(idxs)} times (lines {lines}).")
            for i in idxs:
                results[i]["flags"].append(("C10", "high", f"report_id {rid} on lines {lines}",
                                            f"The same report ID appears {len(idxs)} times in the file.", "",
                                            "We received this report ID more than once. Which version is correct?"))

    # C10 duplicates: same partner, kind, month and distribution date.
    groups = defaultdict(list)
    for i, x in enumerate(results):
        groups[(x["partner_id"], norm(x["report_kind"]), x["month"], x["date"])].append(i)
    for idxs in groups.values():
        if len(idxs) < 2:
            continue
        for i in idxs:
            x = results[i]
            same = [results[j] for j in idxs if j != i and results[j]["numbers"] == x["numbers"]]
            diff = [results[j] for j in idxs if j != i and results[j]["numbers"] != x["numbers"]]
            if same:
                # Flag the later copy (staff decide which to keep).
                first = min([x] + same, key=lambda o: (o["submitted"], o["line"]))
                if first is not x:
                    x["flags"].append(("C10", "medium", f"identical_numbers_to={first['report_id']}",
                                       f"Same partner, month and numbers as {first['report_id']}, sent earlier. Looks like it was submitted twice.",
                                       f"Looks like a second copy of {first['report_id']} (identical numbers, sent later).",
                                       "We received two identical November reports from you. Was that one distribution reported twice, or were they two separate distributions?"))
            if diff and x["date"]:
                others = ", ".join(o["report_id"] for o in diff)
                x["flags"].append(("C10", "high", f"same_distribution_as={others}; different numbers",
                                   f"Two different reports for the same distribution ({x['date']}): {others}. Only one can be right.",
                                   "", "We received two different reports for the same distribution. Which one is correct?"))

    # C11 not owed / more than owed, and missing reports
    missing = []
    if expected is not None:
        due_by = defaultdict(int)
        kind_name = {}
        for e in expected:
            kind_name[norm(e.get("report_kind"))] = (e.get("report_kind") or "").strip()
            n, problem = parse_number(e.get("reports_due"))
            due_by[((e.get("partner_id") or "").strip(), norm(e.get("report_kind")))] += int(n or 0) if not problem else 0
        received = defaultdict(list)
        for i, x in enumerate(results):
            received[(x["partner_id"], norm(x["report_kind"]))].append(i)
        for key, idxs in received.items():
            # identical resubmissions count once
            distinct = {results[i]["numbers"] for i in idxs}
            due = due_by.get(key, 0)
            if len(distinct) > due:
                why = "was not expected to send this kind of report" if due == 0 else f"owed {due} report(s) but sent {len(distinct)} different ones"
                for i in idxs:
                    results[i]["flags"].append(("C11", "medium", f"reports_due={due}; distinct_reports_received={len(distinct)}",
                                                f"This partner {why}.", "",
                                                "We weren't expecting this report from you for November. Can you tell us which distribution it covers?"))
        for key, due in sorted(due_by.items()):
            got = len({results[i]["numbers"] for i in received.get(key, [])})
            if due > got:
                missing.append({"partner_id": key[0], "report_kind": kind_name.get(key[1], key[1]), "reports_due": due, "reports_received": got})
    return results, unreadable, warnings, missing


def to_row(x):
    flags = x["flags"]
    top = max((SEVERITY_RANK[f[1]] for f in flags), default=0)
    # Late-only (low) reports count as fine: lateness is normal, not an error.
    verdict = {3: "likely error", 2: "worth a look"}.get(top, "looks fine")
    severity = {3: "high", 2: "medium", 1: "info", 0: ""}[top]
    ordered = sorted(flags, key=lambda f: -SEVERITY_RANK[f[1]])
    # One root cause (extra zeros, swapped totals) explains several checks: lead with it, one question.
    primary = next((f for f in ordered if ("extra zero" in f[4] or "swapped" in f[4]) and f[0] in ("C01", "C02", "C03")), None)
    if primary:
        explained = [f for f in ordered if f[0] in ("C01", "C02", "C03", "C05", "C07") and f is not primary]
        rest = [f for f in ordered if f is not primary and f not in explained]
        also = sorted({f[0] for f in explained})
        also_words = [ALSO_WORDS[c] for c in also if c in ALSO_WORDS]
        reason = primary[3] + (f" This one problem also explains: {'; '.join(also_words)}." if also_words else "")
        reason = " ".join([reason] + [f[3] for f in rest])
        cause = primary[4]
        question = primary[5]
        check_ids = [primary[0]] + [f[0] for f in rest]
        if "extra zero" in primary[4]:
            check_ids = ["TOTAL" if HAVE["zip"] else "TOTAL_NOZIP"] + [f[0] for f in rest]
    else:
        reason = " ".join(dict.fromkeys(f[3] for f in ordered))
        cause = " ".join(dict.fromkeys(f[4] for f in ordered if f[4]))
        question = " ".join(dict.fromkeys(f[5] for f in ordered if f[5]))
        check_ids = [f[0] for f in ordered]
    return {
        "report_id": x["report_id"],
        "partner_id": x["partner_id"],
        "report_kind": x["report_kind"],
        "source_line": x["line"],
        "verdict": verdict,
        "severity": severity,
        "checks_failed": ", ".join(sorted({f[0] for f in ordered})),
        "numbers": " | ".join(f"{f[0]}: {f[2]}" for f in ordered),
        "reason": reason,
        "possible_cause": cause,
        "what_to_check": "; ".join(dict.fromkeys(CHECK_WHAT[c] for c in check_ids if c in CHECK_WHAT)),
        "question_for_partner": question,
        "reviewed_by": "code",
        "staff_note": "",
    }


def fail(msg):
    print(json.dumps({"ok": False, "needs_user": True, "error": msg}, indent=2))
    sys.exit(2)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reports", required=True)
    ap.add_argument("--by-zip")
    ap.add_argument("--expected")
    ap.add_argument("--partners")
    ap.add_argument("--month", help="YYYY-MM. Review only this reporting month (needed if the file mixes months).")
    ap.add_argument("--due-date", help="YYYY-MM-DD. Default: the 3rd of the month after the reporting month.")
    ap.add_argument("--out", default="flagged_reports.csv")
    a = ap.parse_args()

    warnings = []
    try:
        reports = read_table(a.reports, "Monthly reports", REQUIRED_COLUMNS)
        by_zip = read_table(a.by_zip, "People by ZIP", ["report_id", "zip", "people"])
        expected = read_table(a.expected, "Expected reports", ["partner_id", "report_kind", "reports_due"])
        partner_rows = read_table(a.partners, "Partner list", ["partner_id", "families_per_week"])
    except NeedsUser as e:
        fail(str(e))
    if not reports:
        fail("Monthly reports: the file has a header but no reports in it.")

    months = sorted({(r.get("reporting_month") or "").strip() for r in reports} - {""})
    if a.month:
        left_out = [r for r in reports if (r.get("reporting_month") or "").strip() != a.month]
        reports = [r for r in reports if (r.get("reporting_month") or "").strip() == a.month]
        if not reports:
            fail(f"No reports for month {a.month}. Months in the file: {', '.join(months)}")
        months = [a.month]
        if left_out:
            warnings.append(f"{len(left_out)} row(s) from other months left out (lines "
                            f"{', '.join(str(r['_line']) for r in left_out)}).")
    elif len(months) > 1:
        fail(f"The file mixes reporting months: {', '.join(months)}. Which month should be reviewed? "
             f"(rerun with --month)")

    due = None
    if a.due_date:
        due = parse_date(a.due_date)
        if due is None:
            fail(f"--due-date {a.due_date!r} isn't a date. Use YYYY-MM-DD.")
    elif months:
        m = re.match(r"^(\d{4})-(\d{1,2})$", months[0])
        if m:
            y, mo = int(m.group(1)), int(m.group(2))
            due = dt.date(y + (mo == 12), mo % 12 + 1, 3)
        else:
            warnings.append(f"reporting_month {months[0]!r} isn't YYYY-MM, so the due date is unknown: "
                            f"late check (C12) skipped. Rerun with --due-date to turn it on.")

    if not a.due_date and not months:
        warnings.append("reporting_month is blank, so the due date is unknown: late check (C12) skipped. Rerun with --due-date to turn it on.")
    HAVE["zip"] = by_zip is not None
    partners = {p["partner_id"].strip(): p for p in partner_rows if p.get("partner_id")} if partner_rows else None
    if by_zip is None:
        warnings.append("No ZIP file given: C05 and C06 skipped.")
    if expected is None:
        warnings.append("No expected-reports file given: C11 and the missing-reports list skipped.")
    if partners is None:
        warnings.append("No partner list given: C07 site-size comparison skipped (people per household is still checked).")
    else:
        unknown = sorted({(r.get("partner_id") or "").strip() for r in reports} - set(partners) - {""})
        if unknown:
            warnings.append(f"Partner IDs not in the partner list (size check skipped for them): {', '.join(unknown)}")

    results, unreadable, more_warnings, missing = run_checks(reports, by_zip, expected, partners, due)
    warnings += more_warnings
    order = {"likely error": 0, "worth a look": 1, "looks fine": 2}
    rows = sorted((to_row(x) for x in results), key=lambda r: (order[r["verdict"]], r["report_id"]))

    out_dir = os.path.dirname(os.path.abspath(a.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({k: excel_safe(v) for k, v in r.items()})

    counts = defaultdict(int)
    for r in rows:
        counts[r["verdict"]] += 1
    flagged = counts["likely error"] + counts["worth a look"]
    if rows and flagged / len(rows) > 0.30:
        warnings.append(f"{flagged} of {len(rows)} reports flagged (over 30%). A check may be too strict, or the file may be wrong.")

    print(json.dumps({
        "ok": True,
        "reporting_month": months[0] if months else None,
        "due_date": due.isoformat() if due else None,
        "reports_reviewed": len(rows),
        "likely_error": counts["likely error"],
        "worth_a_look": counts["worth a look"],
        "looks_fine": counts["looks fine"],
        "missing_reports": missing,
        "late_only": [r["report_id"] for r in rows if r["checks_failed"] == "C12"],
        "late_and_flagged": [r["report_id"] for r in rows if "C12" in r["checks_failed"] and r["checks_failed"] != "C12"],
        "could_not_read": unreadable,
        "warnings": warnings,
        "output": os.path.abspath(a.out),
    }, indent=2))


if __name__ == "__main__":
    main()

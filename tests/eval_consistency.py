"""Consistency eval for the partner-report-review skill.

The check script is deterministic, so any run-to-run difference in how many
flags staff see comes from Claude's chat layer. This runs fresh, headless
Claude Code sessions on the November files under a few realistic prompts
("scenarios"), and scores each run's first answer against the script run on
the SAME inputs:

  - overview table: report IDs, their order and their # numbers
  - summary line: the script's headline word for word, and reports reviewed,
    likely errors, worth a look, look fine
  - partners that haven't reported (IDs named, or "none"/skipped)
  - the script really ran (a check_reports.py Bash call whose JSON summary
    matches), rather than Claude doing the checks itself
  - Problem column vs the first sentence of whats_wrong (warning only)

Usage (from the repo root):
    py tests/eval_consistency.py                          # every scenario, 3 runs each (12 sessions)
    py tests/eval_consistency.py --scenarios full --runs 5
    py tests/eval_consistency.py --scenarios reports-only,terse --runs 2 --parallel 4
    py tests/eval_consistency.py --list                   # show the scenarios and prompts
    py tests/eval_consistency.py --self-test              # test the parser only (no Claude sessions)
    py tests/eval_consistency.py --rescore                # rescore saved runs, no new sessions

Needs the `claude` CLI on PATH. Each run uses your Claude account.
Results go to output/eval/<scenario>/ (git-ignored): per run the raw
stream-json log, the final answer (transcript.md) and the files the skill
wrote; plus output/eval/results.json. Exit code: 0 = every run matched; 1 = at least one mismatch; 2 = no mismatch,
but some runs could not be scored (API error or usage limit). After a usage
limit is hit, remaining runs are skipped.
"""
import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".claude/skills/partner-report-review/scripts/check_reports.py"
EVAL_DIR = ROOT / "output" / "eval"
SHOW_MAX = 15  # SKILL.md: "If there are more than 15 rows, show the first 15"

FILES = {
    "reports": "data/p4a_partner_reports_nov.csv",
    "by-zip": "data/p4a_partner_reports_nov_by_zip.csv",
    "expected": "data/p4a_expected_reports_nov.csv",
    "partners": "data/shared_partners.csv",
}
ALL4 = ["reports", "by-zip", "expected", "partners"]

# Each scenario: which files the script should be given (the expected result
# comes from running the script with exactly these), and the user prompt.
# {outdir} is the run's own output folder, so parallel runs don't collide.
SCENARIOS = {
    "full": {
        "inputs": ALL4,
        "prompt": (
            "I'm the Programs Manager. Here are the November partner report exports:\n"
            "- {reports}\n- {by-zip}\n- {expected}\n- {partners}\n\n"
            "Please review them. Write any output files to {outdir}/."
        ),
    },
    "reports-only": {
        "inputs": ["reports"],
        "prompt": (
            "I'm the Programs Manager. I only have the monthly reports export this time: "
            "{reports}\nCan you review it? Put any files you make in {outdir}/."
        ),
    },
    "terse": {
        "inputs": ALL4,
        "prompt": "check these: {reports} {by-zip} {expected} {partners} (output to {outdir})",
    },
    "messy": {
        "inputs": ALL4,
        "prompt": (
            "ok so nov numbers r in and leadership wants totals by the 8th lol. "
            "the exports are in data/ - the partner reports one, the by zip one, the "
            "expected reports one and the partner list (ignore the zip codes list). "
            "can u tell me whats wrong w them?? how many problems are there. "
            "save whatever u make in {outdir}"
        ),
    },
}
DEFAULT_SCENARIOS = list(SCENARIOS)

ALLOWED_TOOLS = [
    "Bash(py:*)", "Bash(python:*)", "Bash(python3:*)",
    "PowerShell(py:*)", "PowerShell(python:*)",  # Windows sessions often reach for PowerShell first
    "Bash(ls:*)", "Bash(head:*)", "Bash(cat:*)", "Bash(wc:*)",
    "Read", "Glob", "Grep", "Skill",
]

# ---------------------------------------------------------------- parsing

RID_RE = re.compile(r"\bR\d{5}\b")
NUM_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
NUM = r"(\d[\d,]*|" + "|".join(NUM_WORDS) + r")"
# up to 3 filler words between the number and the label ("6 look like likely errors")
GAP = r"(?:\s+[a-z']+){0,3}?\s+"
# Each key: patterns tried in order; the first that matches anywhere wins.
COUNT_RES = {
    # the number must be followed by "reports" ("checked the four exports" is not a report count)
    "reports_reviewed": [r"(?:reviewed|checked)(?:\s+(?:all|the|all the))?\s+" + NUM + r"(?:\s+[A-Za-z]+)?\s+reports?\b",
                         r"\bof the\s+" + NUM + r"\s+reports?\b"],
    "likely_error": [NUM + GAP + r"likely errors?", NUM + r"\s+(?:look|looks|are|seem)\s+like\s+(?:likely\s+)?errors?"],
    "worth_a_look": [NUM + GAP + r"worth a look"],
    "looks_fine": [NUM + GAP + r"looks? fine"],
    "missing_reports": [NUM + GAP + r"partners?\s+(?:haven't|have not|hasn't|has not|didn't|did not)\s+(?:yet\s+)?(?:reported|report|sent)"],
}
COUNT_RES = {k: [re.compile(p, re.I) for p in v] for k, v in COUNT_RES.items()}


def _num(s):
    s = s.lower().replace(",", "")
    return NUM_WORDS[s] if s in NUM_WORDS else int(s)


def strip_md(s):
    return re.sub(r"[*_`]", "", s).strip()


def norm_text(s):
    s = strip_md(s).lower().replace("’", "'")
    return re.sub(r"[^a-z0-9%]+", " ", s).strip()


def first_sentence(s):
    m = re.match(r"(.+?[.!?])(\s|$)", s.strip())
    return m.group(1) if m else s.strip()


def table_blocks(text):
    """Contiguous runs of markdown table lines, each as a list of cell lists."""
    blocks, cur = [], []
    for line in text.splitlines():
        t = line.strip()
        if t.startswith("|"):
            cells = [c.strip() for c in t.strip("|").split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                cur.append(cells)
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)
    return blocks


def parse_overview(text):
    """Rows of the first table that lists report IDs: [(num or None, report_id, problem text)].

    Finds the ID column by content, so bold/backtick IDs, a missing # column,
    '#1' numbering and extra columns all work.
    """
    for block in table_blocks(text):
        header, body = block[0], block[1:]
        rows = []
        for cells in body:
            idx = next((i for i, c in enumerate(cells) if RID_RE.fullmatch(strip_md(c))), None)
            if idx is None:
                continue
            num = None
            if idx > 0:
                m = re.fullmatch(r"#?\s*(\d+)", strip_md(cells[0]))
                num = int(m.group(1)) if m else None
            hdr = [norm_text(h) for h in header]
            pcol = next((i for i, h in enumerate(hdr) if h.startswith("problem")), len(cells) - 1)
            problem = strip_md(cells[pcol]) if pcol < len(cells) else ""
            rows.append((num, strip_md(cells[idx]), problem))
        if rows:
            return rows
    return []


def parse_counts(text):
    text = re.sub(r"[*`]", "", text)
    out = {}
    for key, rxs in COUNT_RES.items():
        for rx in rxs:
            m = rx.search(text)
            if m:
                out[key] = _num(next(g for g in m.groups() if g))
                break
    return out


# ---------------------------------------------------------------- script / Claude

def run_script(inputs, outdir):
    outdir.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(SCRIPT), "--out", str(outdir / "flagged_reports.csv")]
    for k in inputs:
        cmd += [f"--{k}", str(ROOT / FILES[k])]
    r = subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8")
    summary = json.loads(r.stdout)
    with open(outdir / "flagged_errors.csv", newline="", encoding="utf-8") as f:
        cards = [{"num": int(row["#"]), "report_id": row["report_id"].lstrip("'"),
                  "problem": first_sentence(row["whats_wrong"].lstrip("'"))}
                 for row in csv.DictReader(f)]
    return summary, cards


def build_prompt(name, outdir):
    p = SCENARIOS[name]["prompt"].replace("{outdir}", outdir.relative_to(ROOT).as_posix())
    for k, v in FILES.items():
        p = p.replace("{" + k + "}", v)
    return p


STOP = threading.Event()  # set when the account hits a usage limit: don't start more sessions
LIMIT_RE = re.compile(r"hit your .{0,20}limit|usage limit|rate limit|credit balance is too low|overloaded", re.I)


def infra_error(info):
    """A session that died for account/API reasons, not because of the skill."""
    if info.get("skipped"):
        return "skipped: an earlier run hit the account's usage limit"
    if info.get("error"):
        return f"log could not be parsed: {info['error']}"
    if info.get("is_error") and (info.get("terminal_reason") == "api_error" or LIMIT_RE.search(info.get("result") or "")):
        return f"API error: {(info.get('result') or '').strip()[:120]}"
    if not info.get("result") and not info.get("script_runs"):
        return "no answer and no tool calls (see stream.jsonl / stderr.txt)"
    return None


def run_claude(name, i, model, claude):
    if STOP.is_set():
        return {"skipped": True, "result": "", "is_error": True, "script_runs": [], "permission_denials": [],
                "skill_used": False}
    outdir = EVAL_DIR / name / f"run{i}"
    outdir.mkdir(parents=True, exist_ok=True)
    prompt = build_prompt(name, outdir)
    (outdir / "prompt.txt").write_text(prompt, encoding="utf-8")
    cmd = [claude, "-p", "--output-format", "stream-json", "--verbose",
           "--allowedTools", *ALLOWED_TOOLS]
    if model:
        cmd += ["--model", model]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, input=prompt, cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=900)
        log, err = r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        log, err = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or ""), "<<timed out>>"
    (outdir / "stream.jsonl").write_text(log, encoding="utf-8")
    if err:
        (outdir / "stderr.txt").write_text(err, encoding="utf-8")
    try:
        info = parse_stream(log)
    except Exception as e:  # one bad log must not sink the other runs
        info = {"result": "", "is_error": True, "error": repr(e), "script_runs": [], "permission_denials": [],
                "skill_used": False}
    if LIMIT_RE.search(info.get("result") or "") and info.get("is_error"):
        STOP.set()
    info["wall_s"] = round(time.time() - t0)
    (outdir / "transcript.md").write_text(info["result"] or "", encoding="utf-8")
    return info


def parse_stream(log):
    events = []
    for line in log.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    tool_uses, tool_results, texts, final = {}, {}, [], {}
    denials = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        if ev.get("subtype") == "permission_denied":
            denials.append(f"{ev.get('tool_name')}: {str(ev.get('message'))[:120]}")
        msg = ev.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if ev.get("type") == "assistant" and isinstance(content, list):
            for b in content:
                if b.get("type") == "tool_use":
                    tool_uses[b["id"]] = b
                elif b.get("type") == "text":
                    texts.append(b["text"])
        elif ev.get("type") == "user" and isinstance(content, list):
            for b in content:
                if b.get("type") == "tool_result":
                    c = b.get("content")
                    if isinstance(c, list):
                        c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
                    tool_results[b.get("tool_use_id")] = c or ""
        elif ev.get("type") == "result":
            final = ev

    script_runs = []
    for tid, tu in tool_uses.items():
        cmd = (tu.get("input") or {}).get("command", "")
        if tu.get("name") in ("Bash", "PowerShell") and "check_reports.py" in cmd:
            out = tool_results.get(tid, "")
            summary = None
            s, e = out.find("{"), out.rfind("}")
            if s != -1 and e > s:
                try:
                    summary = json.loads(out[s:e + 1])
                except ValueError:
                    pass
            script_runs.append({"command": cmd, "summary": summary})
    return {
        "result": final.get("result") or "",
        "all_text": "\n\n".join(texts),
        "is_error": final.get("is_error", not final),
        "terminal_reason": final.get("terminal_reason"),
        "cost_usd": final.get("total_cost_usd"),
        "num_turns": final.get("num_turns"),
        "permission_denials": denials,
        "skill_used": any(tu.get("name") == "Skill" or "SKILL.md" in json.dumps(tu.get("input"))
                          for tu in tool_uses.values()),
        "script_runs": script_runs,
    }


# ---------------------------------------------------------------- scoring

def score(text, summary, cards, script_runs):
    """Compare one answer with the script's output. Returns a dict with 'problems' (fail) and 'warnings'."""
    problems, warnings = [], []
    exp_ids = [c["report_id"] for c in cards]
    exp_shown = exp_ids[:SHOW_MAX]

    rows = parse_overview(text)
    seen = [rid for _, rid, _ in rows]
    if not rows and exp_ids:
        problems.append("no overview table found")
    missing = [r for r in exp_shown if r not in seen]
    extra = [r for r in seen if r not in exp_ids]
    dupes = sorted({r for r in seen if seen.count(r) > 1})
    if rows:
        if missing:
            problems.append(f"missing {missing}")
        if extra:
            problems.append(f"extra {extra}")
        if dupes:
            problems.append(f"duplicated {dupes}")
        if not missing and not extra and not dupes and seen != exp_shown:
            problems.append("order differs")
        nums = [n for n, _, _ in rows]
        if seen == exp_shown and any(n is not None for n in nums) and nums != [c["num"] for c in cards[:SHOW_MAX]]:
            problems.append(f"# numbers differ: {nums}")
        # the problem column should be the first sentence of whats_wrong, word for word
        exp_prob = {c["report_id"]: c["problem"] for c in cards}
        for _, rid, prob in rows:
            if rid in exp_prob and norm_text(prob) != norm_text(exp_prob[rid]):
                warnings.append(f"{rid} wording: {prob!r} vs script {exp_prob[rid]!r}")
    if len(exp_ids) > SHOW_MAX:
        more = len(exp_ids) - SHOW_MAX
        if not re.search(rf"\b{more}\s+more\b", text, re.I):
            warnings.append(f"didn't say '{more} more' beyond the first {SHOW_MAX}")

    # the script's ready-made headline should appear word for word (bold/backticks allowed)
    if summary.get("headline") and norm_text(summary["headline"]) not in norm_text(text):
        problems.append("headline not copied word for word")

    # summary counts, against the script's JSON
    stated = parse_counts(text)
    exp_missing = summary.get("missing_reports") or []
    expected_counts = {k: summary[k] for k in ("reports_reviewed", "likely_error", "worth_a_look", "looks_fine")}
    expected_counts["missing_reports"] = len(exp_missing)
    for key in ("likely_error", "worth_a_look"):
        if key not in stated:
            if expected_counts[key]:
                problems.append(f"{key} count not stated")
        elif stated[key] != expected_counts[key]:
            problems.append(f"{key} stated {stated[key]}, script {expected_counts[key]}")
    for key in ("reports_reviewed", "looks_fine", "missing_reports"):
        if key in stated and stated[key] != expected_counts[key]:
            problems.append(f"{key} stated {stated[key]}, script {expected_counts[key]}")
        elif key not in stated and key != "missing_reports":
            warnings.append(f"{key} count not stated")
    # no scenario uploads the distribution calendar, so the scheduled-date check never runs
    if re.search(r"\b(?:every|all(?: the)?) checks? (?:ran|were run|was run)", text, re.I):
        warnings.append("says every check ran, but the calendar check (scheduled dates) was skipped")
    exp_pids = [m["partner_id"] for m in exp_missing]
    named = [p for p in exp_pids if re.search(rf"\b{re.escape(p)}\b", text)]
    if exp_pids and named != exp_pids:
        problems.append(f"non-reporting partners not named: {[p for p in exp_pids if p not in named]}")

    # did Claude run the script, on the same inputs?
    ran = [r for r in script_runs if r["summary"] and r["summary"].get("ok")]
    if not script_runs:
        problems.append("script never ran (Claude did the checks itself?)")
    elif not ran:
        problems.append("script ran but no ok JSON summary came back")
    else:
        last = ran[-1]["summary"]
        diff = {k: (last.get(k), summary[k]) for k in ("cards", "likely_error", "worth_a_look", "reports_reviewed")
                if last.get(k) != summary[k]}
        if diff:
            problems.append(f"Claude's script run differs from expected inputs (claude, expected): {diff}")
    return {
        "table_ids": seen,
        "stated_counts": stated,
        "expected_counts": expected_counts,
        "script_calls": len(script_runs),
        "problems": problems,
        "warnings": warnings,
        "pass": not problems,
    }


# ---------------------------------------------------------------- self-test

def self_test():
    cards = [{"num": i + 1, "report_id": f"R3{i:04d}", "problem": f"Problem {i}."} for i in range(17)]
    summary = {"reports_reviewed": 90, "likely_error": 9, "worth_a_look": 8, "looks_fine": 73,
               "missing_reports": [{"partner_id": "P-010"}], "cards": 17}
    runs = [{"command": "py check_reports.py", "summary": {**summary, "ok": True}}]
    head = "I reviewed 90 November reports: **9 likely errors, 8 worth a look, 73 look fine.** 1 partner hasn't reported: P-010.\n\n"

    def table(rows, fmt="| {n} | {rid} | P-1 | Likely error | {p} |", hdr="| # | Report | Partner | Verdict | Problem (one line) |"):
        return "\n".join([hdr, "|---|---|---|---|---|"] + [fmt.format(n=c["num"], rid=c["report_id"], p=c["problem"]) for c in rows])

    ok15 = head + table(cards[:15]) + "\n\nThere are 2 more flagged reports."
    cases = {
        "plain, truncated at 15": (ok15, True),
        "bold IDs + backticks": (head + table(cards[:15], "| **{n}** | **{rid}** | `P-1` | Likely | {p} |") + "\n2 more.", True),
        "no # column, extra column": (head + table(cards[:15], "| {rid} | P-1 | Pantry | Likely | {p} | x |",
                                                  "| Report | Partner | Kind | Verdict | Problem | Late |") + "\n2 more", True),
        "#1 style numbers": (head + table(cards[:15], "| #{n} | {rid} | P-1 | Likely | {p} |") + " 2 more", True),
        "one row missing": (head + table(cards[:14]), False),
        "wrong count": (ok15.replace("9 likely", "10 likely"), False),
        "no table": (head + "Everything looks fine.", False),
        "empty answer": ("", False),
        "words for numbers": (ok15.replace("9 likely errors, 8 worth", "nine likely errors, eight worth"), True),
        "'look like likely errors'": (ok15.replace("9 likely errors, 8 worth a look", "9 look like likely errors, 8 are worth a look"), True),
        "'checked the four exports' isn't a report count": ("I checked the four exports you named.\n\n" + ok15, True),
    }
    bad = 0
    for name, (text, want) in cases.items():
        s = score(text, summary, cards, runs)
        ok = s["pass"] == want
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name}: pass={s['pass']} {s['problems']}")
    s = score(ok15, summary, cards, [])
    ok = not s["pass"] and any("never ran" in p for p in s["problems"])
    bad += not ok
    print(f"{'ok  ' if ok else 'FAIL'} no script call is a failure: {s['problems']}")
    s = score(ok15.replace("| Problem 3. |", "| Problem three. |"), summary, cards, runs)
    ok = s["pass"] and s["warnings"]
    bad += not ok
    print(f"{'ok  ' if ok else 'FAIL'} reworded problem is a warning: {s['warnings']}")
    print("\nself-test", "passed" if not bad else f"FAILED ({bad})")
    return bad == 0


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenarios", default=",".join(DEFAULT_SCENARIOS),
                    help=f"comma-separated, or 'all' (default: all). Choices: {', '.join(SCENARIOS)}")
    ap.add_argument("--runs", type=int, default=3, help="runs per scenario (default 3)")
    ap.add_argument("--parallel", type=int, default=3)
    ap.add_argument("--model", default=None)
    ap.add_argument("--list", action="store_true", help="print the scenarios and exit")
    ap.add_argument("--self-test", action="store_true", help="test the parser/scorer only, no Claude sessions")
    ap.add_argument("--rescore", action="store_true", help="rescore the saved runs in output/eval/, no new sessions")
    args = ap.parse_args()

    if args.self_test:
        sys.exit(0 if self_test() else 1)
    names = list(SCENARIOS) if args.scenarios == "all" else [s.strip() for s in args.scenarios.split(",") if s.strip()]
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        sys.exit(f"Unknown scenario(s) {unknown}. Choices: {', '.join(SCENARIOS)}")
    if args.list:
        for n in SCENARIOS:
            print(f"[{n}] inputs: {', '.join(SCENARIOS[n]['inputs'])}\n{build_prompt(n, EVAL_DIR / n / 'runN')}\n")
        return

    claude = shutil.which("claude")
    if not claude and not args.rescore:
        sys.exit("The `claude` CLI isn't on PATH.")

    expected = {}
    for n in names:
        sdir = EVAL_DIR / n / "script"
        if not args.rescore and (EVAL_DIR / n).exists():
            shutil.rmtree(EVAL_DIR / n)
        expected[n] = run_script(SCENARIOS[n]["inputs"], sdir)
        summ, cards = expected[n]
        print(f"[{n}] script flags {len(cards)} ({summ['likely_error']} likely, {summ['worth_a_look']} worth a look), "
              f"{len(summ['missing_reports'])} not reported: {', '.join(c['report_id'] for c in cards)}")

    jobs = [(n, i) for n in names for i in range(1, args.runs + 1)]
    if args.rescore:
        jobs = [(n, int(p.name[3:])) for n in names for p in sorted((EVAL_DIR / n).glob("run*")) if p.is_dir()]
        infos = [parse_stream((EVAL_DIR / n / f"run{i}" / "stream.jsonl").read_text(encoding="utf-8")) for n, i in jobs]
        for (n, i), info in zip(jobs, infos):
            (EVAL_DIR / n / f"run{i}" / "transcript.md").write_text(info["result"], encoding="utf-8")
    else:
        print(f"\nStarting {len(jobs)} Claude sessions, {args.parallel} at a time...\n")
        with ThreadPoolExecutor(args.parallel) as pool:
            infos = list(pool.map(lambda j: run_claude(j[0], j[1], args.model, claude), jobs))

    report, total_cost = [], 0.0
    for (n, i), info in zip(jobs, infos):
        summ, cards = expected[n]
        infra = infra_error(info)
        if infra:  # not the skill's fault: don't score it as a mismatch
            s = {"table_ids": [], "stated_counts": {}, "script_calls": len(info["script_runs"]),
                 "problems": [], "warnings": [], "pass": False, "infra_error": infra}
        else:
            s = score(info["result"], summ, cards, info["script_runs"])
            if info["is_error"]:
                s["problems"].insert(0, "session ended with an error (see stream.jsonl)")
                s["pass"] = False
        if info["permission_denials"]:
            s["warnings"].append(f"permission denied: {info['permission_denials']}")
        total_cost += info.get("cost_usd") or 0
        report.append({"scenario": n, "run": i, "cost_usd": info.get("cost_usd"), "num_turns": info.get("num_turns"),
                       "wall_s": info.get("wall_s"), "skill_used": info["skill_used"], **s})
        status = "ERROR" if s.get("infra_error") else "PASS" if s["pass"] else "FAIL"
        if s.get("infra_error"):
            print(f"{n:>12} run {i}: ERROR {s['infra_error']}")
            continue
        c = s["stated_counts"]
        print(f"{n:>12} run {i}: {status} {len(s['table_ids']):>2} rows, stated "
              f"{c.get('likely_error', '?')} likely / {c.get('worth_a_look', '?')} worth a look / "
              f"{c.get('missing_reports', '-')} not reported, script calls {s['script_calls']}")
        for p in s["problems"]:
            print(f"{'':>14}- {p}")
        for w in s["warnings"]:
            print(f"{'':>14}~ {w}")

    print()
    for n in names:
        rs = [r for r in report if r["scenario"] == n and not r.get("infra_error")]
        errs = sum(1 for r in report if r["scenario"] == n and r.get("infra_error"))
        print(f"{n:>12}: {sum(r['pass'] for r in rs)}/{len(rs)} scored runs passed"
              f"{f', {errs} not scored (API/limit errors)' if errs else ''}; row counts seen "
              f"{sorted({len(r['table_ids']) for r in rs})}")
    scored = [r for r in report if not r.get("infra_error")]
    passed = sum(r["pass"] for r in scored)
    print(f"\n{passed}/{len(scored)} scored runs matched the script"
          f"{f' ({len(report) - len(scored)} runs not scored: API/limit errors)' if len(scored) < len(report) else ''}."
          f" Cost about ${total_cost:.2f}.")
    if STOP.is_set():
        print("The account hit a usage limit; later runs were skipped. Rerun once it resets.")
    out = {n: {"expected_ids": [c["report_id"] for c in expected[n][1]],
               "expected_summary": {k: expected[n][0][k] for k in ("reports_reviewed", "likely_error", "worth_a_look",
                                                                   "looks_fine", "missing_reports", "cards")}}
           for n in names}
    (EVAL_DIR / "results.json").write_text(json.dumps({"scenarios": out, "runs": report}, indent=2), encoding="utf-8")
    print(f"Transcripts and results.json in {EVAL_DIR.relative_to(ROOT).as_posix()}/")
    if passed < len(scored):
        sys.exit(1)  # the skill disagreed with the script
    sys.exit(2 if len(scored) < len(report) else 0)  # 2 = some runs couldn't be scored


if __name__ == "__main__":
    main()

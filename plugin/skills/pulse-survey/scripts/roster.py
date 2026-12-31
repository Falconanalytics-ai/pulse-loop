"""Turn an employee export into what a survey needs, and nothing more.

    python roster.py export.xlsx --out work/roster.json [--use department="Cost Center"] [--include-contractors] [--no-names]
    python roster.py --counts "Sales=40; Engineering=100" --out work/roster.json          no employee list at all

Prints counts only. Names stay in roster.json, where they are used to remove names from comments.
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from table import plain, table

# What each column may be called, best first. Covers common Workday, SAP, BambooHR and ADP headings.
CALLED = {
    "id": ["employee id", "worker id", "employee number", "employee", "person id", "associate id", "user id", "file number", "id"],
    "name": ["preferred name", "worker", "full name", "legal name", "employee name", "name", "display name", "full legal name", "preferred full name"],
    "first": ["preferred first name", "first name", "legal first name", "given name"],
    "last": ["preferred last name", "last name", "legal last name", "surname", "family name"],
    "department": ["department", "department name", "home department", "business unit", "division", "function", "cost center name", "cost center",
                   "supervisory organization", "organization"],
    "status": ["worker status", "employee status", "employment status", "active status", "status", "position status", "active"],
    "type": ["worker type", "employee type", "employment type", "worker category", "contingent worker type"],
    "leave": ["on leave", "currently on leave", "leave status"],
}
KNOWN = {n for names in CALLED.values() for n in names}
SENSITIVE = r"birth|gender|sex\b|race|ethnic|salary|\bpay\b|compensation|bonus|grade|rating|performance|ssn|social|national id|passport|disab|veteran|religio|marital|address|phone|bank"
SAFE_SIZE = 10          # with half of them replying, a department of 10 still gives 5 answers
OTHER, SKIP = "Another department", "Prefer not to say"


def match(headers, chosen):
    found = {}
    for field, names in CALLED.items():
        options = {plain(h): h for h in headers if h}
        found[field] = next((options[n] for n in names if n in options and options[n] not in found.values()), None)
    for field, header in chosen.items():
        if field not in CALLED or header not in headers:
            sys.exit(f"Can't use {header!r} for {field!r}. Columns in the file: {', '.join(h for h in headers if h)}")
        found[field] = header
    return found


def clean_unit(text):
    """'Support East (Dana Whitlock)' -> 'Support East', because Workday adds the manager's name."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", text).strip()


def form_choices(sizes):
    """Departments people can pick on the form. Small ones are merged, so a choice never points at a few people."""
    big = {d: n for d, n in sizes.items() if n >= SAFE_SIZE}
    small = {d: n for d, n in sizes.items() if n < SAFE_SIZE}
    if small and sum(small.values()) < SAFE_SIZE and big:           # still too few, so add the next smallest
        d = min(big, key=big.get)
        small[d] = big.pop(d)
    return dict(sorted(big.items())), small


def too_small(sizes):
    """Departments that get no results of their own."""
    return sorted(d for d, n in sizes.items() if n < SAFE_SIZE)


def employees(records, col, contractors=False, no_names=False):
    """Who to survey: [(row number, department)], every name in the file, and who was left out."""
    get = lambda r, f: r.get(col[f], "") if col[f] else ""           # noqa: E731

    left_out, kept, names, seen = Counter(), [], set(), set()
    for n, r in enumerate(records):
        # "Dana Whitlock (On Leave)" and "Whitlock, Dana" both happen.
        full = get(r, "name") or f"{get(r, 'first')} {get(r, 'last')}"
        words = [w for w in re.split(r"[\s,]+", re.sub(r"\([^)]*\)", "", full)) if len(w) > 1]
        if not words and not (no_names and any(r.values())):
            left_out["blank row"] += 1
            continue
        names.update(words)                                         # everyone, because comments mention leavers too
        key = get(r, "id") or (n if no_names else full.lower())
        status, kind = get(r, "status").lower(), get(r, "type").lower()
        if key in seen:
            left_out["listed twice"] += 1
        elif re.search(r"terminat|inactive|former|separated|retired|^(no|n|t|false|0)$", status):
            left_out["no longer employed"] += 1
        elif "leave" in status or "on leave" in full.lower() or get(r, "leave").lower() in ("yes", "y", "true", "1", "on leave"):
            left_out["on leave"] += 1
        elif not contractors and re.search(r"contract|contingent|temp|agency|consultant|vendor", kind):
            left_out["contractor"] += 1
        elif not clean_unit(get(r, "department")):
            left_out["no department"] += 1
        else:
            kept.append((n, clean_unit(get(r, "department"))))
        seen.add(key)
    return kept, names, left_out


def save(out, sizes, names, **told):
    """Write what later steps need, and print what Claude may see."""
    big, merged = form_choices(sizes)
    choices = dict(big, **({OTHER: sum(merged.values())} if merged else {}))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps({"names": sorted(names), "departments": sorted(sizes), "choices": choices, "merged": sorted(merged), "small": too_small(sizes), "people": sum(sizes.values())}), "utf-8")
    no_names = {} if names else {"tell_HR": "There is no list of names, so names in comments can't be looked up. Words that look like names are removed instead, and some will slip through."}
    print(json.dumps({"people_to_survey": sum(sizes.values()), **told, "form_choices": [*choices, SKIP], "people_per_choice": choices,
                      "merged_because_small": sorted(merged), **no_names}, indent=2, ensure_ascii=False))


def typed(text):
    """'Sales=40; Engineering=100' -> {'Sales': 40, 'Engineering': 100}"""
    sizes = Counter()
    for part in filter(str.strip, text.split(";")):
        found = re.fullmatch(r"\s*(.+?)\s*=\s*(\d+)\s*", part)
        if not found:
            sys.exit(f"Can't read {part.strip()!r}. Write it as: Sales=40; Engineering=100")
        sizes[found[1]] += int(found[2])
    if not sum(sizes.values()):
        sys.exit("No headcounts were given.")
    return sizes


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", nargs="?")
    p.add_argument("--out", default="work/roster.json")
    p.add_argument("--use", action="append", default=[], metavar="FIELD=COLUMN")
    p.add_argument("--include-contractors", action="store_true")
    p.add_argument("--no-names", action="store_true", help="the export has no names, or HR would rather not use them")
    p.add_argument("--counts", help="headcounts instead of an export")
    a = p.parse_args()
    if a.counts:
        return save(a.out, typed(a.counts), set())
    if not a.file:
        sys.exit("Give an export, or headcounts with --counts.")

    headers, records = table(a.file, KNOWN)
    col = match(headers, dict(u.split("=", 1) for u in a.use))
    if not col["department"]:
        sys.exit(f"No department column found. Ask which one to use, then add --use department=\"...\". Columns: {', '.join(h for h in headers if h)}")
    if a.no_names:
        col.update(name=None, first=None, last=None)
    elif not col["name"] and not (col["first"] and col["last"]):
        sys.exit("No name column found. They are used to remove names from comments. Add --use name=\"...\", or --no-names to go on without them.")
    kept, names, left_out = employees(records, col, a.include_contractors, a.no_names)
    sizes = Counter(department for _, department in kept)
    if not sizes:
        sys.exit("Nobody is left to survey. Check the status and department columns.")

    used = {h for h in col.values() if h}
    save(a.out, sizes, names, left_out=dict(left_out), columns_used={f: h for f, h in col.items() if h},
         sensitive_columns_ignored=[h for h in headers if h and h not in used and re.search(SENSITIVE, plain(h))])


if __name__ == "__main__":
    main()

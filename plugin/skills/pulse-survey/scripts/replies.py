"""Turn the form's replies into results that are safe to share.

    python replies.py clean responses.xlsx --roster work/roster.json --out work/replies.json
    python replies.py report work/themes.json --replies work/replies.json --roster work/roster.json --out pulse-results.html

clean   removes names, sets serious and self-identifying comments aside, and prints the comments to read
report  checks the themes, counts them, hides small groups and writes the results page. Refuses if a check fails

themes.json: {"headline": "...", "themes": [{"title": "...", "summary": "...", "comment_ids": ["c1", "c4"]}]}
"""
import argparse
import html
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

from checks import MIN, hide_small, screen, theme_problems
from roster import OTHER, SKIP
from table import plain, table

ABOUT_PERSON = r"^(name|full name|email|email address|username|user name|respondent|responder s email|last name|first name)$"
ABOUT_FORM = r"^(id|start time|completion time|last modified time|timestamp|language|total points|quiz feedback|time taken.*)$"
SCALE = {"strongly disagree": 1, "disagree": 2, "neither": 3, "neutral": 3, "neither agree nor disagree": 3, "agree": 4, "strongly agree": 5}


def as_score(text):
    t = text.strip().lower()
    if t in SCALE:
        return SCALE[t]
    m = re.match(r"([1-5])(\.0)?\b", t)
    return int(m[1]) if m else None


def share(values, test):
    filled = [v for v in values if v]
    return sum(bool(test(v)) for v in filled) / len(filled) if filled else 0


def clean(a):
    roster = json.loads(Path(a.roster).read_text("utf-8"))
    headers, records = table(a.file, {"id", "start time", "completion time", "timestamp", "email", "name"})
    records = [r for r in records if any(r.values())]
    values = {h: [r[h] for r in records] for h in headers if h}
    named = [h for h in values if re.search(ABOUT_PERSON, plain(h)) and any(v and v.lower() != "anonymous" for v in values[h])]
    if named and not a.ignore_names:
        sys.exit(f"STOP. The form recorded who replied (column: {', '.join(named)}). If employees were told it wouldn't, tell HR before going "
                 "any further. To go on without using those columns, HR has to agree, then add --ignore-names.")
    asked = [h for h in values if not re.search(f"{ABOUT_PERSON}|{ABOUT_FORM}", plain(h)) and not plain(h).startswith("points ") and not plain(h).startswith("feedback ")]
    choices = {*roster["choices"], OTHER, SKIP}
    department = max(asked, key=lambda h: share(values[h], choices.__contains__), default=None)
    if department and share(values[department], choices.__contains__) < 0.5:
        department = None
    rest = [h for h in asked if h != department]
    score = max(rest, key=lambda h: share(values[h], lambda v: as_score(v) and len(v) < 40), default=None)
    if not score or share(values[score], lambda v: as_score(v) and len(v) < 40) < 0.8:
        sys.exit(f"No column with 1 to 5 scores found. Questions in the file: {', '.join(asked)}")
    comment = max((h for h in rest if h != score), key=lambda h: sum(map(len, values[h])), default=None)

    scores, comments, aside = [], [], {"urgent": [], "hold": []}
    for n, r in enumerate(records, 1):
        if as_score(r[score]):
            scores.append([r[department] if department and r[department] in choices else SKIP, as_score(r[score])])
        if comment and r[comment]:
            kind, text = screen(r[comment], roster["names"])
            comments.append(text) if kind == "ok" else aside[kind].append(n)
    random.shuffle(comments)                                        # so an id says nothing about when it came in
    ids = {f"c{i}": t for i, t in enumerate(comments, 1)}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({"question": score, "open_question": comment, "scores": scores, "comments": ids,
                                       "aside": {k: len(v) for k, v in aside.items()}}, ensure_ascii=False), "utf-8")
    heads, got = roster["choices"], Counter(d for d, _ in scores)
    print(json.dumps({
        "replies": len(scores), "people_invited": roster["people"],
        "enough_to_report": len(scores) >= MIN,
        "warning": [f"{d} has more replies than people, so some may have answered twice" for d in got if d in heads and got[d] > heads[d]],
        "serious_comments_for_HR_to_read_in_the_form": {"reply_numbers": aside["urgent"], "note": "Reply 1 is the first row under the headings."},
        "set_aside_because_they_identify_someone": len(aside["hold"]), "comments": ids}, indent=2, ensure_ascii=False))


def report(a):
    roster, data = (json.loads(Path(p).read_text("utf-8")) for p in (a.roster, a.replies))
    draft, comments = json.loads(Path(a.themes).read_text("utf-8")), data["comments"]
    if len(data["scores"]) < MIN:
        sys.exit(f"Only {len(data['scores'])} people replied. Nothing can be shown for fewer than {MIN}.")
    problems = theme_problems(draft["themes"], comments, roster["names"], roster["departments"])
    kind, safe = screen(draft["headline"], roster["names"])
    if kind != "ok" or safe != draft["headline"]:
        problems.append("The headline names or points to a person.")
    if problems:
        sys.exit("NOT WRITTEN. Fix the themes and run this again:\n" + "\n".join(f"- {p}" for p in problems))

    groups = {}
    for d, s in data["scores"]:
        groups.setdefault(d, []).append(s)
    everyone, e = [s for _, s in data["scores"]], html.escape
    themes = sorted(draft["themes"], key=lambda t: -len(t["comment_ids"]))
    top = max((len(t["comment_ids"]) for t in themes), default=1)
    bars = "".join(f"<li><p class=t><b>{e(t['title'])}</b><b>{len(t['comment_ids'])}</b></p><i style='width:{100 * len(t['comment_ids']) / top:.0f}%'></i>"
                   f"<p>{e(t['summary'])}</p></li>" for t in themes) or f"<li><p>No theme was raised by {MIN} or more people.</p></li>"
    table_rows = "".join(f"<tr><th scope=row>{e(r['group'])}</th><td>{r['score']:.1f}</td><td>{r['people']}</td></tr>" if r["people"] else
                         f"<tr><th scope=row>{e(r['group'])}</th><td colspan=2>Hidden to protect a small group</td></tr>" for r in hide_small(groups))
    spread = Counter(everyone)
    columns = "".join(f"<div><b>{spread[n]}</b><i style='height:{100 * spread[n] / max(spread.values()):.0f}px'></i><span>{n}</span></div>" for n in range(1, 6))
    aside = data["aside"]["urgent"] + data["aside"]["hold"]
    figures = [(f"{sum(everyone) / len(everyone):.1f}", "average out of 5"), (f"{len(everyone) / roster['people']:.0%}", f"replied, {len(everyone):,} of {roster['people']:,} people"),
               (f"{len(comments):,}", "comments read")]
    page = (Path(__file__).parent / "results.html").read_text("utf-8")
    for key, value in {"HEADLINE": e(draft["headline"]), "LABEL": f"<p class=l>{e(a.label)}</p>" if a.label else "", "QUESTION": e(data["question"]), "OPEN": e(data["open_question"] or ""), "THEMES": bars,
                       "ROWS": table_rows, "COLUMNS": columns, "FIGURES": "".join(f"<div><b>{v}</b><span>{l}</span></div>" for v, l in figures),
                       "NOTE": f"Themes count comments, and one comment can support more than one theme. Nothing is shown for fewer than {MIN} people. "
                               + (f"{aside} comment{'s were' if aside > 1 else ' was'} left out because of what {'they' if aside > 1 else 'it'} contained. " if aside else "")
                               + "Themes were written with AI and checked by HR."}.items():
        page = page.replace("{{" + key + "}}", value)
    Path(a.out).write_text(page, "utf-8")
    print(f"Wrote {a.out}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    c, r = sub.add_parser("clean"), sub.add_parser("report")
    c.add_argument("file")
    c.add_argument("--ignore-names", action="store_true")
    r.add_argument("themes")
    r.add_argument("--label", default="", help="a line above the headline, such as: Sample from a made-up company")
    r.add_argument("--replies", default="work/replies.json")
    for x, out in ((c, "work/replies.json"), (r, "pulse-results.html")):
        x.add_argument("--roster", default="work/roster.json")
        x.add_argument("--out", default=out)
    a = p.parse_args()
    {"clean": clean, "report": report}[a.command](a)


if __name__ == "__main__":
    main()

"""Turn the form's replies into results that are safe to share.

    python replies.py clean responses.xlsx --plan work/plan.json --roster work/roster.json --out work/replies.json
    python replies.py report work/themes.json --replies work/replies.json --roster work/roster.json --out pulse-results.html

clean   removes names, sets serious and self-identifying comments aside, and prints the comments to read
report  checks the themes, counts them, hides small groups and writes the results page. Refuses if a check fails

themes.json: {"headline": "...", "themes": [{"title": "...", "summary": "...", "comment_ids": ["c1", "c4"]}],
              "not_in_a_theme": ["c7"], "next_step": "..."}

The page says it is a draft until HR approves it and report is run again with --approved.
"""
import argparse
import html
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

from checks import MIN, hide_small, mask_likely_names, screen, theme_problems
from roster import OTHER, SAFE_SIZE, SKIP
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


def same(header, question):
    """Forms may number a repeated question, as in 'My workload is manageable.2' or '... (2)'."""
    return re.sub(r"\s*\d+$", "", plain(header)) == re.sub(r"\s*\d+$", "", plain(question))


def from_plan(plan, headers):
    """Match columns to the questions HR approved. A question asked in two sections has two columns."""
    questions = [{**q, "columns": [h for h in headers if same(h, q["text"])], "scores": []} for q in plan["questions"]]
    if lost := [q["text"] for q in questions if not q["columns"]]:
        sys.exit(f"These approved questions are not in the file, so the wording on the form may have changed: {'; '.join(lost)}. "
                 f"Columns in the file: {'; '.join(headers)}")
    comment = next((h for h in headers if same(h, plan.get("open_question") or "-")), None)
    if plan.get("open_question") and not comment:
        sys.exit(f"The approved open question is not in the file: {plan['open_question']}. Columns in the file: {'; '.join(headers)}")
    return questions, comment


def from_looks(headers, values):
    """No plan, so go by what the answers look like: scores from 1 to 5, and the longest text."""
    scored = [h for h in headers if share(values[h], lambda v: as_score(v) and len(v) < 40) >= 0.8]
    if not scored:
        sys.exit(f"No column with 1 to 5 scores found. Questions in the file: {', '.join(headers)}")
    return ([{"text": h, "for": "everyone", "columns": [h], "scores": []} for h in scored],
            max((h for h in headers if h not in scored), key=lambda h: sum(map(len, values[h])), default=None))


def clean(a):
    roster = json.loads(Path(a.roster).read_text("utf-8"))
    headers, records = table(a.file, {"id", "start time", "completion time", "timestamp", "email", "name"})
    records = [r for r in records if any(r.values())]
    values = {h: [r[h] for r in records] for h in headers if h}
    named = [h for h in values if re.search(ABOUT_PERSON, plain(h)) and any(v and v.lower() != "anonymous" for v in values[h])]
    if named and not a.ignore_names:
        sys.exit(f"STOP. The form recorded who replied (column: {', '.join(named)}). If employees were told it wouldn't, tell HR before going "
                 "any further. To go on without using those columns, HR has to agree, then add --ignore-names.")
    asked = [h for h in values if not re.search(f"{ABOUT_PERSON}|{ABOUT_FORM}", plain(h)) and not plain(h).startswith(("points ", "feedback "))]
    choices = {*roster["choices"], OTHER, SKIP}
    department = max(asked, key=lambda h: share(values[h], choices.__contains__), default=None)
    if department and share(values[department], choices.__contains__) < 0.5:
        department = None
    rest = [h for h in asked if h != department]
    questions, comment = from_plan(json.loads(Path(a.plan).read_text("utf-8")), rest) if a.plan else from_looks(rest, values)

    comments, aside, replied = [], {"urgent": [], "hold": []}, []
    for n, r in enumerate(records, 1):
        where = r[department] if department and r[department] in choices else SKIP
        replied.append(where)
        for q in questions:
            if score := next((as_score(r[h]) for h in q["columns"] if as_score(r[h])), None):
                q["scores"].append([where, score])
        if comment and r[comment]:
            kind, text = screen(r[comment], roster["names"])
            if text and not roster["names"]:
                text = mask_likely_names(text, roster["departments"])
            comments.append(text) if kind == "ok" else aside[kind].append(n)
    random.shuffle(comments)                                        # so an id says nothing about when it came in
    ids = {f"c{i}": t for i, t in enumerate(comments, 1)}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    for q in questions:
        random.shuffle(q["scores"])                                 # so one person's answers can't be lined up
    Path(a.out).write_text(json.dumps({"questions": [{k: q[k] for k in ("text", "for", "scores")} for q in questions],
                                       "open_question": comment, "replied": Counter(replied), "comments": ids,
                                       "aside": {k: len(v) for k, v in aside.items()}}, ensure_ascii=False), "utf-8")
    heads, got = roster["choices"], Counter(replied)
    warnings = [f"{d} has more replies than people, so some may have answered twice or the link was passed on" for d in got if d in heads and got[d] > heads[d]]
    if len(replied) > roster["people"]:
        warnings.append("There are more replies than people invited. Don't share results until HR knows why.")
    if not roster["names"]:
        warnings.append("No list of names was used, so a name may have slipped through in a comment. Never repeat one.")
    print(json.dumps({
        "replies": len(replied), "people_invited": roster["people"],
        "enough_to_report": len(replied) >= MIN,
        "answers_per_question": {q["text"]: len(q["scores"]) for q in questions},
        "warning": warnings,
        "serious_comments_for_HR_to_read_in_the_form": {"reply_numbers": aside["urgent"], "note": "Reply 1 is the first row under the headings."},
        "set_aside_because_they_identify_someone": len(aside["hold"]), "comments": ids}, indent=2, ensure_ascii=False))


def stands_out(groups, shown, compared=None):
    """Departments that differ from everyone else by more than chance would explain.

    Small gaps between averages are mostly luck. The bar rises with the number of departments compared,
    because the more you look at, the more likely one looks odd by accident.
    """
    from statistics import NormalDist, mean, variance
    bar, found = NormalDist().inv_cdf(1 - 0.025 / max(compared or len(shown), 1)), []
    for g in shown:
        mine, rest = groups[g], [s for d, v in groups.items() if d != g for s in v]
        if len(mine) < 10 or len(rest) < 10:                        # too few to say anything
            continue
        error = (variance(mine) / len(mine) + variance(rest) / len(rest)) ** 0.5
        strict = bar + (bar ** 3 + bar) / (4 * (len(mine) - 1))       # small groups swing more, so ask more of them
        if error and abs(mean(mine) - mean(rest)) / error > strict:
            found.append((g, mean(mine), mean(rest)))
    return found


def draft_problems(draft, roster, comments):
    """Problems with the draft as a whole. The rules for each theme are in checks.py."""
    themes = [{**t, "summary": f"{t['summary']} {t.get('counts_if', '')}"} for t in draft["themes"]]      # both are shown, so check both
    found = theme_problems(themes, comments, roster["names"], roster["departments"])
    for t in draft["themes"]:
        if not t.get("counts_if"):
            found.append(f"'{t['title']}' has no counts_if. Say in one sentence which comments count, then sort them by it.")
        if wrong := [i for i in t.get("unsure_ids", []) if i not in comments or i in t["comment_ids"]]:
            found.append(f"'{t['title']}' has unsure_ids that don't exist or are already counted: {', '.join(wrong)}.")
    for part in ("headline", "next_step"):
        text = draft.get(part) or ""
        if screen(text, roster["names"]) != ("ok", text):
            found.append(f"The {part.replace('_', ' ')} names or points to a person.")
    if len(draft["headline"].split()) > 14:
        found.append("The headline is longer than 14 words.")
    if any(len(t["title"].split()) > 7 for t in draft["themes"]):
        found.append("A theme title is longer than 7 words.")
    placed = {i for t in draft["themes"] for i in t["comment_ids"] + t.get("unsure_ids", [])}
    loose = set(draft.get("not_in_a_theme", []))
    if placed & loose:
        found.append(f"These comments are both in a theme and in not_in_a_theme: {', '.join(sorted(placed & loose))}.")
    if missing := set(comments) - placed - loose:
        found.append(f"These comments are not accounted for. Read each again, then add it to a theme or to not_in_a_theme: {', '.join(sorted(missing))}.")
    return found


def split_bar(scores):
    """A bar split into disagree, neither and agree, and the same numbers for a legend."""
    parts = [("no", "Disagree", sum(s < 3 for s in scores)), ("mid", "Neither", sum(s == 3 for s in scores)), ("yes", "Agree", sum(s > 3 for s in scores))]
    return "".join(f"<span class={c} style='flex:{n}' title='{label}: {n}'></span>" for c, label, n in parts if n), parts


def each_department(q, questions_split):
    """The same question for each department that got it, when more than one did."""
    if q["for"] == "everyone" or len(q["for"]) < 2:
        return ""                                                   # everyone's questions are in the department table
    groups = {d: [s for where, s in q["scores"] if where == d] for d in q["for"]}
    shown = [r["group"] for r in hide_small(groups) if r["people"]]
    lines = "".join(f"<div class=e><span>{html.escape(d)}</span><div class=bar>{split_bar(groups[d])[0]}</div>"
                    f"<span>{sum(s > 3 for s in groups[d]) / len(groups[d]):.0%} agree, {len(groups[d])} answers</span></div>" for d in shown)
    if len(shown) < len(groups):
        lines += "<p class=w>Some departments are hidden to protect a small group.</p>"
    if len(shown) > 1:
        # Two departments are one comparison. With more, each is compared with the rest.
        found = stands_out({d: groups[d] for d in shown}, shown, (1 if len(shown) == 2 else len(shown)) * questions_split)
        lines += ("<p class=w>The gap is bigger than chance would explain.</p>" if found and len(shown) == 2
                  else f"<p class=w>Differs from the others by more than chance would explain: {html.escape(', '.join(g for g, _, _ in found))}.</p>" if found
                  else "<p class=w>No clear difference between them. A gap this size could be chance.</p>")
    return lines


def question_block(q, questions_split):
    """One question as a bar: how many disagree, are in the middle, and agree."""
    e, scores = html.escape, [s for _, s in q["scores"]]
    who = "Everyone" if q["for"] == "everyone" else "Asked in " + ", ".join(q["for"])
    head = f"<li><p class=t><b>{e(q['text'])}</b></p><p class=w>{e(who)}. "
    if len(scores) < MIN:
        return head + f"Hidden, because fewer than {MIN} people answered.</p></li>"
    bar, parts = split_bar(scores)
    words = "".join(f"<span><i class={c}></i>{label} {n / len(scores):.0%}</span>" for c, label, n in parts)
    return head + f"{len(scores)} answers, average {sum(scores) / len(scores):.1f} out of 5</p><div class=bar>{bar}</div><p class=k>{words}</p>{each_department(q, questions_split)}</li>"


def together(roster):
    """What to call the small departments and the one they are combined with."""
    merged = roster.get("merged", [])
    return " and ".join(merged) + ", combined" if 0 < len(merged) < 4 else OTHER


def small_lines(roster):
    """Names each department that is too small, so nobody wonders where it went."""
    return [f"{d} has fewer than {SAFE_SIZE} people, so it gets no scores or comments of its own. Its scores count in the company total." for d in roster.get("small", [])]


def department_table(shared, replied, heads):
    """Averages by department, for the questions everyone got. Returns the table and lines on the gaps."""
    if not shared:
        return "", ["No question went to everyone, so departments can't be compared."]
    e, found, lows, cells, scored = html.escape, [], {}, {}, {}
    for q in shared:
        groups = {}
        for d, s in q["scores"]:
            groups.setdefault(d, []).append(s)
        cells[q["text"]] = {r["group"]: r for r in hide_small(groups)} if groups else {}
        scored[q["text"]] = groups
    # A department hidden for one question is hidden for all of them, or the gaps would give it away.
    clear = [d for d in replied if all((c := cells[q["text"]].get(d)) and c["people"] for q in shared)]
    shown = [d for d in clear if d != SKIP]
    for q in shared:
        gaps = stands_out(scored[q["text"]], shown, len(shown) * len(shared))
        found += [f"{g} scores higher than everyone else on \u201c{q['text']}\u201d: {m:.1f} against {o:.1f}, more than chance would explain." for g, m, o in gaps if m > o]
        lows[q["text"]] = {g for g, m, o in gaps if m < o}
    visible = {r["group"]: r["people"] for r in hide_small({d: [1] * n for d, n in replied.items()})}
    head = "".join(f"<th>{e(q['text'])}</th>" for q in shared)
    body = ""
    for d in sorted(replied):
        if d not in clear or not visible[d]:
            body += f"<tr><th scope=row>{e(d)}</th><td colspan={len(shared) + 1}>Hidden to protect a small group</td></tr>"
        else:
            count = f"{visible[d]} of {heads[d]}" if visible[d] <= heads.get(d, 0) else str(visible[d])
            body += f"<tr><th scope=row>{e(d)}</th>" + "".join(f"<td{' class=lo' if d in lows[q['text']] else ''}>{cells[q['text']][d]['score']:.1f}{' low' if d in lows[q['text']] else ''}</td>" for q in shared) + f"<td>{count}</td></tr>"
    return (f"<div class=scroll><table><thead><tr><th>Department</th>{head}<th>Replied</th></tr></thead><tbody>{body}</tbody></table></div>",
            low_lines(shared, scored, shown, lows) + found or ["No department clearly differs from the rest. Small gaps here are likely to be chance."])


def low_lines(shared, scored, shown, lows):
    """Departments that score clearly lower than the rest of the company, then the lowest on each other question, marked as possible chance."""
    clear, maybe = {}, []
    for q in shared:
        groups, gap = scored[q["text"]], {}
        for d in shown:
            if rest := [s for other, v in groups.items() if other != d for s in v]:
                gap[d] = (sum(groups[d]) / len(groups[d]), sum(rest) / len(rest))
        words = lambda d, q=q, gap=gap: f"\u201c{q['text']}\u201d ({gap[d][0]:.1f} against {gap[d][1]:.1f})"       # noqa: E731
        for d in sorted(lows[q["text"]]):
            clear.setdefault(d, []).append(words(d))
        lowest = min(gap, key=lambda d: gap[d][0], default=None)
        if not lows[q["text"]] and len(gap) > 1 and f"{gap[lowest][0]:.1f}" < f"{gap[lowest][1]:.1f}":
            maybe.append(f"{lowest} on {words(lowest)}")
    lines = [f"{d} scores clearly lower than the rest of the company on {', '.join(w)}." for d, w in sorted(clear.items(), key=lambda x: -len(x[1]))]
    return lines + ([f"Lowest{' on the other questions' if clear else ''}, but the gap could be chance: {'; '.join(maybe)}."] if maybe else [])


def from_one_department(data, themes):
    """{theme title: a line} for themes that come only or mostly from one department.

    Needs data["comment_departments"], {comment id: department}. No numbers are given, because the
    total is on the page and subtracting would show what the others wrote. A department is named only
    if at least MIN of its comments clearly support the theme and at least 10 of its people replied.
    It is not named if nearly everyone there said it, because then the line would tell you what each person thinks.
    """
    from math import comb
    where, replied, lines = data.get("comment_departments") or {}, data["replied"], {}
    known = [d for d in replied if d not in (OTHER, SKIP) and replied[d] >= 10]
    bar = 0.05 / max(len(known) * len(themes), 1)
    for t in themes:
        sure, every = t["comment_ids"], [*t["comment_ids"], *t.get("unsure_ids", [])]
        for d in known:
            n = sum(where.get(i) == d for i in sure)
            only = all(where.get(i) == d for i in every)
            # With two departments, "mostly" would point at the other one.
            if n < MIN or n > 0.8 * replied[d] or not (only or (len(replied) > 2 and n >= 0.6 * len(every))):
                continue
            share = replied[d] / sum(replied.values())               # expected if every department were equally likely to raise it
            luck = sum(comb(len(sure), k) * share ** k * (1 - share) ** (len(sure) - k) for k in range(n, len(sure) + 1))
            lines[t["title"]] = (f"Only from {d}." if only else f"Mostly from {d}.") + ("" if luck < bar else " That could be chance.")
    return lines


def lowest_first(questions):
    """The question fewest people agree with comes first, because that is where to look. Hidden ones go last."""
    return sorted(questions, key=lambda q: (len(q["scores"]) < MIN, sum(s > 3 for _, s in q["scores"]) / max(len(q["scores"]), 1)))


def department_gaps(data, roster):
    """Lines saying which departments score low, and whether that could be chance."""
    lines = department_table([q for q in data["questions"] if q["for"] == "everyone"], data["replied"], roster["choices"])[1]
    return [line.replace(OTHER, together(roster)) for line in lines] + small_lines(roster)


def shared_note(theme, themes):
    """Names other themes that count some of the same comments, so nobody adds the numbers up."""
    mine = {*theme["comment_ids"], *theme.get("unsure_ids", [])}
    also = [f"\u201c{t['title']}\u201d" for t in themes if t is not theme and mine & {*t["comment_ids"], *t.get("unsure_ids", [])}]
    return f" Some of these comments also count under {' and '.join([', '.join(also[:-1]), also[-1]] if len(also) > 1 else also)}, so don't add the numbers up." if also else ""


def results_page(roster, data, draft, label="", approved=False):
    """The results page as HTML. Check the draft with draft_problems first."""
    e, unread = html.escape, draft.get("unread")                    # set when nobody and nothing has sorted the comments
    total, comments = sum(data["replied"].values()), data["comments"]
    themes = sorted(draft["themes"], key=lambda t: -len(t["comment_ids"]))
    unsure = {t["title"]: len(t.get("unsure_ids", [])) for t in themes}
    top = max((len(t["comment_ids"]) + unsure[t["title"]] for t in themes), default=1)
    one = from_one_department(data, themes)
    bars = "".join(f"<li><p class=t><b>{e(t['title'])}</b><b>{len(t['comment_ids'])}{f" to {len(t['comment_ids']) + unsure[t['title']]}" if unsure[t['title']] else ''}</b></p>"
                   f"<div class=c><i style='width:{100 * len(t['comment_ids']) / top:.1f}%'></i><i class=m style='width:{100 * unsure[t['title']] / top:.1f}%'></i></div>"
                   f"{f"<p class=o>{e(one[t['title']])}</p>" if t["title"] in one else ""}<p>{e(t['summary'])} Counted: {e(t['counts_if'])}{e(shared_note(t, themes))}</p></li>" for t in themes) or f"<li><p>{e(unread or f'No theme was raised by {MIN} or more people.')}</p></li>"
    if (loose := len(draft.get("not_in_a_theme", []))) and not unread:
        bars += f"<li><p>{loose} comment{'s' if loose > 1 else ''} didn't fit any theme.</p></li>"
    shared = lowest_first([q for q in data["questions"] if q["for"] == "everyone"])
    split = sum(q["for"] != "everyone" and len(q["for"]) > 1 for q in data["questions"])
    question_rows = "".join(question_block(q, split) for q in shared + lowest_first([q for q in data["questions"] if q["for"] != "everyone"]))
    table_html, gaps = department_table(shared, data["replied"], roster["choices"])
    aside = data["aside"]["urgent"] + data["aside"]["hold"]
    merged = roster.get("merged", [])
    label_other = together(roster)
    table_html = table_html.replace(f"<th scope=row>{OTHER}</th>", f"<th scope=row>{e(label_other)}</th>").replace(
        "</tbody>", "".join(f"<tr><th scope=row>{e(d)}</th><td colspan={len(shared) + 1}>Fewer than {SAFE_SIZE} people, so not shown on its own</td></tr>" for d in roster.get("small", [])) + "</tbody>")
    gaps = [line.replace(OTHER, label_other) for line in gaps] + small_lines(roster)
    about = f"{' and '.join([', '.join(merged[:-1]), merged[-1]] if len(merged) > 1 else merged)} are combined, so nobody can work out a small department's score by subtracting." if merged else ""
    figures = [(f"{total / roster['people']:.0%}", f"replied, {total:,} of {roster['people']:,} people"), (str(len(comments)), "comments not sorted" if unread else "comments read")]
    lead = lowest_first(data["questions"])[0]
    if len(lead["scores"]) >= MIN:
        agree = sum(s > 3 for _, s in lead["scores"]) / len(lead["scores"])
        figures.insert(0, (f"{agree:.0%}", f"{'agree, the lowest score' if len(data['questions']) > 1 else 'agree'}: {lead['text']}"))
    page = (Path(__file__).parent / "results.html").read_text("utf-8")
    for key, value in {"HEADLINE": e(draft["headline"]), "LABEL": f"<p class=l>{e(label)}</p>" if label else "", "QUESTIONS": question_rows, "OPEN": e(data["open_question"] or ""), "THEMES": bars,
                       "TABLE": table_html, "FIGURES": "".join(f"<div><b>{v}</b><span>{e(l)}</span></div>" for v, l in figures),
                       "GAP": "".join(f"<p>{e(line)}</p>" for line in gaps), "ABOUT": e(about) if shared else "",
                       "STATE": "" if approved else "<p class=d>Draft. HR has not approved this yet.</p>",
                       "NEXT": f"<section class=n><div><h2>A change to consider</h2><p>{e(draft['next_step'])}</p><p>Suggested by AI, for HR to decide. To see if it helped, ask the same question again later.</p></div></section>" if draft.get("next_step") else "",
                       "NOTE": (f"{1 - total / roster['people']:.0%} of people didn't reply, and they may feel differently. " if total < roster["people"] else "")
                               + (f"Only {len(comments)} of {total} replies had a comment we could use, so themes show what came up, not how common it is. " if len(comments) < total / 2 else "")
                               + ("" if unread else "Themes count comments, and one comment can support more than one theme. ")
                               + ("A range such as 5 to 9 means some comments could be read either way. " if any(unsure.values()) else "") + f"Nothing is shown for fewer than {MIN} people. "
                               + (f"{aside} comment{'s were' if aside > 1 else ' was'} left out because of what {'they' if aside > 1 else 'it'} contained. " if aside else "")
                               + ("" if unread else "Themes were sorted by keyword, not by AI." if draft.get("by_keyword") else
                                  "Themes were written with AI and approved by HR." if approved else "Themes were written with AI.")}.items():
        page = page.replace("{{" + key + "}}", value)
    return page


def report(a):
    roster, data = (json.loads(Path(p).read_text("utf-8")) for p in (a.roster, a.replies))
    draft, total = json.loads(Path(a.themes).read_text("utf-8")), sum(data["replied"].values())
    if total < MIN:
        sys.exit(f"Only {total} people replied. Nothing can be shown for fewer than {MIN}.")
    if problems := draft_problems(draft, roster, data["comments"]):
        sys.exit("NOT WRITTEN. Fix the themes and run this again:\n" + "\n".join(f"- {p}" for p in problems))
    Path(a.out).write_text(results_page(roster, data, draft, a.label, a.approved), "utf-8")
    print(f"Wrote {a.out}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    c, r = sub.add_parser("clean"), sub.add_parser("report")
    c.add_argument("file")
    c.add_argument("--plan", help="the approved work/plan.json, so each column is matched to its question")
    c.add_argument("--ignore-names", action="store_true")
    r.add_argument("themes")
    r.add_argument("--label", default="", help="a line above the headline, such as: Sample from a made-up company")
    r.add_argument("--replies", default="work/replies.json")
    r.add_argument("--approved", action="store_true", help="only after HR has seen this page and said yes")
    for x, out in ((c, "work/replies.json"), (r, "pulse-results.html")):
        x.add_argument("--roster", default="work/roster.json")
        x.add_argument("--out", default=out)
    a = p.parse_args()
    {"clean": clean, "report": report}[a.command](a)


if __name__ == "__main__":
    main()

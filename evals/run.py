"""Test the tests. How often do our checks get it right, and where do they fail?

    python -m evals.run           # no key needed. Tests everything except the AI
    python -m evals.run --live    # also scores Claude's themes. Needs a key and costs money

The same person wrote the rules and the examples, so expect worse on real comments. Replace the
examples in the .yaml files with your own before you trust a number.
"""
import sys
from collections import Counter
from math import sqrt
from pathlib import Path

import numpy as np
import yaml

from pulse import ROOT, effect
from pulse.__main__ import read
from pulse.ai import ClaudeAI, ScriptedAI
from pulse.checks import MIN, question_problems, screen, theme_problems
from pulse.search import search

sys.path.insert(0, str(ROOT / "scripts"))
import make_data  # noqa: E402


def cases(name):
    return yaml.safe_load((Path(__file__).parent / name).read_text("utf-8"))


def names_and_places():
    people = read("people.csv")
    return (sorted({w for p in people for w in p["name"].split()}),
            sorted({p[k] for p in people for k in ("team", "department", "location")}))


def share(hits, n):
    """A pass rate with its 95% range (Wilson), because a small test can't prove much."""
    p, z = hits / n, 1.96
    mid, half = (p + z * z / (2 * n)) / (1 + z * z / n), z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return f"{hits} of {n} ({p:.0%}, could be {max(mid - half, 0):.0%} to {min(mid + half, 1):.0%})"


def questions():
    bad, good = [c for c in cases("questions.yaml") if not c["fair"]], [c for c in cases("questions.yaml") if c["fair"]]
    missed, wrong = [c["q"] for c in bad if not question_problems(c["q"])], [c["q"] for c in good if question_problems(c["q"])]
    return {"caught": len(bad) - len(missed), "bad": len(bad), "passed": len(good) - len(wrong), "good": len(good), "missed": missed, "wrong": wrong}


def privacy():
    names, out = names_and_places()[0], {}
    for c in cases("privacy.yaml"):
        kind, text = screen(c["text"], names)
        group = "names and contacts" if c.get("gone") else {"ok": "harmless", "hold": "gives themselves away", "urgent": "serious"}[c["kind"]]
        right = kind == c["kind"] and (text != None and c["gone"] not in text if c.get("gone") else text == c["text"] or c["kind"] != "ok")  # noqa: E711
        out.setdefault(group, []).append((right, c["text"]))
    return out


def labelled_comments():
    """The survey's comments after screening, with the group each belongs to."""
    names, rows = names_and_places()[0], []
    for label, text in make_data.load_comments():
        kind, safe = screen(text, names)
        if kind == "ok":
            rows.append((label, safe))
    return {f"c{i}": t for i, (_, t) in enumerate(rows, 1)}, {f"c{i}": g for i, (g, _) in enumerate(rows, 1)}


def planted_mistakes():
    """Break a good set of themes in seven ways and see which the check notices."""
    names, places = names_and_places()
    comments, group = labelled_comments()
    good = ScriptedAI().write_themes(comments, ["try again"])
    first = good[0]
    unrelated = [i for i, g in group.items() if g == "priorities"][:len(first["comment_ids"])]
    broken = {
        "Rests on too few people": {**first, "comment_ids": first["comment_ids"][:MIN - 1]},
        "Cites a comment that doesn't exist": {**first, "comment_ids": first["comment_ids"] + ["c999"]},
        "Counts one person twice": {**first, "comment_ids": first["comment_ids"] + first["comment_ids"][:1]},
        "Makes up an amount": {**first, "summary": "Most people lose their mornings to calls."},
        "Quotes someone word for word": {**first, "summary": "One view: " + comments[first["comment_ids"][3]]},
        "Names a colleague": {**first, "summary": "Calls booked by Priya break up the morning."},
        "Cites comments about something else": {**first, "comment_ids": unrelated},
    }
    assert not theme_problems(good, comments, names, places)
    return {name: bool(theme_problems([theme] + good[1:], comments, names, places)) for name, theme in broken.items()}


def searches(limit=10):
    comments, group = labelled_comments()
    size, rows = Counter(group.values()), []
    for c in cases("searches.yaml"):
        found = search(c["q"], comments, limit)
        rows.append({"q": c["q"], "found": len(found), "right": sum(group[i] == c["group"] for i in found), "all": size[c["group"]]})
    return rows, len(comments), sum(len(t) for t in comments.values()) // 4


def many_companies(runs=300):
    """The same rollout in many made-up companies, by how the first teams were picked."""
    out = {}
    for how in ("at random", "lowest scores all year", "lowest score last month"):
        usual_way, ours, covered = [], [], 0
        for seed in range(runs):
            rng = np.random.default_rng(seed)
            usual, order = rng.normal(2.95, 0.25, 36), None
            # The first three months happen before anyone is picked, so make them first.
            before = make_data.simulate(np.random.default_rng([seed, 1]), np.full(36, 99), usual=usual)[:, :3]
            order = {"at random": rng.permutation(36), "lowest scores all year": np.argsort(usual),
                     "lowest score last month": np.argsort(before[:, 2])}[how]
            start = np.empty(36, int)
            start[order] = np.repeat(make_data.STARTS, 12)
            scores = make_data.simulate(np.random.default_rng([seed, 2]), start, usual=usual)
            scores[:, :3] = before
            value, low, high = effect.with_range(scores, start, draws=200, seed=seed)
            usual_way.append(effect.before_and_after(scores, start))
            ours.append(value)
            covered += low <= make_data.TRUTH <= high
        out[how] = {"before_after": float(np.mean(usual_way)), "ours": float(np.mean(ours)), "covered": covered / runs}
    return out


def live():
    """Do Claude's themes match the groups the comments were written for?"""
    ai, (comments, group) = ClaudeAI(), labelled_comments()
    names, places = names_and_places()
    themes = ai.write_themes(comments, [])
    print(f"\n6. Claude's themes, first try ({ai.model})")
    print("   problems found by the checks:", theme_problems(themes, comments, names, places) or "none")
    for t in themes:
        about = Counter(group.get(i, "made up") for i in t["comment_ids"]).most_common(1)[0]
        print(f"   {t['title']}: {about[1]} of {len(t['comment_ids'])} cited comments are about {about[0]}")
        print(f"      {t['summary']}")


def main():
    q = questions()
    print("1. Survey questions")
    print("   unfair ones caught:   ", share(q["caught"], q["bad"]))
    print("   fair ones let through:", share(q["passed"], q["good"]))
    for text in q["missed"]:
        print("      missed:       ", text)
    for text in q["wrong"]:
        print("      wrongly caught:", text)
    print("\n2. Employee comments")
    for group, rows in privacy().items():
        print(f"   {group:<22} handled correctly: {share(sum(r for r, _ in rows), len(rows))}")
        for right, text in rows:
            if not right:
                print("      got wrong:", text)
    print("\n3. Mistakes planted in the AI's themes")
    for name, caught in planted_mistakes().items():
        print(f"   {'caught' if caught else 'MISSED'}  {name}")
    rows, n, tokens = searches()
    print(f"\n4. Search: the top 10 of {n} comments")
    for r in rows:
        print(f"   {r['right']:>2} right of {r['found']:>2} found, out of {r['all']:>2} that exist   {r['q']}")
    print(f"   Overall it finds {sum(r['right'] for r in rows) / sum(min(r['all'], 10) for r in rows):.0%} of what a perfect top 10 would.")
    print(f"   All {n} comments are roughly {tokens:,} tokens, so the themes step reads every one instead.")
    print(f"\n5. The effect, averaged over 300 made-up companies. True answer: +{make_data.TRUTH}")
    for how, r in many_companies().items():
        print(f"   first teams picked: {how:<24} before and after {r['before_after']:+.2f}   ours {r['ours']:+.2f}   range contains the truth {r['covered']:.0%}")
    if "--live" in sys.argv:
        live()


if __name__ == "__main__":
    main()

"""Run the whole loop on the made-up company and write the demo page, docs/index.html.

    python -m scripts.build_demo

Every number on the page comes from this run, so the page can't drift from the code.
"""
import json
import tempfile
from pathlib import Path

from evals import run as evals
from pulse import ROOT, SETTINGS, effect
from pulse.__main__ import GOAL, read, team_scores
from pulse.ai import ScriptedAI
from pulse.checks import MIN, screen
from pulse.graph import Survey, wording
from pulse.slack_views import thanks
from pulse.store import Store
from scripts.make_data import STARTS, TRUTH

SAMPLES = ["My calendar is full of calls until 3pm, then I start my actual job.",
           "Priya Nair books a sync every morning and I never get a clear start.",
           "I'm the only payroll analyst here so I can never switch off.",
           "My lead keeps threatening to fire me if I don't answer at night."]


def main():
    log = []
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / "r.sqlite", read("people.csv"))
        survey = Survey("demo", ScriptedAI(), store, lambda *a: None, Path(tmp) / "p.sqlite", lambda *a: log.append(a))
        survey.start(GOAL)
        questions = wording(survey.state()["plan"])
        survey.answer("approve")
        for r in read("replies.csv"):
            store.reply("demo", r["person"], int(r["score"]), r["comment"])
        survey.answer("close")
        survey.answer("approve")
        result, names = store.result("demo"), store.names

    scores, start = team_scores()
    value, low, high = effect.with_range(scores, start)
    rows, n, tokens = evals.searches()
    drafts, q = [entry for entry in log if entry[0] == "check_questions"], evals.questions()
    data = {
        "goal": GOAL, "questions": questions, "promise": SETTINGS["promise"], "support": SETTINGS["support"], "min": MIN,
        "samples": [{"text": t, "kind": k, "saved": s, "thanks": thanks(k).split("\n")[0]} for t in SAMPLES for k, s in [screen(t, names)]],
        "rejected": [{"q": text, "why": [p.split(" -> ")[1] for p in drafts[0][2] if p.startswith(text)]} for text in drafts[0][1]],
        "theme_problems": next(p for step, _, p in log if step == "check_themes"),
        "result": result,
        "waves": [{"start": s if s < 90 else None, "scores": [round(float(v), 2) for v in scores[start == s].mean(axis=0)]} for s in STARTS],
        "effect": {"usual": effect.before_and_after(scores, start), "ours": value, "low": low, "high": high, "truth": TRUTH,
                   "early": effect.false_start(scores, start)},
        "picked": evals.many_companies(),
        "search": {"rows": rows, "comments": n, "tokens": tokens,
                   "share": sum(r["right"] for r in rows) / sum(min(r["all"], 10) for r in rows)},
        "planted": evals.planted_mistakes(),
        "question_test": q,
        "privacy_test": {g: [sum(r for r, _ in v), len(v), [t for r, t in v if not r]] for g, v in evals.privacy().items()},
    }
    page = (ROOT / "scripts" / "demo.html").read_text("utf-8").replace("/*DATA*/null", json.dumps(data).replace("<", "\\u003c"))
    (ROOT / "docs" / "index.html").write_text(page, "utf-8")
    print("Wrote docs/index.html")


if __name__ == "__main__":
    main()

"""Run a survey from the terminal. Every command can be run days apart.

    python -m pulse tour                  see the whole loop in one go, on made-up data
    python -m pulse start "your goal"     draft and check the questions, then wait for approval
    python -m pulse approve               approve whatever is waiting: the questions, then the results
    python -m pulse change "what to fix"  send the questions back with a note
    python -m pulse pretend               fill in replies from the made-up company
    python -m pulse close                 stop collecting and find the themes
    python -m pulse find "a question"     find what comments say about something
    python -m pulse effect                did the action afterwards work?
    python -m pulse draw                  print the workflow as a Mermaid diagram
    python -m pulse reset                 delete this survey and its replies

Set PULSE_AI=claude to use Claude, and PULSE_SEND=slack to deliver through Slack.
"""
import csv
import os
import shutil
import sys

import numpy as np

from pulse import ROOT, effect
from pulse.ai import AIError, get_ai
from pulse.checks import MIN, theme_problems
from pulse.graph import Survey, build
from pulse.search import search
from pulse.store import Store

OUT, DATA, SURVEY = ROOT / "out", ROOT / "data", "focus-2026-03"
GOAL = "Do people have enough time to focus, and what gets in the way?"


def read(name):
    with open(DATA / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def open_store():
    return Store(OUT / "replies.sqlite", read("people.csv"))


def open_survey(store):
    send = lambda person, survey, questions: None                       # the made-up people need no message
    if os.environ.get("PULSE_SEND") == "slack":
        from slack_sdk import WebClient

        from pulse.slack_app import sender
        send = sender(WebClient(token=os.environ["SLACK_BOT_TOKEN"]), store.people.values())

    def log(step, drafts, problems):
        print(f"  {step}: " + ("passed" if not problems else "sent back"))
        for p in problems:
            print(f"      {p}")
    return Survey(SURVEY, get_ai(), store, send, OUT / "progress.sqlite", log)


def pretend(store):
    for r in read("replies.csv"):
        store.reply(SURVEY, r["person"], int(r["score"]), r["comment"])
    print(f"  {store.reply_count(SURVEY)} of {len(store.people)} people replied")


def show_result(r):
    print(f"\n  Score {r['score']} out of 5, from {r['replies']} of {r['invited']} people")
    for d in r["departments"]:
        print(f"    {d['group']:<18}" + (f"{d['score']:.2f}  ({d['people']} people)" if d["people"] else f"hidden, fewer than {MIN} people or could reveal such a group"))
    print(f"  Themes from {r['comments']} comments")
    for t in r["themes"]:
        print(f"    {t['people']:>3} people  {t['title']}. {t['summary']}")


def find(store, question):
    comments = store.comments(SURVEY)
    ids = search(question, comments, limit=20)
    if len(ids) < MIN:
        return print(f"  Fewer than {MIN} comments match, so nothing is shown.")
    themes = get_ai().write_themes({i: comments[i] for i in ids}, ["Answer only from these comments."])
    problems = theme_problems(themes, comments, store.names, store.places)
    print(f"  {len(ids)} comments share words with the question.")
    for t in [] if problems else themes:
        print(f"    {len(t['comment_ids']):>3} people  {t['title']}. {t['summary']}")
    if problems or not themes:
        print("  No theme passed the checks, so none is shown.")


def team_scores():
    """The monthly score of each team, and the month its change began."""
    rows = read("team_scores.csv")
    months = [c for c in rows[0] if c.startswith("m")]
    return np.array([[float(r[m]) for m in months] for r in rows]), np.array([int(r["start"]) for r in rows])


def show_effect():
    scores, start = team_scores()
    value, low, high = effect.with_range(scores, start)
    print(f"  Before and after, the usual way:  {effect.before_and_after(scores, start):+.2f}")
    print(f"  Against teams still waiting:      {value:+.2f}  (95% range {low:+.2f} to {high:+.2f})")
    print(f"  Same test one month too early:    {effect.false_start(scores, start):+.2f}  (should be near zero)")


def main():
    command, text = (sys.argv + ["", ""])[1:3]
    if command == "draw":
        return print(build(None, None, None).get_graph().draw_mermaid())
    if command == "effect":
        return show_effect()
    if command in ("reset", "tour"):
        shutil.rmtree(OUT, ignore_errors=True)
        if command == "reset":
            return print("  Deleted.")
    if command not in ("tour", "start", "approve", "change", "pretend", "close", "find"):
        return print(__doc__)
    store = open_store()
    survey = open_survey(store)
    if command == "tour":
        print("1. Draft and check the questions")
        survey.start(GOAL)
        print("  waiting for HR:", *survey.state()["questions"], sep="\n      ")
        print("\n2. HR approves, the survey goes out, people reply")
        survey.answer("approve")
        pretend(store)
        print("\n3. Close it and find the themes")
        survey.answer("close")
        print("\n4. HR approves the results")
        survey.answer("approve")
        show_result(store.result(SURVEY))
        print("\n5. Meeting-free mornings reach teams in waves. Did they work?")
        return show_effect()
    if command == "pretend":
        return pretend(store)
    if command == "find":
        return find(store, text)
    if command == "start":
        survey.start(text or GOAL)
    elif command == "close" and survey.waiting() != "wait_for_replies":
        return print("  No survey is open.")
    elif command == "approve" and survey.waiting() == "wait_for_replies":
        return print("  The survey is still open. Run close first.")
    elif command == "change" and survey.waiting() != "hr_approves_questions":
        return print("  Only questions that are waiting for approval can be changed.")
    else:
        survey.answer(command, text)
    state = survey.state()
    print(f"  waiting at: {survey.waiting() or 'nothing'}   status: {state.get('status', 'drafting')}")
    if survey.waiting() == "hr_approves_questions":
        print(*state["questions"], sep="\n")
    if survey.waiting() == "hr_approves_results":
        for t in store.draft(SURVEY):
            print(f"    {len(t['comment_ids']):>3} people  {t['title']}. {t['summary']}")
    if state.get("status") == "published":
        show_result(store.result(SURVEY))


if __name__ == "__main__":
    try:
        main()
    except (AIError, ValueError) as e:
        sys.exit(f"  {e}")

"""The survey as a LangGraph workflow. This is the file to read first.

Why LangGraph: a survey runs for days and stops for people three times. The graph saves its place
after every step, so the program can be closed, or the computer restarted, and carry on. It also
decides what can follow what: there is no path to send_survey except through HR's approval.

What it doesn't do: it doesn't talk to Slack, choose questions or write themes. Those are ordinary
functions, and the graph calls them.

The catch: it saves everything in State, for good. So comments never go in State. It holds the
questions and the decisions, and the replies stay in store.py.
"""
import datetime as dt
import sqlite3
import time
from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from pulse import SETTINGS
from pulse.checks import question_problems
from pulse.plugin import MIN, draft_problems, must_fix

TRIES, DAY = SETTINGS["max_tries"], 86400


class State(TypedDict, total=False):
    survey: str
    goal: str                   # only when the AI drafts the questions
    plan: dict                  # {"questions": [{"text", "for"}], "open_question", "message", "contact", "days"}
    chosen_by_hr: bool
    choices: dict               # {department: people}, or empty when everyone gets the same questions
    hr: str                     # who started it, and gets the results
    problems: list[str]         # what the last check found
    note: str                   # what HR asked to change
    tries: int
    decision: str
    status: str
    remind_at: float
    closes_at: float
    skip_ai: bool


def wording(plan):
    return [q["text"] for q in plan["questions"]] + ([plan["open_question"]] if plan.get("open_question") else [])


def next_workday(moment, hour):
    """The first Monday-to-Friday time at this hour, at or after a moment. Uses the clock of the computer the bot runs on."""
    start = dt.datetime.fromtimestamp(moment)
    at = start.replace(hour=hour, minute=0, second=0, microsecond=0)
    while at < start or at.weekday() > 4:
        at += dt.timedelta(days=1)
    return at.timestamp()


def build(ai, store, send, checkpointer=None, log=lambda *a: None, remind=lambda *a: None):
    """ai drafts and summarises (None leaves comments unsorted), store keeps replies, send(person, survey, plan) delivers."""

    # 1. Ask ------------------------------------------------------------------------------------
    def draft_questions(s):
        score, open_question = ai.draft_questions(s["goal"], wording(s["plan"]) if s.get("plan") else [], s.get("problems", []), s.get("note", ""))
        return {"plan": {"questions": [{"text": score, "for": "everyone"}], "open_question": open_question}, "tries": s.get("tries", 0) + 1}

    def check_questions(s):
        problems = [f"{q} -> {p}" for q in wording(s["plan"]) for p in question_problems(q)]
        log("check_questions", wording(s["plan"]), problems)
        return {"problems": problems}

    def hr_approves_questions(s):
        # When someone answers, this function starts again from its first line. Keep it free of side effects.
        answer = interrupt({"ask": "Send these questions?", "plan": s["plan"]})
        new = {"decision": answer["decision"], "note": answer.get("note", ""), "tries": 0}
        if answer.get("plan"):
            new["plan"] = answer["plan"]
        elif answer["decision"] == "approve" and s.get("choices") and must_fix(s["plan"], s["choices"]):
            new["decision"] = "blocked"                 # nobody can approve a plan that would expose a small group
        return new

    def send_survey(s):
        store.invite(s["survey"])
        for person in store.unsent(s["survey"]):        # after a crash, only the people still missing
            store.mark_sent(s["survey"], person, send(person, s["survey"], s["plan"]) is not False)
        now, days = time.time(), s["plan"].get("days", 5)
        return {"status": "open", "remind_at": next_workday(now + days * DAY / 2, 10), "closes_at": next_workday(now + days * DAY, 17)}

    # 2. Listen ---------------------------------------------------------------------------------
    def wait_for_replies(s):
        answer = interrupt({"ask": "Close the survey?"})        # stays here for days, using nothing
        if answer["decision"] == "remind":
            return {"decision": "remind"}
        store.close(s["survey"])
        return {"decision": "close", "problems": [], "tries": 0, "status": "closed" if store.reply_count(s["survey"]) >= MIN else "too few replies"}

    def send_reminder(s):
        for person in store.to_remind(s["survey"]):     # after a crash, only the people still missing
            remind(person, s["survey"], s["plan"])
            store.mark_reminded(s["survey"], person)
        return {"remind_at": 0}                         # one reminder, not more

    def write_themes(s):
        draft = ai.write_report(s["plan"]["open_question"], store.comments(s["survey"]), s.get("problems", []))
        store.save_draft(s["survey"], draft)            # not in State: a bad draft may quote someone
        return {"tries": s.get("tries", 0) + 1}

    def check_themes(s):
        draft = store.draft(s["survey"])
        problems = draft_problems(draft, {"names": store.names, "departments": store.places}, store.comments(s["survey"]))
        log("check_themes", [t["title"] for t in draft["themes"]], problems)
        return {"problems": problems}

    def leave_out_themes(s):
        why = ("No comments to sort." if not s["plan"].get("open_question") else f"Fewer than {MIN} comments, so none are shown." if len(store.comments(s["survey"])) < MIN
               else "Comments have not been sorted into themes.")
        store.save_draft(s["survey"], {"headline": "Survey results", "themes": [], "not_in_a_theme": list(store.comments(s["survey"])), "next_step": "", "unread": why})
        return {"problems": []}

    def hr_approves_results(s):
        return {"decision": interrupt({"ask": "Are these results right?"})["decision"], "tries": 0, "problems": []}

    def publish(s):
        store.publish(s["survey"])
        return {"status": "published"}

    def needs_a_person(s):
        return {"status": "cancelled" if s.get("decision") == "cancel" else "needs a person"}

    # How the steps connect -----------------------------------------------------------------------
    def after_question_check(s):
        if s.get("chosen_by_hr") or not s["problems"]:  # HR's own wording isn't rewritten. They see the warnings and decide
            return "hr_approves_questions"
        return "draft_questions" if s["tries"] < TRIES else "needs_a_person"

    def after_hr(s):
        return {"approve": "send_survey", "cancel": "needs_a_person", "blocked": "hr_approves_questions"}.get(
            s["decision"], "check_questions" if s.get("chosen_by_hr") else "draft_questions")

    def after_waiting(s):
        if s["decision"] == "remind":
            return "send_reminder"
        if s["status"] != "closed":
            return END
        return "write_themes" if ai and not s.get("skip_ai") and len(store.comments(s["survey"])) >= MIN else "leave_out_themes"

    def after_theme_check(s):
        return "hr_approves_results" if not s["problems"] else "write_themes" if s["tries"] < TRIES else "leave_out_themes"

    def after_results(s):
        return {"approve": "publish", "redo": "write_themes" if ai else "leave_out_themes"}.get(s["decision"], "needs_a_person")

    g = StateGraph(State)
    for step in (draft_questions, check_questions, hr_approves_questions, send_survey, wait_for_replies, send_reminder,
                 write_themes, check_themes, leave_out_themes, hr_approves_results, publish, needs_a_person):
        g.add_node(step)
    g.add_conditional_edges(START, lambda s: "check_questions" if s.get("plan") else "draft_questions", ["check_questions", "draft_questions"])
    g.add_edge("draft_questions", "check_questions")
    g.add_conditional_edges("check_questions", after_question_check, ["hr_approves_questions", "draft_questions", "needs_a_person"])
    g.add_conditional_edges("hr_approves_questions", after_hr, ["send_survey", "check_questions", "draft_questions", "hr_approves_questions", "needs_a_person"])
    g.add_edge("send_survey", "wait_for_replies")
    g.add_conditional_edges("wait_for_replies", after_waiting, ["send_reminder", "write_themes", "leave_out_themes", END])
    g.add_edge("send_reminder", "wait_for_replies")
    g.add_edge("write_themes", "check_themes")
    g.add_conditional_edges("check_themes", after_theme_check, ["hr_approves_results", "write_themes", "leave_out_themes"])
    g.add_edge("leave_out_themes", "hr_approves_results")
    g.add_conditional_edges("hr_approves_results", after_results, ["publish", "write_themes", "leave_out_themes", "needs_a_person"])
    g.add_edge("publish", END)
    g.add_edge("needs_a_person", END)
    return g.compile(checkpointer=checkpointer)


class Survey:
    """One survey, by id. Each call picks up exactly where the last one stopped."""

    def __init__(self, survey, ai, store, send, place, log=lambda *a: None, remind=lambda *a: None):
        Path(place).parent.mkdir(parents=True, exist_ok=True)
        saver = SqliteSaver(sqlite3.connect(place, check_same_thread=False))
        self.id, self.graph = survey, build(ai, store, send, saver, log, remind)
        self.config = {"configurable": {"thread_id": survey}}

    def start(self, goal="", **state):
        if self.state():
            raise ValueError("This survey has already started.")
        self.graph.invoke({"survey": self.id, "goal": goal, **state}, self.config)

    def answer(self, decision, note="", plan=None):
        if not self.waiting():
            raise ValueError("Nothing is waiting for an answer.")
        self.graph.invoke(Command(resume={"decision": decision, "note": note, "plan": plan}), self.config)

    def resume_after_crash(self, **change):
        if change:
            self.graph.update_state(self.config, change)
        self.graph.invoke(None, self.config)

    def state(self):
        return self.graph.get_state(self.config).values

    def waiting(self):
        """The step waiting for a person, or None."""
        snapshot = self.graph.get_state(self.config)
        return snapshot.next[0] if snapshot.next and snapshot.interrupts else None

    def stopped_midway(self):
        """True if a step failed or the program closed in the middle of one."""
        snapshot = self.graph.get_state(self.config)
        return bool(snapshot.next) and not snapshot.interrupts

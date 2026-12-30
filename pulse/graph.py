"""The survey as a LangGraph workflow. This is the file to read first.

Why LangGraph: a survey runs for days and stops for people three times. The graph saves its place
after every step, so the program can be closed and carry on next week.

The catch: it saves everything in State, for good. So comments never go in State. It holds the
questions and the decisions, and the replies stay in store.py.
"""
import sqlite3
from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from pulse import SETTINGS
from pulse.checks import MIN, question_problems, theme_problems

TRIES = SETTINGS["max_tries"]


class State(TypedDict, total=False):
    survey: str
    goal: str
    questions: list[str]        # [score question, open question]
    problems: list[str]         # what the last check found
    note: str                   # what HR asked to change
    tries: int
    decision: str
    status: str


def build(ai, store, send, checkpointer=None, log=lambda *a: None):
    """ai drafts and summarises, store keeps replies, send(person, survey, questions) delivers."""

    # 1. Ask ------------------------------------------------------------------------------------
    def draft_questions(s):
        questions = ai.draft_questions(s["goal"], s.get("questions", []), s.get("problems", []), s.get("note", ""))
        return {"questions": questions, "tries": s.get("tries", 0) + 1}

    def check_questions(s):
        problems = [f"{q} -> {p}" for q in s["questions"] for p in question_problems(q)]
        if len(s["questions"]) != SETTINGS["max_questions"]:
            problems.append("Write exactly one score question and one open question.")
        log("check_questions", s["questions"], problems)
        return {"problems": problems}

    def hr_approves_questions(s):
        # When someone answers, this function starts again from its first line. Keep it free of side effects.
        answer = interrupt({"ask": "Send these questions?", "questions": s["questions"]})
        return {"decision": answer["decision"], "note": answer.get("note", ""), "tries": 0, "problems": []}

    def send_survey(s):
        store.invite(s["survey"])
        for person in store.unsent(s["survey"]):        # after a crash, only the people still missing
            send(person, s["survey"], s["questions"])
            store.mark_sent(s["survey"], person)
        return {"status": "open"}

    # 2. Listen ---------------------------------------------------------------------------------
    def wait_for_replies(s):
        interrupt({"ask": "Close the survey?"})         # stays here for days, using nothing
        return {"status": "closed" if store.reply_count(s["survey"]) >= MIN else "too few replies"}

    def write_themes(s):
        comments = store.comments(s["survey"])
        themes = ai.write_themes(comments, s.get("problems", [])) if len(comments) >= MIN else []
        store.save_draft(s["survey"], themes)           # not in State: a bad draft may quote someone
        return {"tries": s.get("tries", 0) + 1}

    def check_themes(s):
        themes = store.draft(s["survey"])
        problems = theme_problems(themes, store.comments(s["survey"]), store.names, store.places)
        log("check_themes", [t["title"] for t in themes], problems)
        return {"problems": problems}

    def hr_approves_results(s):
        answer = interrupt({"ask": "Share these results?"})
        return {"decision": answer["decision"]}

    def publish(s):
        store.publish(s["survey"])
        return {"status": "published"}

    def needs_a_person(s):
        return {"status": "needs a person"}

    # How the steps connect -----------------------------------------------------------------------
    def after_check(retry, onward):
        def choose(s):
            return onward if not s["problems"] else retry if s["tries"] < TRIES else "needs_a_person"
        return choose, [retry, onward, "needs_a_person"]

    g = StateGraph(State)
    for step in (draft_questions, check_questions, hr_approves_questions, send_survey, wait_for_replies,
                 write_themes, check_themes, hr_approves_results, publish, needs_a_person):
        g.add_node(step)
    g.add_edge(START, "draft_questions")
    g.add_edge("draft_questions", "check_questions")
    g.add_conditional_edges("check_questions", *after_check("draft_questions", "hr_approves_questions"))
    g.add_conditional_edges("hr_approves_questions", lambda s: "send_survey" if s["decision"] == "approve" else "draft_questions",
                            ["send_survey", "draft_questions"])
    g.add_edge("send_survey", "wait_for_replies")
    g.add_conditional_edges("wait_for_replies", lambda s: "write_themes" if s["status"] == "closed" else END, ["write_themes", END])
    g.add_edge("write_themes", "check_themes")
    g.add_conditional_edges("check_themes", *after_check("write_themes", "hr_approves_results"))
    g.add_conditional_edges("hr_approves_results", lambda s: "publish" if s["decision"] == "approve" else "needs_a_person",
                            ["publish", "needs_a_person"])
    g.add_edge("publish", END)
    g.add_edge("needs_a_person", END)
    return g.compile(checkpointer=checkpointer)


class Survey:
    """One survey, by id. Each call picks up exactly where the last one stopped."""

    def __init__(self, survey, ai, store, send, place, log=lambda *a: None):
        Path(place).parent.mkdir(parents=True, exist_ok=True)
        saver = SqliteSaver(sqlite3.connect(place, check_same_thread=False))
        self.id, self.graph = survey, build(ai, store, send, saver, log)
        self.config = {"configurable": {"thread_id": survey}}

    def start(self, goal):
        if self.state():
            raise ValueError("This survey has already started.")
        self.graph.invoke({"survey": self.id, "goal": goal}, self.config)

    def answer(self, decision, note=""):
        if not self.waiting():
            raise ValueError("Nothing is waiting for an answer.")
        self.graph.invoke(Command(resume={"decision": decision, "note": note}), self.config)

    def resume_after_crash(self):
        self.graph.invoke(None, self.config)

    def state(self):
        return self.graph.get_state(self.config).values

    def waiting(self):
        """The step waiting for a person, or None."""
        snapshot = self.graph.get_state(self.config)
        return snapshot.next[0] if snapshot.next and snapshot.interrupts else None

import json
import types

import numpy as np
import pytest

from evals.run import labelled_comments, planted_mistakes
from pulse import effect
from pulse.ai import AIError, ClaudeAI, ScriptedAI
from pulse.checks import hide_small, question_problems, screen, theme_problems
from pulse.graph import Survey
from pulse.slack_app import handle_reply, message, sender, thanks
from pulse.store import Store
from scripts.make_data import STARTS, TRUTH, simulate

PEOPLE = [{"id": f"E{100 + i}", "name": f"Ana{chr(97 + i)} Lee{chr(97 + i)}", "team": f"Team {i // 6}", "department": f"Dept {i // 12}",
           "location": "Oslo", "slack_id": f"U{i}"} for i in range(24)]
SECRET = "Meetings swallow my whole purple Tuesday number"


@pytest.fixture
def world(tmp_path):
    sent = []
    store = Store(tmp_path / "replies.sqlite", PEOPLE)

    def survey(ai=None, send=lambda p, s, q: sent.append(p)):       # calling it again is like restarting the program
        return Survey("s1", ai or ScriptedAI(), store, send, tmp_path / "progress.sqlite")
    return types.SimpleNamespace(store=store, survey=survey, sent=sent, path=tmp_path)


def reply_all(store, n=24):
    for i, p in enumerate(PEOPLE[:n]):
        store.reply("s1", p["id"], 1 + i % 5, f"{SECRET} {i}")


def test_whole_loop_survives_restarts(world):
    world.survey().start("focus")
    assert world.survey().waiting() == "hr_approves_questions" and not world.sent
    world.survey().answer("approve")
    assert len(world.sent) == 24 and world.survey().waiting() == "wait_for_replies"
    reply_all(world.store)
    world.survey().answer("close")
    assert world.survey().waiting() == "hr_approves_results" and world.store.result("s1") is None
    world.survey().answer("approve")
    result = world.store.result("s1")
    assert result["replies"] == 24 and [t["people"] for t in result["themes"]] == [24]
    assert len(world.sent) == 24


def test_comments_never_reach_the_saved_progress(world):
    """LangGraph keeps every step for good, so what employees wrote must not be in there."""
    s = world.survey()
    s.start("focus")
    s.answer("approve")
    reply_all(world.store)
    s.answer("close")
    s.answer("approve")
    saved = b"".join(f.read_bytes() for f in world.path.glob("progress.sqlite*"))
    assert b"uninterrupted time" in saved                           # the questions are there, so this test can see
    assert b"purple" not in saved


def test_crash_while_sending_messages_nobody_twice(world):
    def flaky(person, survey, questions):
        if len(world.sent) == 10:
            raise ConnectionError
        world.sent.append(person)
    s = world.survey(send=flaky)
    s.start("focus")
    with pytest.raises(ConnectionError):
        s.answer("approve")
    world.survey().resume_after_crash()
    assert sorted(world.sent) == sorted(p["id"] for p in PEOPLE)


def test_hr_can_ask_for_changes(world):
    s = world.survey()
    s.start("focus")
    s.answer("change", "shorter")
    assert s.waiting() == "hr_approves_questions" and not world.sent


def test_too_few_replies_shows_nothing(world):
    s = world.survey()
    s.start("focus")
    s.answer("approve")
    reply_all(world.store, 4)
    s.answer("close")
    assert s.state()["status"] == "too few replies" and world.store.result("s1") is None


def test_ai_that_never_passes_goes_to_a_person(world):
    class Stubborn(ScriptedAI):
        def draft_questions(self, *a):
            return ["Don't you agree?", "Which team are you in?"]
    s = world.survey(Stubborn())
    s.start("focus")
    assert s.state()["status"] == "needs a person" and s.state()["tries"] == 3 and not world.sent


def test_replies(world):
    world.store.invite("s1")
    assert world.store.reply("s1", "E100", 4, "Anab books too many calls, ask a@b.co") == "ok"
    assert world.store.reply("s1", "E100", 1, "again") == "already"
    assert world.store.reply("s1", "E101", 2, "I was harassed") == "urgent"
    assert world.store.reply("s1", "E102", 2, "I'm the only analyst") == "hold"
    assert list(world.store.comments("s1").values()) == ["[name] books too many calls, ask [removed]"]
    assert world.store.reply_count("s1") == 3
    everything = " ".join(str(r) for t in ("score", "comment", "tally") for r in world.store.db.execute(f"SELECT * FROM {t}"))
    assert "E10" not in everything and "harassed" not in everything


def test_small_groups_cannot_be_worked_out():
    rows = {r["group"]: r["people"] for r in hide_small({"A": [3] * 20, "B": [3] * 9, "C": [1] * 3})}
    assert rows == {"A": 20, "B": None, "C": None}                  # B hidden too, or C = total - A - B
    rows = {r["group"]: r["people"] for r in hide_small({"A": [3] * 20, "B": [3] * 4, "C": [1] * 3})}
    assert rows == {"A": 20, "B": None, "C": None}


def test_checks():
    assert not question_problems("What most gets in the way of your focus?")
    assert question_problems("Who is your manager?")
    assert screen("Will this change? Ask Will.", ["Will"]) == ("ok", "Will this change? Ask [name].")
    comments, _ = labelled_comments()
    assert not theme_problems(ScriptedAI().write_themes(comments, ["x"]), comments, ["Priya"])
    caught = planted_mistakes()
    assert [name for name, ok in caught.items() if not ok] == ["Cites comments about something else"]


def test_effect_finds_the_known_answer():
    start = np.repeat(STARTS, 12)
    runs = [simulate(np.random.default_rng(s), start) for s in range(200)]
    assert abs(np.mean([effect.effect(r, start) for r in runs]) - TRUTH) < 0.03
    assert abs(np.mean([effect.false_start(r, start) for r in runs])) < 0.03
    assert np.mean([effect.before_and_after(r, start) for r in runs]) > TRUTH + 0.15


def test_effect_by_hand():
    scores = np.array([[3.0, 3.0, 4.0], [2.0, 2.0, 2.5]])           # +1.0 for the treated team, +0.5 for the other
    assert effect.effect(scores, np.array([2, 99])) == pytest.approx(0.5)
    assert np.isnan(effect.effect(scores, np.array([2, 2])))        # nobody left to compare with


def test_slack(world):
    world.store.invite("s1")
    posted = []
    client = types.SimpleNamespace(chat_postMessage=lambda **k: posted.append(k))
    sender(client, PEOPLE)("E103", "s1", ["Score?", "Why?"])
    assert posted[0]["channel"] == "U3" and json.dumps(message("s1", ["Score?", "Why?"]))

    def payload(score, comment):
        return {"user": {"id": "U3"}, "actions": [{"value": "s1"}], "state": {"values": {
            "score": {"score": {"selected_option": score and {"value": score}}}, "comment": {"comment": {"value": comment}}}}}
    by_slack = {p["slack_id"]: p["id"] for p in PEOPLE}
    assert handle_reply(payload(None, None), world.store, by_slack) is None
    assert handle_reply(payload("4", None), world.store, by_slack) == thanks("ok")
    assert handle_reply(payload("4", None), world.store, by_slack) == thanks("already")


def test_claude_requests_and_failures():
    calls = []

    def reply(text, stop="end_turn"):
        def create(**kwargs):
            calls.append(kwargs)
            return types.SimpleNamespace(stop_reason=stop, content=[types.SimpleNamespace(type="text", text=text)])
        return ClaudeAI(types.SimpleNamespace(beta=types.SimpleNamespace(messages=types.SimpleNamespace(create=create))))
    ai = reply('{"score_question": "A.", "open_question": "B?"}')
    assert ai.draft_questions("focus", ["old"], ["too long"], "") == ["A.", "B?"]
    assert "too long" in calls[0]["messages"][0]["content"]
    assert reply('{"themes": []}').write_themes({"c1": "hi"}, []) == []
    for bad in (reply("not json"), reply("{}", "refusal")):
        with pytest.raises(AIError):
            bad.write_themes({"c1": "hi"}, [])

"""The Slack bot against a stand-in for Slack. The stand-in checks messages against Slack's documented limits."""
import csv
import json
import re
import sys
import types

import pytest
from slack_sdk.errors import SlackApiError

from pulse import slack_views as see
from pulse.ai import PRACTICE, AIError, PlanAI, ScriptedAI
from pulse.bot import Bot, people_from, practice_people, slack_users, token, wire
from pulse.plugin import BANK, replies

SECRET = "The purple calendar never stops"


def check_blocks(blocks, most):
    """Slack rejects the whole message if one of these is wrong."""
    json.dumps(blocks)
    assert 0 < len(blocks) <= most
    ids = [b["block_id"] for b in blocks if "block_id" in b]
    assert len(ids) == len(set(ids))
    for b in blocks:
        if b["type"] == "section":
            assert 0 < len(b["text"]["text"]) <= 3000
        for e in [b.get("element")] if b["type"] == "input" else b["elements"] if b["type"] == "actions" else []:
            for o in e.get("options", []):
                assert 0 < len(o["text"]["text"]) <= 75
            assert len(e.get("options", [])) <= (100 if "select" in e["type"] else 10)
            for o in e.get("initial_options", []) + ([e["initial_option"]] if "initial_option" in e else []):
                assert o in e["options"]
            if e["type"] == "button":
                assert len(e["text"]["text"]) <= 75 and e["value"]
        if b["type"] == "actions":
            assert len({e["action_id"] for e in b["elements"]}) == len(b["elements"])


class Slack:
    def __init__(self, members=()):
        self.posted, self.views, self.files, self.updated, self.homes, self.members, self.broken = [], [], [], [], {}, members, {}

    def chat_postMessage(self, channel, text, blocks=None):
        if channel in self.broken:
            raise SlackApiError("no", {"error": self.broken[channel]})
        if blocks:
            check_blocks(blocks, 50)
        self.posted.append(types.SimpleNamespace(to=channel, text=text, blocks=blocks or []))

    def views_open(self, trigger_id, view):
        self.check(view)
        self.views.append(view)

    def check(self, view):
        check_blocks(view["blocks"], 100)
        assert len(view["title"]["text"]) <= 24 and len(view.get("private_metadata", "")) <= 3000
        assert "submit" in view or not any(b["type"] == "input" for b in view["blocks"])

    def views_publish(self, user_id, view):
        self.homes[user_id] = view

    def conversations_open(self, users):
        return {"channel": {"id": f"D{users}"}}

    def files_upload_v2(self, **file):
        self.files.append(file)

    def chat_update(self, **message):
        self.updated.append(message)

    def users_list(self, limit):
        return [{"members": self.members}]

    def card(self):
        """The buttons on the newest message to HR that has any."""
        m = next(m for m in reversed(self.posted) if any(b["type"] == "actions" for b in m.blocks))
        return {e["action_id"]: e["value"] for b in m.blocks if b["type"] == "actions" for e in b["elements"]}


class App:
    """Stands in for Bolt: keeps the handlers so a test can press things."""
    def __init__(self, client):
        self.client, self.handlers = client, {}

    def _keep(self, kind, name):
        return lambda f: self.handlers.setdefault((kind, name), f)

    def event(self, name):
        return self._keep("event", name)

    def action(self, name):
        return self._keep("action", name)

    def view(self, name):
        return self._keep("view", name)

    def press(self, user, action, value="-", **more):
        handler = next(f for (kind, name), f in self.handlers.items() if kind == "action" and (name == action if isinstance(name, str) else name.match(action)))
        handler(ack=lambda **k: None, client=self.client, body={"user": {"id": user}, "trigger_id": "t", "actions": [{"action_id": action, "value": value}], **more})

    def submit(self, user, view, **filled):
        """Send a modal back, keeping whatever was already filled in. Returns what Slack is told to show."""
        values, answer = {}, {}
        for b in view["blocks"]:
            if b["type"] != "input":
                continue
            e, given = b["element"], filled.get(b["block_id"])
            values[b["block_id"]] = {"v": {
                "plain_text_input": lambda: {"value": e.get("initial_value") if given is None else given},
                "checkboxes": lambda: {"selected_options": [e["options"][n] for n in given or []]},
                "radio_buttons": lambda: {"selected_option": e["options"][given - 1]},
                "static_select": lambda: {"selected_option": e["initial_option"] if given is None else {"value": str(given)}},
                "multi_static_select": lambda: {"selected_options": e["initial_options"] if given is None else [{"value": str(g)} for g in given]}}[e["type"]]()}
        body = {"user": {"id": user}}
        kwargs = {"ack": lambda **k: answer.update(k), "body": body, "view": {**view, "state": {"values": values}}}
        if view["callback_id"] == "answered":
            kwargs["client"] = self.client
        self.handlers["view", view["callback_id"]](**kwargs)
        if "view" in answer:
            self.client.check(answer["view"])
        return answer


def staff(n=30):
    people = [{"id": f"p{i}", "name": "", "team": "", "department": "Care" if i < 18 else "Lab", "slack_id": f"U{i}"} for i in range(n)]
    return people, {"names": ["Zedana"], "departments": ["Care", "Lab"], "choices": {"Care": 18, "Lab": n - 18}, "merged": []}


@pytest.fixture
def world(tmp_path):
    slack = Slack()

    def boot(ai=ScriptedAI(), practice=False, who=None):            # calling it again is like restarting the program
        people, about = who or staff()
        bot, app = Bot(slack, people, about, ["HR"], ai, tmp_path, practice, later=lambda job: job()), App(slack)
        wire(app, bot)
        return bot, app
    return types.SimpleNamespace(slack=slack, boot=boot, path=tmp_path)


def choose(app, slack, picks, **changes):
    app.press("HR", "start")
    step2 = app.submit("HR", slack.views[-1], **picks)["view"]
    return app.submit("HR", step2, **{"contact": "Sam in HR, ext 12", **changes})


def reply(app, slack, user, bot, comment="", score=4):
    app.press(user, "answer", bot.survey.id, channel={"id": f"D{user}"}, message={"ts": "1"})
    view = slack.views[-1]
    if view.get("callback_id") != "answered":
        return view["blocks"][0]["text"]["text"]
    scores = {b["block_id"]: score for b in view["blocks"] if b.get("block_id", "").startswith("s")}
    return app.submit(user, view, comment=comment, **scores)["view"]["blocks"][0]["text"]["text"]


def test_whole_survey_in_slack_across_restarts(world):
    slack = world.slack
    bot, app = world.boot()
    assert choose(app, slack, {"c0": [0], "c4": [0, 1]}, d1=[0], d2=[1], open="What gets in the way?") == {}
    assert not [m for m in slack.posted if m.to != "HR"]                                  # nothing before approval
    card = json.dumps(slack.posted[-1].blocks)
    assert "Care (18 people)" in card and "Lab (12 people)" in card and "Sam in HR" in card
    bot, app = world.boot()
    app.press("HR", "approve", slack.card()["approve"])
    asked = [m.to for m in slack.posted if m.to != "HR"]
    assert sorted(asked) == sorted(f"U{i}" for i in range(30))

    bot, app = world.boot()
    assert "saved without your name" in reply(app, slack, "U0", bot, f"{SECRET}, says Zedana")
    labels = [b["label"]["text"] for b in slack.views[-1]["blocks"] if b["type"] == "input"]
    assert labels == ["I feel proud of the work I do here.", "My workload is manageable.", "What gets in the way?"]     # Care's questions, not Lab's
    assert "already answered" in reply(app, slack, "U0", bot)
    answer = reply(app, slack, "U1", bot, "I was harassed")
    assert "nobody has been told" in answer and "Sam in HR" in answer
    for i in range(2, 24):
        reply(app, slack, f"U{i}", bot, f"{SECRET} number {i}", 1 + i % 5)

    before = len(slack.posted)
    bot.tick(bot.survey.state()["remind_at"] + 1)
    assert sorted(m.to for m in slack.posted[before:]) == sorted(f"U{i}" for i in range(24, 30))                       # only those who haven't answered
    bot.tick(bot.survey.state()["closes_at"] - 1)
    assert len(slack.posted) == before + 6                                                                             # and only once
    bot.tick(bot.survey.state()["closes_at"] + 1)
    draft = slack.files[-1]
    assert draft["channel"] == "DHR" and "Draft. HR has not approved" in draft["content"] and "{{" not in draft["content"]
    assert "80%" in draft["content"] and "Asked in Lab" in draft["content"] and "purple" not in draft["content"]
    assert "closed" in reply(app, slack, "U29", bot)
    app.press("HR", "approve_results", slack.card()["approve_results"])
    assert "Draft." not in slack.files[-1]["content"] and bot.finished()
    assert "Start a survey" in json.dumps(slack.homes["HR"])


def test_what_is_stored(world):
    bot, app = world.boot()
    choose(app, world.slack, {"c0": [0, 1]})
    app.press("HR", "approve", world.slack.card()["approve"])
    for i in range(6):
        reply(app, world.slack, f"U{i}", bot, f"{SECRET} {i} Zedana")
    progress = b"".join(f.read_bytes() for f in world.path.glob("slack-progress*"))
    assert b"I feel proud" in progress and b"purple" not in progress                      # LangGraph keeps every step, so no comments there
    db = bot.store.db
    assert {len(r) for r in db.execute("SELECT * FROM comment")} == {4} and db.execute("SELECT COUNT(*) FROM score").fetchone() == (12,)
    kept = " ".join(str(r) for t in ("score", "comment", "tally") for r in db.execute(f"SELECT * FROM {t}"))
    assert "Zedana" not in kept and not re.search(r"\bp\d\b|\bU\d\b", kept)


def test_change_and_old_buttons(world):
    slack = world.slack
    bot, app = world.boot()
    choose(app, slack, {"c0": [0]})
    first = slack.card()
    app.press("HR", "change", first["change"])
    app.submit("HR", slack.views[-1], q0="I like working here.")
    app.press("HR", "approve", first["approve"])                                          # the card from before the change
    assert "out of date" in slack.posted[-1].text and not [m for m in slack.posted if m.to != "HR"]
    app.press("U3", "approve", slack.card()["approve"])                                   # not HR
    assert not [m for m in slack.posted if m.to != "HR"]
    app.press("HR", "preview", first["preview"])
    assert "nothing was saved" in app.submit("HR", slack.views[-1], s0=3)["view"]["blocks"][0]["text"]["text"]
    app.press("HR", "cancel", slack.card()["cancel"])
    assert bot.finished() and "Cancelled" in json.dumps(slack.posted[-1].blocks)


def test_form_mistakes_are_explained(world):
    _, app = world.boot()
    app.press("HR", "start")
    assert "errors" in app.submit("HR", world.slack.views[-1])
    step2 = app.submit("HR", world.slack.views[-1], c0=[0, 1])["view"]
    wrong = app.submit("HR", step2, d0=["everyone", 1], q1="I feel proud of the work I do here.")["errors"]
    assert set(wrong) == {"d0", "q1", "contact"}
    app.press("U3", "start")
    assert len(world.slack.views) == 1                                                    # only HR can start one


def test_small_audience_is_refused(world):
    people, about = staff(24)                                                             # Lab has 6
    _, app = world.boot(who=(people, about))
    app.press("HR", "start")
    step2 = app.submit("HR", world.slack.views[-1], c0=[0])["view"]
    assert "Fewer than 10" in app.submit("HR", step2, contact="Sam", d0=[1])["errors"]["d0"]


def test_slack_trouble(world):
    slack = world.slack
    bot, app = world.boot()
    choose(app, slack, {"c0": [0]})
    slack.broken = {"U4": "user_not_found", "U9": "fatal_error"}
    app.press("HR", "approve", slack.card()["approve"])
    assert "paused" in json.dumps(slack.posted[-1].blocks)
    slack.broken.pop("U9")
    bot, app = world.boot()
    app.press("HR", "again")
    asked = [m.to for m in slack.posted if m.to != "HR"]
    assert len(asked) == len(set(asked)) == 29 and bot.store.invited(bot.survey.id) == (29, 1)


def test_a_reminder_that_stops_partway_reminds_nobody_twice(world):
    slack = world.slack
    bot, app = world.boot()
    choose(app, slack, {"c0": [0]})
    app.press("HR", "approve", slack.card()["approve"])
    before = len(slack.posted)
    slack.broken = {"U9": "fatal_error"}
    bot.tick(bot.survey.state()["remind_at"] + 1)
    assert bot.survey.stopped_midway()
    slack.broken = {}
    bot, app = world.boot()
    app.press("HR", "again")
    reminded = [m.to for m in slack.posted[before:] if m.to != "HR"]
    assert len(reminded) == len(set(reminded)) == 30 and bot.survey.waiting() == "wait_for_replies"


def test_ai_trouble_and_no_ai(world):
    class Broken(ScriptedAI):
        def write_report(self, *a):
            raise AIError("Busy.")
    for ai in (Broken(), None):
        bot, app = world.boot(ai)
        choose(app, world.slack, {"c0": [0]})
        app.press("HR", "approve", world.slack.card()["approve"])
        for i in range(8):
            reply(app, world.slack, f"U{i}", bot, f"{SECRET} {i}")
        app.press("HR", "close")
        if ai:
            assert "Busy." in json.dumps(world.slack.posted[-1].blocks)
            app.press("HR", "skip_ai")
        assert "Comments have not been sorted" in world.slack.files[-1]["content"] and "written with AI" not in world.slack.files[-1]["content"]
        app.press("HR", "approve_results")
        assert bot.finished()
        import time
        time.sleep(1.1)                                                                   # surveys are named by the second


def test_practice_run_reaches_only_hr(world):
    slack = world.slack
    bot, app = world.boot(practice=True, who=practice_people("HR"))
    choose(app, slack, {"c3": [0], "c4": [0]}, d1=[0])
    assert "Only you" in json.dumps(slack.posted[-1].blocks)
    app.press("HR", "approve", slack.card()["approve"])
    assert {m.to for m in slack.posted} == {"HR"} and any("answer" in json.dumps(m.blocks) for m in slack.posted)
    assert "saved" in reply(app, slack, "HR", bot, "My day is full of calls")
    app.press("HR", "close")
    page = slack.files[-1]["content"]
    assert "Practice run with made-up replies" in page and "sorted by keyword, not by AI" in page and "Meetings break up the day" in page


def test_practice_comments_fit_the_questions(world, monkeypatch):
    """Each category gets its own made-up comments, and the card says what sorted them and which score is lowest."""
    slack = world.slack
    bot, app = world.boot(practice=True, who=practice_people("HR"))
    for n, (name, themes) in enumerate(PRACTICE.items()):
        monkeypatch.setattr("pulse.bot.time.strftime", lambda *a, n=n: f"survey{n}")
        c = [x["name"] for x in BANK["categories"]].index(name)
        choose(app, slack, {f"c{c}": [0, 1]})
        card = json.dumps(slack.posted[-1].blocks)
        assert "by keyword, without AI" in card and "Claude" not in card
        app.press("HR", "approve", slack.card()["approve"])
        app.press("HR", "close")
        draft, data, _ = bot.results()
        assert {t["title"] for t in draft["themes"]} == {t["title"] for t in themes} and data["aside"] == {"urgent": 1, "hold": 2}
        card = json.dumps(slack.posted[-1].blocks)
        assert "Lowest score" in card and "Customer Support scores clearly lower" in card and "from Customer Support." in card and "not by AI" in card and "redo" not in slack.card()
        app.press("HR", "approve_results", slack.card()["approve_results"])


def test_lowest_score_comes_first():
    q = lambda text, *scores: {"text": text, "for": "everyone", "scores": [["Care", s] for s in scores]}       # noqa: E731
    data = {"questions": [q("High", 5, 5, 5, 5, 5), q("Few", 1, 1), q("Low", 1, 1, 1, 5, 5)], "replied": {"Care": 5}}
    draft = {"headline": "", "themes": [], "not_in_a_theme": []}
    words = [b["text"]["text"] for b in see.results_card(data, 10, draft)[:3] if b["type"] == "section"]
    assert "Low 40% agree, 60% disagree" in words[1] and words[2].index("High") < words[2].index("Few Hidden")


def test_themes_that_share_comments_say_so():
    themes = [{"title": "Too many meetings", "comment_ids": ["c1", "c2"]}, {"title": "Meetings run long", "comment_ids": ["c3"], "unsure_ids": ["c2"]}, {"title": "Chat", "comment_ids": ["c4"]}]
    assert "Meetings run long" in replies.shared_note(themes[0], themes) and "Too many meetings" in replies.shared_note(themes[1], themes) and not replies.shared_note(themes[2], themes)


def test_themes_from_one_department():
    """Named only when enough of its people said it, and never when that would point at someone."""
    def line(theme, total, replied, unsure=()):
        where = {f"c{i}": d for i, d in enumerate(theme + list(unsure) + total)}
        ids = list(where)
        return replies.from_one_department({"replied": replied, "comment_departments": where},
                                           [{"title": "T", "comment_ids": ids[:len(theme)], "unsure_ids": ids[len(theme):len(theme) + len(unsure)]}]).get("T")
    crowd, three = ["Lab"] * 20 + ["Ops"] * 20, {"Care": 20, "Lab": 40, "Ops": 40}
    assert line(["Care"] * 6, crowd, three) == "Only from Care."
    assert line(["Care"] * 6, crowd, three, ["Lab"]) == "Mostly from Care."
    assert line(["Care"] * 6 + ["Lab"] * 2, crowd, three) == "Mostly from Care."
    assert "chance" in line(["Lab"] * 5, crowd, {**three, "Lab": 90})
    assert line(["Care"] * 4, crowd, three) is None                                       # too few
    assert line(["Care"] * 6 + ["Lab"], crowd, {"Care": 20, "Lab": 40}) is None           # would show what the only other department said
    assert line(["Care"] * 6, crowd, {**three, "Care": 9}) is None                        # small department
    assert line(["Care"] * 9, crowd, {**three, "Care": 10}) is None                       # nearly everyone there
    assert line(["", "", "", "", "", ""], crowd, three) is None


def test_low_departments_are_named():
    q = lambda text, **by: {"text": text, "for": "everyone", "scores": [[d, s] for d, scores in by.items() for s in scores]}       # noqa: E731
    mixed = [3, 4, 5] * 10
    data = {"questions": [q("Clear", Care=[1, 2, 3] * 10, Lab=mixed, Ops=mixed), q("Close", Care=mixed, Lab=mixed, Ops=mixed[:-1] + [3])], "replied": {"Care": 30, "Lab": 30, "Ops": 30}}
    lines = replies.department_gaps(data, {"choices": {"Care": 40, "Lab": 40, "Ops": 40}})
    assert lines[0].startswith("Care scores clearly lower") and "Clear" in lines[0] and "Close" not in lines[0]


def test_comment_departments(world):
    """Kept beside a comment only while it can be used, and never shown to the AI or saved by LangGraph."""
    slack, seen = world.slack, []

    class Watching(ScriptedAI):
        def write_report(self, question, comments, problems):
            seen.append(json.dumps([question, comments]))
            return super().write_report(question, comments, problems)
    bot, app = world.boot(Watching())
    choose(app, slack, {"c0": [0]})
    app.press("HR", "approve", slack.card()["approve"])
    for i in [*range(12), 20, 21]:                                                        # 12 from Care, 2 from Lab
        reply(app, slack, f"U{i}", bot, f"Too many meetings in week {i}")
    assert "saved with your department" in json.dumps(slack.views)
    app.press("HR", "close")
    assert sorted(bot.store.comment_departments(bot.survey.id).values()) == ["", ""] + ["Care"] * 12
    assert seen and "Care" not in "".join(seen)
    assert b"meetings in week" not in b"".join(f.read_bytes() for f in world.path.glob("slack-progress*"))


def test_random_codes(world, monkeypatch):
    """The files hold codes, not names or Slack ids, and the link goes when the survey closes."""
    slack = world.slack
    bot, app = world.boot()
    choose(app, slack, {"c0": [0]})
    app.press("HR", "approve", slack.card()["approve"])
    link = json.loads((world.path / "slack-people.json").read_text("utf-8"))
    assert set(link) == {f"U{i}" for i in range(30)} and all(re.fullmatch(r"[0-9a-f]{16}", c) for c in link.values())
    for i in range(8):
        bot, app = world.boot()                                                           # the codes survive a restart
        assert "saved without" in reply(app, slack, f"U{i}", bot, "Too many meetings")
    assert "already answered" in reply(app, slack, "U0", bot)
    stored = b"".join(f.read_bytes() for f in world.path.glob("slack-replies*"))
    assert b"U12" not in stored and b"p12" not in stored
    app.press("HR", "close")
    bot, app = world.boot()
    assert not set(link.values()) & set(json.loads((world.path / "slack-people.json").read_text("utf-8")).values())
    app.press("HR", "approve_results", slack.card()["approve_results"])                   # turnout is still there after the restart
    assert "8 of 18" in slack.files[-1]["content"] or "Hidden to protect" in slack.files[-1]["content"]
    monkeypatch.setattr("pulse.bot.time.strftime", lambda *a: "99999999-000000")
    choose(app, slack, {"c0": [0]})
    before = len(slack.posted)
    app.press("HR", "approve", slack.card()["approve"])
    assert len({m.to for m in slack.posted[before:]}) == 31


def test_a_survey_from_the_version_before_codes_still_works(world):
    bot, app = world.boot()
    choose(app, world.slack, {"c0": [0]})
    bot.link.unlink()
    bot.store.people = {p["id"]: p for p in bot.everyone}
    app.press("HR", "approve", world.slack.card()["approve"])
    bot, app = world.boot()
    assert bot.by_slack["U3"] == "p3" and "saved without" in reply(app, world.slack, "U3", bot)


def test_a_department_that_is_too_small(world):
    slack = world.slack
    people, about = practice_people("HR")
    assert about["small"] == ["Legal"] and about["merged"] == ["Finance", "Legal"] and "Legal" not in about["choices"]
    bot, app = world.boot(practice=True, who=(people, about))
    choose(app, slack, {"c0": [0]})
    app.press("HR", "approve", slack.card()["approve"])
    app.press("HR", "close")
    card, page = json.dumps(slack.posted[-1].blocks), slack.files[-1]["content"]
    assert "Legal has fewer than 10 people" in card and "Fewer than 10 people, so not shown on its own" in page
    assert "Finance and Legal, combined</th>" in page and "Another department" not in page and "Legal" not in {d for d, _ in bot.results()[1]["questions"][0]["scores"]}


def test_finds_claude_code(tmp_path, monkeypatch):
    """npm's wrapper on Windows cuts long instructions short, so the bot looks for the program behind it."""
    wrapper = tmp_path / "claude.cmd"
    monkeypatch.setattr("pulse.ai.shutil.which", lambda name, path=None: None if path is None else str(wrapper))
    with pytest.raises(AIError, match="too old"):
        PlanAI().find()
    real = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    real.parent.mkdir(parents=True)
    real.touch()
    assert PlanAI().find() == str(real)
    monkeypatch.setattr("pulse.ai.subprocess.run", lambda *a, **k: types.SimpleNamespace(stdout='{"loggedIn": false}'))
    with pytest.raises(AIError, match="not signed in"):
        PlanAI().check()


def test_people_file(tmp_path):
    with open(tmp_path / "x.csv", "w", newline="") as f:
        csv.writer(f).writerows([["Full Name", "Work Email", "Department", "Employment Status"]] + [[f"Ann{chr(97 + i)} Li", f"A{i}@x.co", "Care", "Active"] for i in range(12)]
                                + [["Bo Ek", "b@x.co", "Lab", "Terminated"], ["Cy Fox", "gone@x.co", "Lab", "Active"], ["Di Orr", "d@x.co", "Lab", "Active"]])
    users = slack_users(Slack([{"id": f"U{i}", "profile": {"email": f"a{i}@X.co"}} for i in range(12)]
                              + [{"id": "UB", "profile": {"email": "b@x.co"}}, {"id": "UD", "profile": {"email": "d@x.co"}}, {"id": "UX", "deleted": True, "profile": {"email": "gone@x.co"}}, {"id": "bot", "profile": {}}]))
    people, about, left_out = people_from(tmp_path / "x.csv", users)
    assert len(people) == 13 and left_out == {"no longer employed": 1, "not found in Slack": 1}
    assert about["choices"] == {"Another department": 13} and "Ek" in about["names"]
    assert "@" not in json.dumps(people) and "Ann" not in json.dumps(people)


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in command is a Unix script")
def test_plan_ai(tmp_path):
    def command(body):
        path = tmp_path / "claude"
        path.write_text(f"#!{sys.executable}\nimport json, os, sys\n{body}")
        path.chmod(0o755)
        return PlanAI(str(path))
    ok = command("assert sys.argv[sys.argv.index('--tools') + 1] == '' and 'ANTHROPIC_API_KEY' not in os.environ\n"
                 "print(json.dumps({'is_error': False, 'structured_output': {'heard': sys.stdin.read()}}))")
    assert "Why?" in ok.write_report("Why?", {"c1": "hello"}, [])["heard"]
    for bad in (command("print('nope')"), command("print(json.dumps({'is_error': True, 'result': 'Please sign in'}))"), PlanAI(str(tmp_path / "missing"))):
        with pytest.raises(AIError):
            bad.write_report("Why?", {}, [])


def test_real_bolt_accepts_the_handlers(world):
    """The same handlers inside Slack's own library, with a payload shaped like Slack's."""
    from slack_bolt import App as Bolt
    from slack_bolt.authorization import AuthorizeResult
    from slack_bolt.request import BoltRequest
    bot, _ = world.boot()
    bolt = Bolt(client=None, signing_secret="x", token_verification_enabled=False, request_verification_enabled=False, process_before_response=True,
                authorize=lambda **k: AuthorizeResult(enterprise_id=None, team_id="T", bot_token="xoxb-1", bot_user_id="B"))
    wire(bolt, bot)
    view = see.pick_view()
    empty = {b["block_id"]: {"v": {"selected_options": [], "value": None}} for b in view["blocks"] if b["type"] == "input"}

    def send(ticked):
        values = {**empty, "c0": {"v": {"selected_options": [{"value": n} for n in ticked]}}}
        body = {"type": "view_submission", "team": {"id": "T"}, "user": {"id": "HR"}, "view": {**view, "id": "V", "state": {"values": values}}}
        return bolt.dispatch(BoltRequest(body=body, mode="socket_mode"))
    assert "Choose between 1" in send([]).body
    assert "proud of the work" in send(["0"]).body and send(["0"]).status == 200


def test_pasted_tokens():
    assert token("\x16") == "" and token(" \x16xoxb-1-aB9\r\n") == "xoxb-1-aB9"


def test_setup_checks_each_token_before_saving(tmp_path, monkeypatch, capsys):
    from slack_sdk import WebClient

    from pulse import bot as module
    good = {"xoxb-good", "xapp-good"}

    def check(value):
        if value not in good:
            raise SlackApiError("secret " + value, {"error": "invalid_auth"})
    monkeypatch.setattr(WebClient, "auth_test", lambda self: check(self.token))
    monkeypatch.setattr(WebClient, "apps_connections_open", lambda self, app_token: check(app_token))
    monkeypatch.setattr(module, "ENV", tmp_path / ".env")
    monkeypatch.setattr(module.webbrowser, "open", lambda link: None)
    pasted = iter(["", "xapp-good", "xoxb-bad", "xoxb-good", "xapp-good"])
    typed = iter(["1", "wrong@x.co", "Me@x.co"])
    monkeypatch.setattr(module.getpass, "getpass", lambda prompt: next(pasted))
    monkeypatch.setattr("builtins.input", lambda prompt: next(typed))
    saved = module.settings()
    assert module.find_hr(saved, {"me@x.co": "U1"}) == ["U1"]
    shown = capsys.readouterr().out
    assert "Nothing arrived" in shown and "should start with xoxb-" in shown and "Received 8 characters" in shown and "doesn't recognise" in shown
    assert "xoxb-bad" not in shown and "bad" not in (tmp_path / ".env").read_text("utf-8")
    assert module.settings() == saved                                                     # nothing is asked the second time

    good.remove("xoxb-good")                                                              # a saved token that stops working is asked for again
    good.add("xoxb-new")
    pasted = iter(["xoxb-new"])
    assert module.settings()["SLACK_BOT_TOKEN"] == "xoxb-new" and "saved xoxb- token doesn't work" in capsys.readouterr().out

    def offline(self):
        raise OSError("no network")
    monkeypatch.setattr(WebClient, "auth_test", offline)
    with pytest.raises(SystemExit, match="couldn't be reached"):
        module.settings()


def test_question_bank_fits_slack():
    assert all(len(q) <= 75 for c in BANK["categories"] for q in c["questions"])
    assert see.thanks("ok", "Call Sam.").endswith("Call Sam.")

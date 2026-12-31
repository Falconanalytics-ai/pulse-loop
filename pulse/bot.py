"""The Slack bot. HR starts, approves and reads a survey without leaving Slack.

    Mac or Linux: bash start.sh practice        Windows: start.bat practice, or double-click start.bat

practice sends the survey only to you and adds made-up replies. For the real thing, give an employee
export with work emails instead, such as people.xlsx.

This file connects three parts: slack_views.py (what people see), graph.py (what happens next) and
store.py (where answers are kept). It uses Socket Mode, so Slack never reaches into your network.
Leave it running while a survey is open. If it stops, start it again and it carries on.
"""
import argparse
import csv
import getpass
import json
import random
import re
import secrets
import shutil
import sys
import threading
import time
import traceback
import webbrowser
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from pulse import ROOT
from pulse import slack_views as see
from pulse.ai import PRACTICE, AIError, get_ai
from pulse.checks import screen
from pulse.graph import Survey
from pulse.plugin import BANK, department_gaps, plain, results_page, review, roster, table
from pulse.store import Store

OUT, ENV = ROOT / "out", ROOT / ".env"
EMAIL = ["email", "work email", "email address", "primary work email", "email primary work", "business email", "company email", "work email address"]
PRACTICE_LOW = "Customer Support"
RUNNING = {"hr_approves_questions": "A survey is waiting for your approval. See the Messages tab.", "wait_for_replies": "A survey is open. See the Messages tab.",
           "hr_approves_results": "Draft results are waiting for you. See the Messages tab."}


class Bot:
    def __init__(self, client, people, listing, hr, ai, place, practice=False, later=None):
        """people: [{"id", "name", "team", "department", "slack_id"}]. listing: what roster.py works out, such as choices and merged."""
        self.client, self.listing, self.hr, self.ai, self.practice = client, listing, set(hr), ai, practice
        self.sorter = ai and ai.name                                # who groups the comments, so employees are told the truth
        self.store = Store(Path(place) / "slack-replies.sqlite", people, [d for d in listing["departments"] if d])
        self.store.keep_departments = True
        self.store.names = listing["names"]
        self.link = Path(place) / "slack-people.json"               # {Slack id: code}. The only place that joins the two
        self.everyone, self.code = people, {}
        self.progress = Path(place) / "slack-progress.sqlite"
        self.busy = threading.RLock()                               # one step of the survey at a time
        self.later = later or (lambda job: threading.Thread(target=job, daemon=True).start())
        self.give_codes()
        self.survey = self.open(self.store.latest())
        self.forget_people()

    def open(self, name):
        return name and Survey(name, self.ai, self.store, self.send, self.progress, remind=self.remind,
                               log=lambda step, _, problems: print(f"  {step}: {'passed' if not problems else 'sent back, ' + '; '.join(problems)}"))

    # --- who is who
    def give_codes(self):
        """Everyone is a random code in the files that say who was messaged and who replied. A hash of a name or an email wouldn't
        do: anyone with the employee list could work out the same hash. Answers and comments carry no code at all."""
        if self.link.exists():
            saved = json.loads(self.link.read_text("utf-8"))
        else:                                                       # a survey from an earlier version, still open, keeps the ids it started with
            started = self.store.known(self.store.latest())
            saved = {p["slack_id"] or p["id"]: p["id"] for p in self.everyone if p["id"] in started}
        self.code = {key: saved.get(key) or secrets.token_hex(8) for key in (p["slack_id"] or p["id"] for p in self.everyone)}
        new = self.link.with_suffix(".new")
        new.touch(mode=0o600)
        new.write_text(json.dumps(saved | self.code), "utf-8")
        new.replace(self.link)                                      # whole or not at all
        self.store.people = {self.code[key]: {**p, "id": self.code[key]} for p in self.everyone for key in [p["slack_id"] or p["id"]]}
        self.by_slack = {p["slack_id"]: code for code, p in self.store.people.items() if p["slack_id"]}

    def forget_people(self):
        """Once a survey has closed, nobody needs to know who replied. Delete the link and use new codes next time."""
        if self.survey and self.link.exists() and self.store.is_closed(self.survey.id) and self.store.known(self.survey.id) & set(self.code.values()):
            self.link.unlink()
            self.give_codes()

    # --- messages
    def say(self, blocks, words):
        self.client.chat_postMessage(channel=self.survey.state()["hr"], text=words, blocks=blocks)

    def deliver(self, person, survey, plan, reminder):
        slack_id = self.store.people[person]["slack_id"]
        if not slack_id:
            return self.practice                                    # made-up colleagues in a practice run
        from slack_sdk.errors import SlackApiError
        try:
            self.client.chat_postMessage(channel=slack_id, text=plan["message"], blocks=see.invitation(survey, plan, reminder))
        except SlackApiError as e:
            if e.response["error"] in ("channel_not_found", "user_not_found", "user_disabled", "is_inactive", "cannot_dm_bot", "messages_tab_disabled"):
                return False                                        # this person can't be reached. Anything else stops the survey
            raise
        return True

    def send(self, person, survey, plan):
        return self.deliver(person, survey, plan, False)

    def remind(self, person, survey, plan):
        self.deliver(person, survey, plan, True)

    # --- moving the survey on
    def step(self, action, only_at=None, key=None):
        """Do one thing to the survey, then show HR what it is waiting for."""
        with self.busy:
            if only_at and (not self.survey or self.survey.waiting() != only_at):
                return False
            if key and key != see.fingerprint(self.survey.state()["plan"]):
                return False
            try:
                action()
            except AIError as e:
                self.say([see.section(f"The replies are safe, but the AI step failed. {e}"),
                          see.buttons(see.button("Try again", "again", style="primary"), see.button("Show results without themes", "skip_ai"))], "The AI step failed")
                return True
            except Exception:
                traceback.print_exc()                               # the graph saved its place, so nothing is lost or sent twice
                self.say([see.section("Something went wrong and the survey has paused. Nobody will be messaged twice. The details are in the window where the bot runs."),
                          see.buttons(see.button("Try again", "again", style="primary"))], "The survey has paused")
                return True
            finally:
                self.forget_people()
            self.show()
            return True

    def show(self):
        s, at = self.survey.state(), self.survey.waiting()
        if at == "hr_approves_questions":
            warnings = [p.replace(" -> ", ": ") for p in s["problems"]] + [t for t in review(s["plan"], s["choices"])[1] if not t.startswith("Wording:")]
            if sum(s["choices"].values()) < 5:
                warnings.append("Fewer than 5 people would get this, so no results could be shown.")
            self.say(see.approval_card(s["plan"], s["choices"], warnings, self.sorter, self.practice), "A survey is ready for you to check")
        elif at == "wait_for_replies":
            if s.get("remind_at"):                                  # not again after the reminder
                self.say(see.open_card(*self.store.invited(self.survey.id), s["closes_at"], self.practice), "The survey is open")
        elif at == "hr_approves_results":
            draft, data, people = self.results()
            self.say(see.results_card(data, people, draft, department_gaps(data, self.listing), self.practice), "Draft results are ready")
            self.upload("pulse-results-draft.html")
        elif s["status"] == "published":
            self.say([see.section("Approved. The final page is below, ready for you to share. Tell employees what you heard, what will change and by when.")], "Results approved")
            self.upload("pulse-results.html", approved=True)
        else:
            self.say([see.section({"cancelled": "Cancelled. Nothing was sent.", "too few replies": "The survey closed with fewer than 5 replies, so nothing can be shown."}
                                  .get(s["status"], "The survey has stopped."))], "The survey has ended")
        self.show_home(s["hr"])

    def results(self):
        plan = self.survey.state()["plan"]
        return self.store.draft(self.survey.id), self.store.data(self.survey.id, plan), self.store.invited(self.survey.id)[0]

    def upload(self, name, approved=False):
        draft, data, people = self.results()
        page = results_page({**self.listing, "people": people}, data, draft, "Practice run with made-up replies" if self.practice else "", approved)
        channel = self.client.conversations_open(users=self.survey.state()["hr"])["channel"]["id"]
        self.client.files_upload_v2(channel=channel, filename=name, title="Survey results", content=page)

    def show_home(self, user):
        at = self.survey and (self.survey.waiting() or ("busy" if self.survey.stopped_midway() else None))
        self.client.views_publish(user_id=user, view=see.home(user in self.hr, at and RUNNING.get(at, "A survey is being sent or read. This can take a few minutes.")))

    # --- what HR does
    def finished(self):
        return not self.survey or not (self.survey.waiting() or self.survey.stopped_midway())

    def save_plan(self, user, plan):
        """HR pressed Review. Either a new survey, or a change to the one waiting for approval."""
        if self.finished():
            name = time.strftime("%Y%m%d-%H%M%S")
            self.store.remember(name)
            self.survey = self.open(name)
            choices = self.listing["choices"]
            return self.step(lambda: self.survey.start(plan=plan, chosen_by_hr=True, choices=choices, hr=user))
        return self.step(lambda: self.survey.answer("change", plan=plan), "hr_approves_questions")

    def press(self, action, key="-"):
        """An HR button. Returns False if the button belongs to an older card."""
        s = self.survey
        if not s:
            return False
        if action in ("approve", "cancel"):
            return self.step(lambda: s.answer(action), "hr_approves_questions", key)
        if action == "close":
            if self.practice and s.waiting() == "wait_for_replies":
                self.pretend()
            return self.step(lambda: s.answer("close"), "wait_for_replies")
        if action in ("approve_results", "redo"):
            return self.step(lambda: s.answer("approve" if action == "approve_results" else "redo"), "hr_approves_results")
        if action in ("again", "skip_ai") and s.stopped_midway():
            return self.step(lambda: s.resume_after_crash(**({"skip_ai": True} if action == "skip_ai" else {})))
        return False

    def tick(self, now=None):
        """Called every minute: send the reminder, or close the survey."""
        s, now = self.survey, now or time.time()
        if self.practice or not s or s.waiting() != "wait_for_replies":
            return
        state = s.state()
        if now >= state["closes_at"]:
            self.press("close")
        elif state["remind_at"] and now >= state["remind_at"]:
            self.step(lambda: s.answer("remind"), "wait_for_replies")

    def pretend(self):
        """Practice only: replies from the made-up company, with comments that fit the questions.

        Customer Support scores lower, and one topic comes only or mostly from there, so there is a difference to find.
        """
        rng, plan, rows = random.Random(1), self.survey.state()["plan"], read_sample("replies.csv")
        rows += [{"person": p["id"], "comment": "We hear about contracts too late."} for p in self.everyone if p["id"].startswith("legal")]
        place = {r["person"]: self.store.people[self.code[r["person"]]]["department"] for r in rows}
        about = [c["name"] for c in BANK["categories"] if any(q["text"] in c["questions"] for q in plan["questions"])] or ["Focus time"]
        aside = {r["person"]: r["comment"] for r in rows if r["comment"] and screen(r["comment"], self.store.names)[0] != "ok"}      # shows how these are handled
        support, others = [], []
        for a in about:
            if a in PRACTICE:
                first, *rest = PRACTICE[a]
                support += first["comments"]
                others += [c for t in rest for c in t["comments"]]
            else:                                                   # replies.csv is about focus time
                for c in (r["comment"] for r in read_sample("replies.csv") if r["comment"] and r["person"] not in aside):
                    (support if re.search(r"ping|chat|channel|message|notification", c, re.I) else others).append(c)
                others += [support.pop(), support.pop()]
        free = [p for p in rng.sample(list(place), len(place)) if p not in aside]
        wrote = aside | dict(zip([p for p in free if place[p] == PRACTICE_LOW], support)) | dict(zip([p for p in free if place[p] != PRACTICE_LOW], others))
        for person, where in place.items():
            low = where == PRACTICE_LOW
            scores = {i: min(5, max(1, round(rng.gauss(2.6 if low else 3.3, 1.1)))) for i, _ in see.questions_for(plan, where)}
            self.store.reply(self.survey.id, self.code[person], scores, wrote.get(person, "") if plan["open_question"] else "")

    # --- what employees do
    def answer_form(self, user, survey, where):
        person = self.by_slack.get(user)
        if not person or not self.survey or survey != self.survey.id or self.closed():
            return see.done_view(see.thanks("closed"))
        return see.answer_view(survey, self.survey.state()["plan"], self.store.people[person]["department"], self.sorter, where)

    def closed(self):
        return self.survey.state().get("decision") not in ("approve", "remind") or bool(self.survey.state().get("status") not in (None, "open"))

    def save_answer(self, user, note, values):
        """Returns the text to show. The name is used to check they haven't answered, then dropped."""
        if note["preview"]:
            return "This was a preview, so nothing was saved."
        if self.answer_form(user, note["survey"], None).get("callback_id") != "answered":
            return see.thanks("closed")
        plan = self.survey.state()["plan"]
        scores, comment = see.answers(values)
        kind = self.store.reply(note["survey"], self.by_slack[user], scores, comment)
        return see.thanks(kind, see.support(plan))


def wire(app, bot):
    """Connect Slack's events to the bot. Slack wants an answer within 3 seconds, so slow work runs afterwards."""
    def for_hr(work):
        def handler(ack, body, client):
            ack()
            if body["user"]["id"] in bot.hr:
                work(body, client)
        return handler

    @app.event("app_home_opened")
    def opened(event):
        if event.get("tab") == "home":
            bot.show_home(event["user"])

    @app.event("message")
    def ignore():
        pass                                                        # someone typed to the bot. Nothing is read or kept

    @app.action("start")
    @for_hr
    def start(body, client):
        if bot.finished():
            client.views_open(trigger_id=body["trigger_id"], view=see.pick_view())

    @app.view("picked")
    def picked(ack, body, view):
        texts = see.picked(view["state"]["values"])
        if body["user"]["id"] not in bot.hr:
            return ack()
        if not texts or len(texts) > see.MOST_PICKS:
            return ack(response_action="errors", errors={"own": f"Choose between 1 and {see.MOST_PICKS} questions."})
        plan = {"questions": [{"text": t, "for": "everyone"} for t in dict.fromkeys(texts)], "open_question": BANK["open_questions"][0],
                "message": see.MESSAGE, "contact": "", "days": 5}
        ack(response_action="update", view=see.edit_view(plan, bot.listing["choices"]))

    @app.view("edited")
    def edited(ack, body, view):
        user = body["user"]["id"]
        plan, wrong = see.edited(view["state"]["values"], json.loads(view["private_metadata"])["n"], bot.listing["choices"])
        if wrong:
            return ack(response_action="errors", errors=wrong)
        ack()
        if user in bot.hr:
            bot.later(lambda: bot.save_plan(user, plan))

    @app.action("change")
    @for_hr
    def change(body, client):
        plan = bot.survey and bot.survey.waiting() == "hr_approves_questions" and bot.survey.state()["plan"]
        if plan and see.fingerprint(plan) == body["actions"][0]["value"]:
            client.views_open(trigger_id=body["trigger_id"], view=see.edit_view(plan, bot.listing["choices"]))
        else:
            old(client, body)

    @app.action("preview")
    @for_hr
    def preview(body, client):
        plan, choices = bot.survey.state()["plan"], bot.listing["choices"]
        department = max(choices, key=lambda d: (len(see.questions_for(plan, d)), choices[d]))
        client.views_open(trigger_id=body["trigger_id"], view=see.answer_view(bot.survey.id, plan, department, bot.sorter, preview=True))

    @app.action("count")
    @for_hr
    def count(body, client):
        sent, _ = bot.store.invited(bot.survey.id)
        client.chat_postMessage(channel=body["user"]["id"], text=f"{bot.store.reply_count(bot.survey.id)} of {sent} people have replied so far.")

    def old(client, body):
        client.chat_postMessage(channel=body["user"]["id"], text="That button is out of date, so nothing happened. Use the newest message.")

    @app.action(re.compile("^(approve|cancel|close|approve_results|redo|again|skip_ai)$"))
    @for_hr
    def press(body, client):
        action = body["actions"][0]
        bot.later(lambda: bot.press(action["action_id"], action["value"]) or old(client, body))

    @app.action("answer")
    def answer(ack, body, client):
        ack()
        where = {"channel": body["channel"]["id"], "ts": body["message"]["ts"]}
        client.views_open(trigger_id=body["trigger_id"], view=bot.answer_form(body["user"]["id"], body["actions"][0]["value"], where))

    @app.view("answered")
    def answered(ack, body, view, client):
        note = json.loads(view["private_metadata"])
        message = bot.save_answer(body["user"]["id"], note, view["state"]["values"])
        ack(response_action="update", view=see.done_view(message))
        if note["where"]:                                           # the button goes, so nobody wonders if it was saved
            client.chat_update(**note["where"], text="Thank you. You have answered this survey.", blocks=[see.section("Thank you. You have answered this survey.")])


# --- people -------------------------------------------------------------------------------------

def read_sample(name):
    with open(ROOT / "data" / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def slack_users(client):
    """{email: Slack id} for everyone active in the workspace."""
    found = {}
    for page in client.users_list(limit=200):
        for u in page["members"]:
            email = u.get("profile", {}).get("email")
            if email and not u.get("deleted") and not u.get("is_bot"):
                found[email.lower()] = u["id"]
    return found


def listing(sizes, names):
    big, merged = roster.form_choices(sizes)
    choices = dict(big, **({roster.OTHER: sum(merged.values())} if merged else {}))
    return {"names": sorted(names), "departments": sorted(sizes), "choices": choices, "merged": sorted(merged), "small": roster.too_small(sizes)}


def practice_people(hr_id):
    """The made-up company, a Legal team of 5, and you in the largest department."""
    people = [{**p, "team": "", "slack_id": ""} for p in read_sample("people.csv")]
    me = {"id": "you", "name": "", "team": "", "department": Counter(p["department"] for p in people).most_common(1)[0][0], "slack_id": hr_id}
    legal = [{"id": f"legal{n}", "name": "", "team": "", "department": "Legal", "slack_id": ""} for n in range(5)]       # too small to get its own results
    everyone = people + legal + [me]
    about = listing(Counter(p["department"] for p in everyone), {w for p in people for w in p["name"].split()})
    return [{**p, "department": roster.OTHER if p["department"] in about["merged"] else p["department"]} for p in everyone], about


def people_from(path, users):
    """Everyone to survey from an employee export, matched to Slack by work email. Also returns who was left out, as counts."""
    headers, records = table(path, roster.KNOWN | set(EMAIL))
    col = roster.match(headers, {})
    email = next((h for h in headers for e in EMAIL if plain(h) == e), None)
    if not email or not col["department"]:
        sys.exit("The file needs a work email column and a department column. Columns found: " + ", ".join(h for h in headers if h))
    has_names = bool(col["name"] or (col["first"] and col["last"]))
    kept, names, left_out = roster.employees(records, col, no_names=not has_names)
    found = [(n, d) for n, d in kept if records[n][email].lower() in users]
    left_out["not found in Slack"] = len(kept) - len(found)
    about = listing(Counter(d for _, d in found), names)
    merged = set(about["merged"])
    people = [{"id": f"p{n}", "name": "", "team": "", "department": roster.OTHER if d in merged else d, "slack_id": users[records[n][email].lower()]} for n, d in found]
    return people, about, left_out


# --- starting up --------------------------------------------------------------------------------

def manifest_link():
    return "https://api.slack.com/apps?new_app=1&manifest_json=" + quote((ROOT / "config" / "slack-app.json").read_text("utf-8"))


def token(pasted):
    """A Windows window can turn Ctrl+V into an invisible character, so keep only what a token can contain."""
    return re.sub(r"[^\w.-]", "", pasted)


TOKENS = {
    "SLACK_BOT_TOKEN": ("xoxb-", "OAuth & Permissions > Bot User OAuth Token"),
    "SLACK_APP_TOKEN": ("xapp-", "Basic Information > App-Level Tokens > Generate, with the scope connections:write")}
TROUBLE = {
    "invalid_auth": "Slack doesn't recognise this token. Part of it may be missing, so use Slack's Copy button and paste again.",
    "not_authed": "Slack didn't get a token.",
    "token_revoked": "This token was switched off. Reinstall the app in its Slack settings and copy the new token.",
    "account_inactive": "The app was removed from the workspace. Install it again in its Slack settings and copy the new token.",
    "missing_scope": "The token lacks a permission. For the xapp- token, make a new one with the scope connections:write. For the xoxb- token, reinstall the app.",
    "not_allowed_token_type": "This is the wrong kind of token for this step."}


def what_went_wrong(error):
    """One plain sentence for an error from Slack or the network."""
    from slack_sdk.errors import SlackApiError
    if isinstance(error, SlackApiError):
        code = error.response["error"]
        return TROUBLE.get(code, f"Slack refused, with the reason: {code}.")
    return "Slack couldn't be reached. Check your internet connection, and whether a VPN or company network blocks slack.com."


def token_problem(name, value):
    """Try the token with Slack. None if it works."""
    from slack_sdk import WebClient
    from slack_sdk.errors import SlackApiError
    start = TOKENS[name][0]
    if not value:
        return "Nothing arrived. Copy the token again, then right-click to paste."
    if not value.startswith(start):
        return f"That should start with {start}"
    try:
        client = WebClient(token=value)
        client.auth_test() if name == "SLACK_BOT_TOKEN" else client.apps_connections_open(app_token=value)
    except SlackApiError as e:                                      # never print the error itself, in case it holds the token
        return what_went_wrong(e)
    except Exception as e:                                          # no connection, so asking for the token again won't help
        sys.exit(f"\n{what_went_wrong(e)}")


def save_settings(saved):
    ENV.touch(mode=0o600)
    ENV.chmod(0o600)
    ENV.write_text("".join(f"{k}={v}\n" for k, v in saved.items()), "utf-8")


def settings(ask_comments=False):
    """Read .env, try the tokens, and ask for anything missing or refused. They stay in that file on this computer."""
    saved = dict(line.split("=", 1) for line in ENV.read_text("utf-8").splitlines() if "=" in line) if ENV.exists() else {}
    if not any(name in saved for name in TOKENS):
        print(f"\nFirst, make the Slack app. Your browser should open a page. If it doesn't, open this link:\n\n{manifest_link()}\n")
        webbrowser.open(manifest_link())
        print("Choose your workspace, then Create, then Install.")
        print("\nNow paste two tokens from the app's settings. Nothing appears as you paste. Don't share them with anyone.")
        if sys.platform == "win32":
            print("In this window, paste with a right-click. Ctrl+V may not work here.")
    for name, (start, where) in TOKENS.items():
        value = token(saved.get(name, ""))
        problem = token_problem(name, value) if value else "missing"
        if value and problem:
            print(f"\nThe saved {start} token doesn't work. {problem}")
        while problem:
            value = token(getpass.getpass(f"\n{where}\n{start}... : "))
            print(f"Received {len(value)} characters. Checking with Slack...")
            problem = token_problem(name, value)
            print(problem or "It works.")
        saved[name] = value
        save_settings(saved)
    if ask_comments or "PULSE_AI" not in saved:
        print("\nWho should sort the comments into themes?\n  1  Nobody yet. A practice run uses a keyword stand-in, not AI\n  2  Claude Code on this computer, signed in with your own plan. For testing\n"
              "  3  Claude with an API key, set as ANTHROPIC_API_KEY. For a company")
        saved["PULSE_AI"] = {"2": "plan", "3": "claude"}.get(input("1, 2 or 3: ").strip(), "off")
        save_settings(saved)
    return saved


def find_hr(saved, users):
    """The Slack ids of whoever may run surveys. Asks until an email matches."""
    while not (hr := [users[e.strip()] for e in saved.get("PULSE_HR", "").split(",") if e.strip() in users]):
        if saved.get("PULSE_HR"):
            print(f"{saved['PULSE_HR']} isn't in this Slack workspace. Your Slack profile shows the email it uses.")
        saved["PULSE_HR"] = input("\nThe email you use in Slack: ").strip().lower()
        save_settings(saved)
    return hr


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--comments", action="store_true", help="choose again who sorts the comments")
    p.add_argument("people", nargs="?", default="practice", help="practice, reset, or the path to an employee export")
    a = p.parse_args()
    sys.stdout.reconfigure(errors="replace")                        # a Windows window can't show every character
    if a.people == "reset":
        for folder in ("practice", "live"):
            shutil.rmtree(OUT / folder, ignore_errors=True)
        return print("Deleted every survey and reply on this computer.")
    from slack_bolt import App
    from slack_bolt.adapter.socket_mode import SocketModeHandler
    from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler

    env, practice = settings(a.comments), a.people == "practice"
    app = App(token=env["SLACK_BOT_TOKEN"])
    app.client.retry_handlers.append(RateLimitErrorRetryHandler(max_retry_count=10))
    users = slack_users(app.client)
    hr = find_hr(env, users)
    if practice:
        people, about = practice_people(hr[0])
        hr = hr[:1]
    else:
        people, about, left_out = people_from(a.people, users)
        print(f"{len(people)} people to survey. Left out: " + (", ".join(f"{n} {why}" for why, n in left_out.items() if n) or "nobody"))
        if not people:
            sys.exit("Nobody in the file was found in Slack.")
    ai = get_ai("scripted") if practice and env["PULSE_AI"] == "off" else None if env["PULSE_AI"] == "off" else get_ai(env["PULSE_AI"])
    if env["PULSE_AI"] == "plan":
        try:
            ai.check()
        except AIError as e:
            sys.exit(f"\n{e}\nOr start with --comments to choose someone else to sort the comments.")
    print("Comments: " + {"claude": "grouped by Claude.", "keywords": "grouped by keyword, without AI."}.get(ai and ai.name, "not grouped.")
          + " To change this, start again with --comments")
    bot = Bot(app.client, people, about, hr, ai, OUT / ("practice" if practice else "live"), practice)
    wire(app, bot)
    for user in hr:
        bot.show_home(user)
    if bot.survey and bot.survey.stopped_midway():
        bot.later(lambda: bot.press("again"))                       # it was closed in the middle of a step

    def clock():
        while True:
            time.sleep(60)
            try:
                bot.tick()
            except Exception:
                traceback.print_exc()
    threading.Thread(target=clock, daemon=True).start()
    print("\nReady. In Slack, open the Pulse Survey app and choose Start a survey. Keep this window open.")
    SocketModeHandler(app, env["SLACK_APP_TOKEN"]).start()


if __name__ == "__main__":
    from slack_sdk.errors import SlackApiError
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. Start it again to carry on.")
    except (SlackApiError, OSError) as e:
        if isinstance(e, OSError) and e.filename:                   # a file problem, not the network
            sys.exit(f"\n{e.strerror}: {e.filename}")
        sys.exit(f"\n{what_went_wrong(e)}")

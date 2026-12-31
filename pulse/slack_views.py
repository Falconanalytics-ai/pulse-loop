"""What people see in Slack. Every function here returns plain data and does nothing else."""
import datetime as dt
import hashlib
import json

from pulse import SETTINGS
from pulse.plugin import BANK, MIN, from_one_department, lowest_first, questions_for, sections

SCALE = ["1  Strongly disagree", "2  Disagree", "3  Neither", "4  Agree", "5  Strongly agree"]
MESSAGE = "HR would like your view on a few questions. It takes about a minute."
DAYS = [1, 2, 3, 5, 7, 10, 14]
MOST_PICKS = 8
TOP = 5            # themes on the results card. The page has them all


def text(t, limit=3000):
    return {"type": "plain_text", "text": t[:limit], "emoji": False}


def section(t):
    return {"type": "section", "text": text(t)}


def small(t):
    return {"type": "context", "elements": [text(t)]}


def button(label, action, value="-", style=None, sure=None):
    b = {"type": "button", "action_id": action, "text": text(label, 75), "value": value}
    if style:
        b["style"] = style
    if sure:
        b["confirm"] = {"title": text("Are you sure?"), "text": text(sure, 300), "confirm": text(label, 30), "deny": text("Go back")}
    return b


def buttons(*items):
    return {"type": "actions", "elements": list(items)}


def option(label, value):
    return {"text": text(label, 75), "value": str(value)}


def modal(name, title, submit, blocks, note=None):
    return {"type": "modal", "callback_id": name, "title": text(title, 24), "submit": text(submit, 24), "close": text("Cancel"),
            "private_metadata": json.dumps(note or {}), "blocks": blocks}


def fingerprint(plan):
    """An approval belongs to these exact words. A button on an older card no longer matches."""
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()[:16]


# --- HR: choose, change, approve ----------------------------------------------------------------

def pick_view():
    blocks = [section("Tick the questions you want. You can change the wording and choose departments next.")]
    for i, c in enumerate(BANK["categories"]):
        blocks.append({"type": "input", "block_id": f"c{i}", "optional": True, "label": text(c["name"]), "hint": text(c["about"]),
                       "element": {"type": "checkboxes", "action_id": "v", "options": [option(q, n) for n, q in enumerate(c["questions"])]}})
    blocks.append({"type": "input", "block_id": "own", "optional": True, "label": text("Your own statement, scored 1 to 5"),
                   "element": {"type": "plain_text_input", "action_id": "v", "max_length": 200}})
    blocks.append(small(BANK["note"]))
    return modal("picked", "Choose questions", "Next", blocks)


def picked(values):
    """The questions ticked on pick_view."""
    texts = [c["questions"][int(o["value"])] for i, c in enumerate(BANK["categories"]) for o in values[f"c{i}"]["v"].get("selected_options") or []]
    own = (values["own"]["v"].get("value") or "").strip()
    return texts + ([own] if own else [])


def edit_view(plan, choices):
    names = list(choices)
    everyone = option("Everyone", "everyone")
    blocks = [section("Change any wording. Clear a question to remove it.")]
    for i, q in enumerate(plan["questions"]):
        blocks.append({"type": "input", "block_id": f"q{i}", "optional": True, "label": text(f"Question {i + 1}, scored 1 to 5"),
                       "element": {"type": "plain_text_input", "action_id": "v", "multiline": True, "max_length": 200, "initial_value": q["text"]}})
        if len(names) > 1:
            chosen = [everyone] if q["for"] == "everyone" else [option(d, names.index(d)) for d in q["for"]]
            blocks.append({"type": "input", "block_id": f"d{i}", "label": text(f"Who gets question {i + 1}?"),
                           "element": {"type": "multi_static_select", "action_id": "v", "initial_options": chosen,
                                       "options": [everyone] + [option(d, n) for n, d in enumerate(names[:99])]}})
    blocks += [
        {"type": "input", "block_id": "open", "optional": True, "label": text("Open question, for everyone"),
         "element": {"type": "plain_text_input", "action_id": "v", "max_length": 200, "initial_value": plan["open_question"]}},
        {"type": "input", "block_id": "message", "label": text("Message employees see first"),
         "element": {"type": "plain_text_input", "action_id": "v", "multiline": True, "max_length": 500, "initial_value": plan["message"]}},
        {"type": "input", "block_id": "contact", "label": text("Who should people contact about something urgent?"), "hint": text("A name and how to reach them. This survey can't act on harassment, safety or a crisis."),
         "element": {"type": "plain_text_input", "action_id": "v", "max_length": 200, **({"initial_value": plan["contact"]} if plan.get("contact") else {})}},
        {"type": "input", "block_id": "days", "label": text("How long should it stay open?"),
         "element": {"type": "static_select", "action_id": "v", "initial_option": option(days(plan["days"]), plan["days"]), "options": [option(days(d), d) for d in DAYS]}}]
    return modal("edited", "Check your survey", "Review", blocks, {"n": len(plan["questions"])})


def days(n):
    return f"{n} day{'s' if n > 1 else ''}"


def edited(values, n, choices):
    """The plan from edit_view, and {field: problem} for anything that can't be left as it is."""
    names, questions, wrong = list(choices), [], {}
    for i in range(n):
        words = (values[f"q{i}"]["v"].get("value") or "").strip()
        if not words:
            continue
        who = [o["value"] for o in values[f"d{i}"]["v"].get("selected_options") or []] if f"d{i}" in values else ["everyone"]
        if "everyone" in who and len(who) > 1:
            wrong[f"d{i}"] = "Choose Everyone, or departments, but not both."
        audience = "everyone" if "everyone" in who else [names[int(v)] for v in who]
        if audience != "everyone" and sum(choices[d] for d in audience) < 10:
            wrong[f"d{i}"] = "Fewer than 10 people would get this, so the result might have to be hidden. Add a department."
        if words.lower() in [q["text"].lower() for q in questions]:
            wrong[f"q{i}"] = "This question is already on the list."
        questions.append({"text": words, "for": audience})
    if not questions:
        wrong["q0"] = "Keep at least one question."
    value = lambda k: (values[k]["v"].get("value") or "").strip()       # noqa: E731
    plan = {"questions": questions, "open_question": value("open"), "message": value("message"), "contact": value("contact"),
            "days": int(values["days"]["v"]["selected_option"]["value"])}
    wrong |= {k: "Please fill this in." for k in ("message", "contact") if not plan[k]}
    return plan, wrong


def approval_card(plan, choices, warnings, ai, practice=False):
    """Everything HR is agreeing to, in one message."""
    people, key = sum(choices.values()), fingerprint(plan)
    sure = "Practice run. Only you will get this survey." if practice else f"This sends a direct message to {people} {'people' if people != 1 else 'person'} now. It can't be undone."
    blocks = [section("Please check this survey. Nothing has been sent."), section(f"Message\n{plan['message']}")]
    for departments in sections(plan, choices).values():
        lines = [f"{n}. {t}" for n, (_, t) in enumerate(questions_for(plan, departments[0]), 1)]
        lines += [f"Open question: {plan['open_question']}"] if plan["open_question"] else []
        who = "Everyone" if len(departments) == len(choices) else ", ".join(departments)
        blocks.append(section(f"{who} ({sum(choices[d] for d in departments)} people)\n" + "\n".join(lines)))
    blocks.append(small(f"Employees also see: {promise(ai)} {support(plan)}"))
    blocks.append(small(f"Goes to each person as a direct message. Open for {days(plan['days'])}, then closes at 17:00 on the next working day. One reminder about halfway, at 10:00 on a weekday, only to people who haven't answered."))
    if warnings:
        blocks.append(section("Worth a second look\n" + "\n".join(f"• {w}" for w in warnings)))
    blocks.append(buttons(button("Approve and send", "approve", key, "primary", sure),
                          button("Change", "change", key), button("Preview", "preview", key), button("Cancel", "cancel", key)))
    return blocks


# --- employees ----------------------------------------------------------------------------------

def promise(ai="claude"):
    """ai: claude, keywords, or None when nothing sorts the comments."""
    return (f"Confidential, not anonymous. Until the survey closes, the bot knows whether you replied, so it can remind you once. Your scores and your comment are saved with your department, not your name, and not with each other. "
            f"HR sees results for {MIN} or more people, and which topics come mostly from one department. HR doesn't see your answers or your comment."
            + {"claude": " An AI tool, Claude, groups comments into themes after the names on our employee list are removed.",
               "keywords": " This practice run groups comments by keyword, without AI."}.get(ai, ""))


def support(plan):
    return f"This survey can't act on urgent problems. For harassment, safety or a crisis, contact: {plan['contact']}" if plan.get("contact") else SETTINGS["support"]


def invitation(survey, plan, reminder=False):
    return [section(("A reminder: " if reminder else "") + plan["message"]), buttons(button("Answer", "answer", survey, "primary"))]


def answer_view(survey, plan, department, ai, where=None, preview=False):
    options = [option(t, n) for n, t in enumerate(SCALE, 1)]
    blocks = [{"type": "input", "block_id": f"s{i}", "label": text(t), "element": {"type": "radio_buttons", "action_id": "v", "options": options}}
              for i, t in questions_for(plan, department)]
    if plan["open_question"]:
        blocks.append({"type": "input", "block_id": "comment", "optional": True, "label": text(plan["open_question"]), "hint": text("Please don't name yourself or anyone else."),
                       "element": {"type": "plain_text_input", "action_id": "v", "multiline": True, "max_length": 1000}})
    blocks += [small(promise(ai)), small(support(plan))]
    return modal("answered", "Preview" if preview else "Pulse survey", "Send", blocks, {"survey": survey, "where": where, "preview": preview})


def answers(values):
    """({question number: score}, comment)"""
    scores = {int(k[1:]): int(v["v"]["selected_option"]["value"]) for k, v in values.items() if k.startswith("s")}
    return scores, (values.get("comment", {}).get("v", {}).get("value") or "")


def thanks(kind, support_line=None):
    """What the employee sees next. Everyone sees the support line, so seeing it reveals nothing."""
    first = {"ok": "Thank you. Your answer is saved without your name.",
             "hold": "Thank you. Your score is saved. Your comment could have identified you, so it was not kept.",
             "urgent": "Thank you for telling us. Your comment sounds serious and this survey is the wrong place for it, so it "
                       "was not saved and nobody has been told. Please contact someone directly.",
             "already": "You have already answered this one, so nothing changed.",
             "closed": "This survey has closed, so your answer was not saved."}[kind]
    return f"{first}\n\n{support_line or SETTINGS['support']}"


def done_view(message):
    return {"type": "modal", "title": text("Pulse survey"), "close": text("Close"), "blocks": [section(message)]}


# --- HR: while it runs, and the results ----------------------------------------------------------

def open_card(sent, missed, closes_at, practice):
    if practice:
        return [section("Practice survey sent. Only you got it. Answer it in this chat, then come back here."),
                buttons(button("Add made-up replies and show results", "close", style="primary"))]
    day = dt.datetime.fromtimestamp(closes_at).strftime("%A %d %B, %H:%M")
    return [section(f"Sent to {sent} people. It closes on {day}." + (f" {missed} couldn't be reached in Slack." if missed else "")),
            buttons(button("How many replied?", "count"), button("Close now", "close", sure="Nobody can answer after this."))]


def score_line(q):
    n, scores = len(q["scores"]), [s for _, s in q["scores"]]
    if n < MIN:
        return f"{q['text']} Hidden, fewer than {MIN} answers."
    who = "" if q["for"] == "everyone" else f" Asked in {', '.join(q['for'])}."
    return f"{q['text']} {sum(s > 3 for s in scores) / n:.0%} agree, {sum(s < 3 for s in scores) / n:.0%} disagree, {n} answers.{who}"


def results_card(data, people, draft, gaps=(), practice=False):
    one = from_one_department(data, draft["themes"])
    total = sum(data["replied"].values())
    first, *rest = lowest_first(data["questions"])
    blocks = [section("Draft results. Only you can see them."
                      + (" This is a practice run, so every reply except yours is made up." if practice else ""))]
    if len(first["scores"]) >= MIN:
        blocks.append(section(("Lowest score\n" if rest else "Score\n") + score_line(first)))
    else:
        rest = [first] + rest
    if rest:
        blocks.append(section("Other questions, lowest first\n" * (len(first["scores"]) >= MIN) + "\n".join("• " + score_line(q) for q in rest)))
    blocks.append(section("Departments\n" + "\n".join(f"• {g}" for g in gaps))) if gaps else None
    blocks.append(section(f"{total} of {people} people replied ({total / people:.0%})."))
    if draft["themes"]:
        more = len(draft["themes"]) - TOP
        blocks.append(section("What the comments say\n" + "\n".join(
            f"• {t['title']}: {len(t['comment_ids'])}" + (f" to {len(t['comment_ids']) + len(t['unsure_ids'])}" if t["unsure_ids"] else "") + " comments" + (f". {one[t['title']]}" if t["title"] in one else "")
            for t in sorted(draft["themes"], key=lambda t: -len(t["comment_ids"]))[:TOP]) + (f"\nand {more} more in the file" if more > 0 else "")))
    elif draft.get("unread"):
        blocks.append(section(draft["unread"]))
    if draft["themes"]:
        blocks.append(small(("Comments were grouped by keyword, not by AI." if draft.get("by_keyword") else "Comments were grouped by Claude. Please check them.")
                            + " One comment can count under more than one theme, so don't add the numbers up."))
    blocks.append(small("The full page is in the file below. Approving removes the draft mark. It doesn't send the results to anyone."))
    blocks.append(buttons(button("Approve results", "approve_results", style="primary"), *([button("Write the themes again", "redo")] if draft["themes"] and not draft.get("by_keyword") else [])))
    return blocks


def home(is_hr, state):
    if not is_hr:
        return {"type": "home", "blocks": [section("HR uses this app to send short surveys. You'll get a message here when there is one.")]}
    return {"type": "home", "blocks": [
        {"type": "header", "text": text("Pulse survey")}, section(state or "Choose questions, decide who gets them, and approve. The app messages each person and brings you the results."),
        *([] if state else [buttons(button("Start a survey", "start", style="primary"))])]}

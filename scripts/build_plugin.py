"""Copy the rules into the Cowork plugin, make its sample files, and zip it: python -m scripts.build_plugin

The plugin has to stand alone, so it carries its own copy of pulse/checks.py. A test fails if they drift apart.
"""
import datetime as dt
import json
import random
import zipfile

from openpyxl import Workbook

from pulse import ROOT
from pulse.__main__ import read

PLUGIN = ROOT / "plugin"
SKILL = PLUGIN / "skills" / "pulse-survey"


def standalone_checks():
    code = (ROOT / "pulse" / "checks.py").read_text("utf-8")
    code = code.replace("from pulse import SETTINGS\n\nMIN = SETTINGS[\"min_group\"]", "MIN = 5          # never show anything built on fewer people than this")
    assert "pulse" not in code.split('"""')[2]
    return code


def workday_export(people, rng):
    """A made-up export with the mess real ones have: title rows, manager names, leavers, repeats, extra columns."""
    book = Workbook()
    sheet = book.active
    sheet.title = "All Workers"
    for line in (["All Workers"], ["Effective as of", "2026-03-31"], ["Company", "Larkfield (made-up company)"], []):
        sheet.append(line)
    sheet.append(["Employee ID", "Worker", "Supervisory Organization", "Department", "Location", "Worker Type", "Worker Status", "Hire Date", "Date of Birth", "Base Salary"])
    managers = {}
    rows = []
    for p in people:
        boss = managers.setdefault(p["team"], p["name"])
        rows.append([p["id"], p["name"], f"{p['team']} ({boss})", p["department"], p["location"], "Employee", "Active",
                     str(dt.date(2019, 1, 1) + dt.timedelta(rng.randrange(2500))), str(dt.date(1970, 1, 1) + dt.timedelta(rng.randrange(11000))), rng.randrange(48, 190) * 1000])
    for r in rng.sample(rows, 9):
        r[6] = "On Leave"
        r[1] += " (On Leave)"
    for r in rng.sample([r for r in rows if r[6] == "Active"], 14):
        r[6] = "Terminated"
    for r in rng.sample([r for r in rows if r[6] == "Active"], 11):
        r[5] = "Contingent Worker"
    for r in rng.sample([r for r in rows if r[6] == "Active" and r[5] == "Employee"], 6):
        r[3] = "Legal"
    rows += rng.sample(rows, 3)
    for r in rows:
        sheet.append(r)
    return book


def form_responses(rng):
    """Made-up replies to sample/plan.json, in the layout Microsoft Forms exports. Each department skips the others' questions."""
    plan = json.loads((SKILL / "sample" / "plan.json").read_text("utf-8"))
    shared, *extra = plan["questions"]
    lean = {"Priorities": -0.2, "My workload": 0.1, "Teams": 0.8}        # made up, so the three questions don't look alike
    book = Workbook()
    sheet = book.active
    sheet.append(["ID", "Start time", "Completion time", "Email", "Name", shared["text"], "Which department are you in?", *[q["text"] for q in extra], plan["open_question"]])
    words = ["1 - Strongly disagree", "2 - Disagree", "3 - Neither", "4 - Agree", "5 - Strongly agree"]
    replies = read("replies.csv")
    where = {p["id"]: p["department"] for p in read("people.csv")}
    rng.shuffle(replies)
    replies = [r for r in replies if r["comment"]] + [r for r in replies if not r["comment"]]
    replies = replies[:287]
    rng.shuffle(replies)
    for n, r in enumerate(replies, 1):
        t = dt.datetime(2026, 4, 1, 9) + dt.timedelta(minutes=n * 7)
        department = rng.choices([where[r["person"]].replace("Finance", "Another department"), "Prefer not to say"], [95, 5])[0]
        own = [words[min(5, max(1, round(rng.gauss(3 + next(v for k, v in lean.items() if q["text"].startswith(k)), 1.1)))) - 1]
               if department in q["for"] else None for q in extra]
        sheet.append([n, t, t + dt.timedelta(seconds=70), "anonymous", None, words[int(r["score"]) - 1], department, *own, r["comment"] or None])
    return book


def main():
    (SKILL / "scripts" / "checks.py").write_text(standalone_checks(), "utf-8")
    rng = random.Random(3)
    (SKILL / "sample").mkdir(exist_ok=True)
    workday_export(read("people.csv"), rng).save(SKILL / "sample" / "workday-export.xlsx")
    form_responses(rng).save(SKILL / "sample" / "form-responses.xlsx")

    with zipfile.ZipFile(ROOT / "pulse-survey-plugin.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(PLUGIN.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                z.write(f, f.relative_to(PLUGIN))
    print("Wrote pulse-survey-plugin.zip")


if __name__ == "__main__":
    main()

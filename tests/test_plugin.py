"""The Cowork plugin, run the way Claude runs it: as separate commands on messy files."""
import csv
import json
import random
import re
import subprocess
import sys

import pytest

from pulse import ROOT
from scripts.build_plugin import SKILL, standalone_checks


def run(script, *args, cwd):
    return subprocess.run([sys.executable, SKILL / "scripts" / f"{script}.py", *map(str, args)], cwd=cwd, capture_output=True, text=True)


def write(path, rows, delimiter=",", encoding="utf-8"):
    with open(path, "w", newline="", encoding=encoding) as f:
        csv.writer(f, delimiter=delimiter).writerows(rows)
    return path


STAFF = [[f"{i}", f"Zed{chr(97 + i % 26)}", f"Quill{chr(97 + i // 26)}", "Care" if i < 20 else "Lab" if i < 34 else "Legal", "Active"] for i in range(40)]


@pytest.fixture
def staff(tmp_path):
    write(tmp_path / "staff.csv", [["Staff list, March"], [], ["File Number", "First Name", "Last Name", "Home Department", "Employment Status"], *STAFF], ";", "cp1252")
    out = run("roster", "staff.csv", cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    return tmp_path, json.loads(out.stdout)


def replies(folder, comments, name="anonymous", n=30):
    rows = [["ID", "Email", "Name", "My workload is manageable.", "Which department?", "What would help?"]]
    rows += [[i, name, "", f"{i % 5 + 1} - x", "Care" if i % 2 else "Another department", comments[i] if i < len(comments) else ""] for i in range(n)]
    write(folder / "form.csv", rows)
    return run("replies", "clean", "form.csv", cwd=folder)


def test_rules_have_not_drifted():
    assert (SKILL / "scripts" / "checks.py").read_text("utf-8") == standalone_checks(), "Run: python -m scripts.build_plugin"


def test_files_claude_needs():
    skill = (SKILL / "SKILL.md").read_text("utf-8")
    name, description = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", skill).groups()
    assert name == SKILL.name and len(description) <= 1024
    for path in re.findall(r"(?:scripts|sample|references)/[\w-]+\.\w+", skill):
        assert (SKILL / path).exists(), path
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text("utf-8"))
    plugin = json.loads((ROOT / market["plugins"][0]["source"] / ".claude-plugin" / "plugin.json").read_text("utf-8"))
    assert plugin["name"] == market["plugins"][0]["name"]


def test_sample_export(tmp_path):
    out = json.loads(run("roster", SKILL / "sample" / "workday-export.xlsx", cwd=tmp_path).stdout)
    assert out["people_to_survey"] == 398 and sum(out["left_out"].values()) == 37          # 435 rows in the file
    assert out["sensitive_columns_ignored"] == ["Date of Birth", "Base Salary"]


def test_other_systems_and_small_departments(staff):
    _, out = staff
    assert out["people_to_survey"] == 40
    assert out["people_per_choice"] == {"Care": 20, "Another department": 20}              # Legal has 6, so Lab joins it


def test_unknown_columns_ask_instead_of_guessing(tmp_path):
    write(tmp_path / "x.csv", [["Name", "Squad"], ["Ann Li", "Red"]])
    out = run("roster", "x.csv", cwd=tmp_path)
    assert out.returncode and "Squad" in out.stderr
    assert run("roster", "x.csv", "--use", "department=Squad", cwd=tmp_path).returncode == 0


def test_output_never_shows_a_name(staff):
    folder, out = staff
    assert "Zeda" not in json.dumps(out)
    shown = replies(folder, ["Zeda Quilla never replies", "I was harassed last week", "I'm the only nurse on nights"])
    result = json.loads(shown.stdout)
    assert list(result["comments"].values()) == ["[name] [name] never replies"]
    assert result["serious_comments_for_HR_to_read_in_the_form"]["reply_numbers"] == [2]
    assert "harassed" not in shown.stdout + (folder / "work" / "replies.json").read_text("utf-8")


def test_stops_if_the_form_recorded_names(staff):
    out = replies(staff[0], [], name="zeda@example.com")
    assert out.returncode and out.stderr.startswith("STOP")


def test_report(staff):
    folder, _ = staff
    replies(folder, [f"Rota comes out late again {i}" for i in range(8)])
    theme = {"title": "The rota arrives too late", "summary": "People can't plan their week.", "counts_if": "Comments that say the rota is late.", "comment_ids": ["c1", "c2", "c3", "c4", "c5"]}

    def report(*flags, rest=("c6", "c7", "c8"), **change):
        (folder / "themes.json").write_text(json.dumps({"headline": "People <want> the rota sooner", "themes": [{**theme, **change}],
                                                        "not_in_a_theme": rest, "next_step": "Publish the rota a week ahead."}))
        return run("replies", "report", "themes.json", *flags, cwd=folder)
    assert "fewer than 5" in report(comment_ids=["c1", "c2"]).stderr
    assert "names a person" in report(summary="Zeda sends the rota late.").stderr
    assert not (folder / "pulse-results.html").exists()
    assert report().returncode == 0
    page = (folder / "pulse-results.html").read_text("utf-8")
    assert "&lt;want&gt;" in page and "{{" not in page and "75%" in page
    assert "Draft. HR has not approved" in page and "approved by HR" not in page
    assert "Another department combines Lab and Legal" in page and "Publish the rota" in page
    assert "no counts_if" in report(counts_if="").stderr
    assert "already counted: c5, c99" in report(unsure_ids=["c5", "c99"]).stderr
    assert report(unsure_ids=["c6"], rest=("c7", "c8")).returncode == 0                      # one that could go either way
    page = (folder / "pulse-results.html").read_text("utf-8")
    assert "<b>5 to 6</b>" in page and "2 comments didn't fit" in page
    assert "c8" in report(rest=("c6", "c7")).stderr                 # a comment nobody accounted for
    assert report("--approved").returncode == 0
    page = (folder / "pulse-results.html").read_text("utf-8")
    assert "Draft." not in page and "approved by HR" in page


def test_too_few_replies(staff):
    folder, _ = staff
    out = replies(folder, [], n=4)
    assert not json.loads(out.stdout)["enough_to_report"]
    (folder / "t.json").write_text('{"headline": "x", "themes": []}')
    assert "Nothing can be shown" in run("replies", "report", "t.json", cwd=folder).stderr


def test_only_real_differences_are_called_out():
    sys.path.insert(0, str(SKILL / "scripts"))
    from replies import stands_out
    rng, alarms = random.Random(1), 0
    for _ in range(1000):                                            # six departments with no real difference
        groups = {d: [min(5, max(1, round(rng.gauss(2.9, 1)))) for _ in range(12 if d < "D" else 60)] for d in "ABCDEF"}
        alarms += bool(stands_out(groups, list(groups)))
    assert alarms / 1000 < 0.07                                     # built for 5%
    groups["F"] = [min(5, s + 1) for s in groups["F"]]
    assert "F" in [g for g, _, _ in stands_out(groups, list(groups))]


SHARED, CARE, LAB, OPEN = "My workload is manageable.", "I get time to build new skills.", "The meetings I attend are worth the time.", "What would help?"


def make_plan(folder, *questions, open_question=OPEN):
    (folder / "work" / "plan.json").write_text(json.dumps({"questions": [{"text": t, "for": f} for t, f in questions], "open_question": open_question}))


def plan(folder, command):
    return run("plan", command, cwd=folder)


def test_nothing_is_made_before_approval(staff):
    folder, _ = staff
    make_plan(folder, (SHARED, "everyone"), (CARE, ["Care"]))
    assert plan(folder, "form").returncode and "not approved" in plan(folder, "form").stderr
    assert plan(folder, "check").returncode == 0 and plan(folder, "form").returncode                    # a check is not an approval
    assert plan(folder, "approve").returncode == 0
    form = plan(folder, "form").stdout
    assert re.search("Care +-> go to section 2", form) and re.search("Prefer not to say +-> go to section 3", form)
    for change in ((SHARED, CARE), ('["Care"]', '["Another department"]'), (OPEN, "What gets in your way?")):
        file = folder / "work" / "plan.json"
        before = file.read_text("utf-8")
        after = json.dumps(json.loads(before)).replace(*change)
        assert after != json.dumps(json.loads(before))
        file.write_text(after)
        assert plan(folder, "form").returncode, change                                                 # any edit cancels it
        file.write_text(before)


def test_who_gets_what_is_checked(staff):
    folder, _ = staff
    for audience in (["Legal"], []):                                                                   # merged away, and nobody
        make_plan(folder, (SHARED, "everyone"), (CARE, audience))
        assert plan(folder, "check").returncode and plan(folder, "approve").returncode
    make_plan(folder, (CARE, ["Care"]), (LAB, ["Another department"]))
    assert "can't be compared" in plan(folder, "check").stdout


def test_departments_with_different_questions(staff):
    folder, _ = staff
    make_plan(folder, (SHARED, "everyone"), (CARE, ["Care", "Another department"]), (LAB, ["Another department"]))
    rows = [["ID", "Name", SHARED, "Which department?", CARE, CARE + "2", LAB, OPEN]]                    # one question, two sections, two columns
    for i in range(24):
        care = i < 20
        rows.append([i, "", "4 - Agree", "Care" if care else "Another department", "5 - x" if care else "", "" if care else "1 - x", "" if care else "2 - x", ""])
    write(folder / "form.csv", rows)
    out = run("replies", "clean", "form.csv", "--plan", "work/plan.json", cwd=folder)
    assert json.loads(out.stdout)["answers_per_question"] == {SHARED: 24, CARE: 24, LAB: 4}
    (folder / "themes.json").write_text(json.dumps({"headline": "Workload is fine", "themes": []}))
    assert run("replies", "report", "themes.json", cwd=folder).returncode == 0
    page = (folder / "pulse-results.html").read_text("utf-8")
    assert "Asked in Another department. Hidden" in page and page.count("Hidden to protect a small group") == 2
    rows[0][4] = "Something else"
    rows[0][5] = "Something new"
    write(folder / "form.csv", rows)
    assert CARE in run("replies", "clean", "form.csv", "--plan", "work/plan.json", cwd=folder).stderr


def test_two_columns_with_the_same_heading(tmp_path):
    sys.path.insert(0, str(SKILL / "scripts"))
    from table import table
    _, records = table(write(tmp_path / "x.csv", [["Name", "Q", "Q"], ["a", "1", ""], ["b", "", "2"]]), {"name"})
    assert [(r["Q"], r["Q (2)"]) for r in records] == [("1", ""), ("", "2")]


def test_question_bank():
    sys.path.insert(0, str(SKILL / "scripts"))
    from checks import question_problems
    bank = json.loads((SKILL / "references" / "question-bank.json").read_text("utf-8"))
    assert all(len(c["questions"]) == 3 for c in bank["categories"])
    for q in bank["open_questions"] + [q for c in bank["categories"] for q in c["questions"]]:
        assert not question_problems(q), q


def test_sample_replies_match_the_sample_plan(tmp_path):
    run("roster", SKILL / "sample" / "workday-export.xlsx", cwd=tmp_path)
    out = run("replies", "clean", SKILL / "sample" / "form-responses.xlsx", "--plan", SKILL / "sample" / "plan.json", cwd=tmp_path)
    assert out.returncode == 0 and min(json.loads(out.stdout)["answers_per_question"].values()) > 40


def test_each_department_is_shown_when_big_enough():
    sys.path.insert(0, str(SKILL / "scripts"))
    from replies import each_department

    def block(**groups):
        return each_department({"for": list(groups), "scores": [[d, s] for d, v in groups.items() for s in v]}, 1)
    same = block(Care=[2, 3, 4] * 10, Lab=[2, 3, 4] * 9)
    assert "33% agree, 30 answers" in same and "33% agree, 27 answers" in same and "No clear difference" in same
    assert "bigger than chance" in block(Care=[1, 2, 3] * 10, Lab=[3, 4, 5] * 10)
    small = block(Care=[2, 3, 4] * 10, Lab=[5] * 4)                                          # showing Care would give Lab away
    assert "answers" not in small and "hidden" in small
    assert block(Care=[2, 3, 4] * 10) == ""                                                  # already shown as the total


def test_headcounts_instead_of_a_list(tmp_path):
    out = json.loads(run("roster", "--counts", "Care=20; Lab=14; Legal=6", cwd=tmp_path).stdout)
    assert out["people_per_choice"] == {"Care": 20, "Another department": 20} and "slip through" in out["tell_HR"]
    result = json.loads(replies(tmp_path, ["The rota from Zeda Quill is late on Fridays", "My lead in Care sent Slack messages. I'm tired"], n=45).stdout)
    assert sorted(result["comments"].values()) == ["My lead in Care sent Slack messages. I'm tired", "The rota from [name?] [name?] is late on Fridays"]
    assert any("more replies than people invited" in w for w in result["warning"]) and any("slipped" in w for w in result["warning"])
    assert "Can't read" in run("roster", "--counts", "Care 20", cwd=tmp_path).stderr


def test_export_without_names(tmp_path):
    write(tmp_path / "x.csv", [["Department", "Employment Status"], *[["Care", "Active"]] * 12, ["Care", "Terminated"]])
    assert "--no-names" in run("roster", "x.csv", cwd=tmp_path).stderr
    out = json.loads(run("roster", "x.csv", "--no-names", cwd=tmp_path).stdout)
    assert out["people_to_survey"] == 12 and out["left_out"] == {"no longer employed": 1}

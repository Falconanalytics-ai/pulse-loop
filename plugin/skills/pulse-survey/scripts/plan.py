"""The questions: who gets which, checked, and approved by HR before anything is made.

    python plan.py picker --roster work/roster.json --out question-picker.html
    python plan.py check work/plan.json         wording, group sizes, and what each department will see
    python plan.py approve work/plan.json       only after HR has seen that and said yes
    python plan.py form work/plan.json          the form, section by section. Refuses without approval

plan.json: {"questions": [{"text": "...", "for": "everyone"}, {"text": "...", "for": ["Sales", "Engineering"]}], "open_question": "..."}

Approval belongs to the exact wording. If a question changes afterwards, HR has to approve again.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from checks import question_problems
from roster import SAFE_SIZE, SKIP

MOST = 5        # scored questions one person should get


def load(path):
    return json.loads(Path(path).read_text("utf-8"))


def audience(question, choices):
    return list(choices) if question["for"] == "everyone" else question["for"]


def seen_by(plan, choice):
    """The scored questions one department gets. Everyone's questions come first."""
    return ([q["text"] for q in plan["questions"] if q["for"] == "everyone"]
            + [q["text"] for q in plan["questions"] if q["for"] != "everyone" and choice in q["for"]])


def fingerprint(plan):
    content = {"questions": [{"text": q["text"], "for": q["for"]} for q in plan["questions"]], "open_question": plan.get("open_question", "")}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def review(plan, choices):
    """Return (must fix, worth telling HR)."""
    fix, tell = [], []
    texts = [q["text"].strip() for q in plan["questions"]]
    if not texts:
        return ["No question has been chosen."], []
    if len({t.lower() for t in texts}) != len(texts):
        fix.append("The same question is listed twice. Keep it once and list every department that gets it.")
    for q in plan["questions"]:
        if q["for"] != "everyone":
            if unknown := [d for d in q["for"] if d not in choices]:
                fix.append(f"Not a choice on the form: {', '.join(unknown)}. Small departments are merged, so use the merged name.")
            elif sum(choices[d] for d in q["for"]) < SAFE_SIZE:
                fix.append(f"Fewer than {SAFE_SIZE} people would get this, so the result might have to be hidden: {q['text']}")
    for text in texts + ([plan["open_question"]] if plan.get("open_question") else []):
        tell += [f"Wording: {text} -> {p}" for p in question_problems(text)]
    if not any(q["for"] == "everyone" for q in plan["questions"]):
        tell.append("No question goes to everyone, so departments can't be compared with each other.")
    if (longest := max(len(seen_by(plan, c)) for c in choices)) > MOST:
        tell.append(f"Some people would get {longest} scored questions. More than {MOST} usually means fewer people finish.")
    return fix, tell


def sections(plan, choices):
    """Departments that get the same extra questions share one section of the form."""
    groups = {}
    for c in choices:
        extra = tuple(q["text"] for q in plan["questions"] if q["for"] != "everyone" and c in q["for"])
        groups.setdefault(extra, []).append(c)
    return groups


def show_check(plan, choices):
    fix, tell = review(plan, choices)
    print(json.dumps({"must_fix": fix, "tell_HR": tell, "approved": plan.get("approved") == fingerprint(plan),
                      "what_each_department_gets": [{"departments": d, "people": sum(choices[x] for x in d), "questions": seen_by(plan, d[0]),
                                                     "open_question": plan.get("open_question", "")} for d in sections(plan, choices).values()]
                      if not fix else "fix the problems first"}, indent=2, ensure_ascii=False))
    return fix


def show_form(plan, choices):
    everyone = [q["text"] for q in plan["questions"] if q["for"] == "everyone"]
    split = sections(plan, choices)
    branching = any(split)
    answers = "1 - Strongly disagree / 2 - Disagree / 3 - Neither / 4 - Agree / 5 - Strongly agree"
    print("SECTION 1, for everyone")
    for t in everyone:
        print(f"  Scored, required: {t}\n    {answers}")
    last = f"section {len([e for e in split if e]) + 2}" if plan.get("open_question") else "the end, and submit"
    if len(choices) > 1:
        print("  Choice, required: Which department are you in?")
        number = 2
        for c in [*choices, SKIP]:
            extra = next((e for e, d in split.items() if c in d), ())
            print(f"    {c}" + (f"   -> go to {f'section {number + [e for e in split if e].index(extra)}' if extra else last}" if branching else ""))
    if branching:
        for i, extra in enumerate((e for e in split if e), 2):
            print(f"\nSECTION {i}, only for {', '.join(split[extra])}. After this section, go to {last}")
            for t in extra:
                print(f"  Scored, required: {t}\n    {answers}")
    if plan.get("open_question"):
        if branching:
            print(f"\n{last.upper()}, for everyone")
        print(f"  Long text, optional: {plan['open_question']}")


def picker(a):
    here = Path(__file__).parent
    data = {"bank": load(here.parent / "references" / "question-bank.json"), "choices": load(a.roster)["choices"], "merged": load(a.roster).get("merged", []), "small": SAFE_SIZE, "most": MOST}
    page = (here / "picker.html").read_text("utf-8").replace("/*DATA*/null", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"))
    Path(a.out).write_text(page, "utf-8")
    print(f"Wrote {a.out}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["picker", "check", "approve", "form"])
    p.add_argument("plan", nargs="?", default="work/plan.json")
    p.add_argument("--roster", default="work/roster.json")
    p.add_argument("--out", default="question-picker.html")
    a = p.parse_args()
    if a.command == "picker":
        return picker(a)
    plan, choices = load(a.plan), load(a.roster)["choices"]
    if a.command == "check":
        return sys.exit(1 if show_check(plan, choices) else 0)
    if fix := review(plan, choices)[0]:
        sys.exit("Fix this first:\n" + "\n".join(fix))
    if a.command == "approve":
        plan["approved"] = fingerprint(plan)
        Path(a.plan).write_text(json.dumps(plan, indent=2, ensure_ascii=False), "utf-8")
        return print("Approved. Any change to the questions will need a new approval.")
    if plan.get("approved") != fingerprint(plan):
        sys.exit("STOP. HR has not approved these exact questions. Show them what each department gets, ask, and only then run approve.")
    show_form(plan, choices)


if __name__ == "__main__":
    main()

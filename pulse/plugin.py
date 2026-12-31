"""Reuses the Cowork plugin's scripts, so both versions count, check and draw results the same way."""
import json
import sys

from pulse import ROOT, SETTINGS

SKILL = ROOT / "plugin" / "skills" / "pulse-survey"
sys.path.append(str(SKILL / "scripts"))

import checks  # noqa: E402
import plan as plans  # noqa: E402
import replies  # noqa: E402
import roster  # noqa: E402
from table import plain, table  # noqa: E402

__all__ = ["BANK", "MIN", "draft_problems", "must_fix", "plain", "questions_for", "results_page", "review", "roster", "sections", "table"]
MIN = checks.MIN = replies.MIN = SETTINGS["min_group"]
BANK = json.loads((SKILL / "references" / "question-bank.json").read_text("utf-8"))
draft_problems, results_page, sections, review = replies.draft_problems, replies.results_page, plans.sections, plans.review


def must_fix(plan, choices):
    return review(plan, choices)[0]


def questions_for(plan, department):
    """[(question number, text)] that one department gets."""
    return [(i, q["text"]) for i, q in enumerate(plan["questions"]) if q["for"] == "everyone" or department in q["for"]]

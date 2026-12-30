"""Check the wording of survey questions: python questions.py "First question" "Second question" """
import sys

from checks import question_problems

if len(sys.argv) < 2:
    sys.exit(__doc__)
bad = False
for q in sys.argv[1:]:
    problems = question_problems(q)
    bad = bad or bool(problems)
    print(f"{'FIX ' if problems else 'OK  '} {q}" + "".join(f"\n      {p}" for p in problems))
sys.exit(1 if bad else 0)

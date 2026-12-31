"""Can the bot find and start Claude Code on this computer? Used in the automatic tests, where nobody is signed in."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pulse.ai import AIError, PlanAI  # noqa: E402

ai = PlanAI()
print("Found:", ai.find())
for name, job in {"check": ai.check, "a real request": lambda: ai.write_report("Why?", {"c1": "Too many meetings"}, [])}.items():
    try:
        job()
        sys.exit(f"{name}: expected to be told to sign in")
    except AIError as e:
        print(f"{name}: {e}")
        if "sign" not in str(e).lower() and "log" not in str(e).lower():
            sys.exit(f"{name}: failed for another reason")

"""Make the made-up company. Running it again gives the same files.

Larkfield has 432 people in 36 teams. In month 3 it runs a pulse survey. Meetings come out on top, so
it tries meeting-free mornings: 12 teams from month 4, 12 from month 6, and 12 still waiting.

Because it is invented, the truth is known. The change adds 0.35 points. Separately, a busy season
ends in month 4 and lifts everyone by 0.30, which has nothing to do with the change.
"""
import csv
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pulse.effect import plan_waves  # noqa: E402

TRUTH, SEASON, MONTHS, SIZE = 0.35, 0.30, 8, 12
STARTS = [3, 5, 99]                     # month 4, month 6, still waiting (the first month is 0)
DEPARTMENTS = {"Engineering": 9, "Customer Support": 8, "Sales": 7, "Operations": 6, "Finance": 3, "Marketing": 3}
CITIES = ["Toronto", "Austin", "Dublin", "Lisbon"]
FIRST = "Amara Ben Carla Deepa Elif Femi Gita Hugo Ines Jonas Kavya Liam Marta Noor Oscar Priya Quinn Rosa Sam Tariq Uma Viktor Wen Ximena Yusuf Zoe Aiko Bruno Chloe Diego Emeka Farah".split()
LAST = "Nair Okafor Silva Tanaka Murphy Haddad Kowalski Lindqvist Moreau Osei Petrov Quispe Rahman Sato Thorne Ueda Varga Whitlock Xu Yilmaz Zanetti Abara Bianchi Costa Dunne Eriksen Fofana".split()


def simulate(rng, start, teams=36, truth=TRUTH, season=SEASON, usual=None):
    """Monthly average score of each team."""
    usual = rng.normal(2.95, 0.25, teams) if usual is None else usual
    month = np.arange(MONTHS)
    true = usual[:, None] + season * (month >= 3) + truth * (month >= np.asarray(start)[:, None])
    people = rng.binomial(SIZE, 0.75, true.shape).clip(5)
    return true + rng.normal(0, 0.08, true.shape) + rng.normal(0, 0.95, true.shape) / np.sqrt(people)


def load_comments():
    label, out = None, []
    for line in (ROOT / "scripts" / "comments.txt").read_text("utf-8").splitlines():
        if line.startswith("["):
            label = line.strip("[]")
        elif line and not line.startswith("#"):
            out.append((label, line))
    return out


def write(name, rows):
    with open(ROOT / "data" / name, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main():
    rng = np.random.default_rng(26)
    teams = [(f"{d} {n + 1}", d) for d, count in DEPARTMENTS.items() for n in range(count)]
    names = [f"{f} {l}" for f in FIRST for l in LAST]
    rng.shuffle(names)
    names.remove("Priya Nair")
    names.insert(0, "Priya Nair")
    people = [{"id": f"E{1000 + i}", "name": names[i], "team": teams[i // SIZE][0], "department": teams[i // SIZE][1],
               "location": str(rng.choice(CITIES)), "slack_id": ""} for i in range(len(teams) * SIZE)]
    write("people.csv", people)

    waves = plan_waves([t for t, _ in teams], STARTS, seed=4)
    start = np.array([waves[t] for t, _ in teams])
    scores = simulate(rng, start)
    write("team_scores.csv", [{"team": t, "start": start[i], **{f"m{m + 1}": f"{scores[i, m]:.3f}" for m in range(MONTHS)}}
                              for i, (t, _) in enumerate(teams)])

    # Month 3 in full: who replied, what they scored, and the comments, handed out at random.
    comments = [c for _, c in load_comments()]
    repliers = [p for p in people if rng.random() < 0.74]
    writers = set(rng.choice(len(repliers), len(comments), replace=False))
    rng.shuffle(comments)
    rows = []
    for k, p in enumerate(repliers):
        team = [t for t, _ in teams].index(p["team"])
        rows.append({"person": p["id"], "score": int(np.clip(round(rng.normal(scores[team, 2], 1.0)), 1, 5)),
                     "comment": comments.pop() if k in writers else ""})
    write("replies.csv", rows)


if __name__ == "__main__":
    main()

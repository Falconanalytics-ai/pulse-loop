"""Did the action work? Difference-in-differences for a change that reaches teams in waves.

The idea: teams that got the change early are compared with teams still waiting for it, over the
same months. If the whole company got happier for another reason, the waiting teams did too, and
that part cancels out.

scores: one row per team, one column per month. start: the month each team got the change (0 is the
first month). Use a number past the last month for teams that never did.
"""
import numpy as np


def effect(scores, start, last=None):
    """Average change caused by the action, in points, over the months after each wave began."""
    months, total, weight = scores.shape[1] if last is None else last, 0.0, 0
    for g in np.unique(start):
        wave = start == g
        for t in range(g, months):
            waiting = start > t                                     # never compare with a treated team
            if g == 0 or not waiting.any():
                continue
            change = scores[:, t] - scores[:, :g].mean(axis=1)      # against each team's own past
            total += wave.sum() * (change[wave].mean() - change[waiting].mean())
            weight += wave.sum()
    return total / weight if weight else float("nan")


def with_range(scores, start, draws=1000, seed=0):
    """The effect and a 95% range. Teams are redrawn whole, because one team's months move together."""
    rng, waves = np.random.default_rng(seed), [np.flatnonzero(start == g) for g in np.unique(start)]
    picks = (np.concatenate([rng.choice(w, len(w)) for w in waves]) for _ in range(draws))
    low, high = np.nanpercentile([effect(scores[p], start[p]) for p in picks], [2.5, 97.5])
    return effect(scores, start), low, high


def before_and_after(scores, start):
    """What most dashboards show: the same teams, after minus before. Wrong if anything else changed."""
    treated = [i for i, g in enumerate(start) if g < scores.shape[1]]
    return float(np.mean([scores[i, start[i]:].mean() - scores[i, :start[i]].mean() for i in treated]))


def false_start(scores, start):
    """Pretend each wave began a month early and measure that month. It should be close to zero.

    If it isn't, the early teams were already on a different path, and the comparison isn't fair.
    """
    gaps = []
    for g in np.unique(start[start < scores.shape[1]]):
        if g < 2:
            continue
        change = scores[:, g - 1] - scores[:, :g - 1].mean(axis=1)
        gaps.append(change[start == g].mean() - change[start > g].mean())
    return float(np.mean(gaps))


def plan_waves(teams, starts, seed):
    """Put teams in a random order and split them into waves. Do this before telling anyone."""
    order = np.random.default_rng(seed).permutation(len(teams))
    return {teams[i]: starts[k * len(starts) // len(teams)] for k, i in enumerate(order)}

"""Find the comments that match a question. This is the R in RAG, and it is small on purpose.

BM25 scores a comment higher when it contains the question's rarer words. It needs no AI and no
second vendor. It matches words, not meaning: "calls" does not find "meetings". evals/run.py
measures how much that costs.
"""
import math
import re
from collections import Counter

COMMON = set("a an and are as at be but by do for from get have how i in is it me my not of on or our so that the they this to we what when why with you about people say does need".split())


def words(text):
    return [re.sub(r"(ings|ing|es|s)$", "", w) for w in re.findall(r"[a-z]+", text.lower()) if w not in COMMON]


def search(question, comments, limit=10):
    """Return comment ids, best first. Comments that share no word with the question are left out."""
    docs = {i: Counter(words(t)) for i, t in comments.items()}
    average = sum(d.total() for d in docs.values()) / max(len(docs), 1)
    score = Counter()
    for w in set(words(question)):
        have = [i for i, d in docs.items() if d[w]]
        rarity = math.log(1 + (len(docs) - len(have) + 0.5) / (len(have) + 0.5))
        for i in have:
            n = docs[i][w]
            score[i] += rarity * n * 2.5 / (n + 1.5 * (0.25 + 0.75 * docs[i].total() / average))
    return [i for i, _ in score.most_common(limit)]

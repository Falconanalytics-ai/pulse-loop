"""Where replies are kept: one SQLite file inside the company.

Who has replied, what they scored and what they wrote are kept apart, with nothing to join them.
Each score is its own row, so one person's answers can't be lined up either. A
comment is not stored with a name, a team, a score or a time. The Slack bot also keeps the department
of a comment, and tells employees so. When the survey closes, that is erased for any department with
fewer than MIN comments. Rows have random ids, because rows in
arrival order would give away who wrote what. Someone could still recognise a colleague's writing.
"""
import json
import secrets
import sqlite3
import threading
from collections import Counter
from pathlib import Path

from pulse.checks import MIN, hide_small, mask_likely_names, screen

TABLES = """
CREATE TABLE IF NOT EXISTS invited (survey TEXT, person TEXT, sent INT DEFAULT 0, replied INT DEFAULT 0, PRIMARY KEY (survey, person));
CREATE TABLE IF NOT EXISTS score   (id TEXT PRIMARY KEY, survey TEXT, team TEXT, department TEXT, question INT, score INT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS comment (id TEXT PRIMARY KEY, survey TEXT, text TEXT, department TEXT DEFAULT '') WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS tally   (survey TEXT, kind TEXT, n INT, PRIMARY KEY (survey, kind));
CREATE TABLE IF NOT EXISTS draft   (survey TEXT PRIMARY KEY, themes TEXT);
CREATE TABLE IF NOT EXISTS reminded (survey TEXT, person TEXT, PRIMARY KEY (survey, person));
CREATE TABLE IF NOT EXISTS started (survey TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS turnout (survey TEXT, department TEXT, n INT, PRIMARY KEY (survey, department));
CREATE TABLE IF NOT EXISTS closed  (survey TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS result  (survey TEXT PRIMARY KEY, body TEXT);
"""


class Store:
    def __init__(self, path, people, places=None):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA secure_delete = ON")
        self.db.executescript(TABLES)
        if "department" not in {c[1] for c in self.db.execute("PRAGMA table_info(comment)")}:           # a file from an earlier version
            self.db.execute("ALTER TABLE comment ADD COLUMN department TEXT DEFAULT ''")
        self.keep_departments = False                               # with comments. Only where employees are told
        self.people = {p["id"]: p for p in people}
        self.names = sorted({part for p in people for part in p["name"].split()})
        self.places = places or sorted({p[k] for p in people for k in ("team", "department", "location")})
        self.lock = threading.Lock()                                # Slack replies arrive on several threads

    # --- sending
    def invite(self, survey):
        self.db.executemany("INSERT OR IGNORE INTO invited (survey, person) VALUES (?, ?)", [(survey, p) for p in sorted(self.people)])        # sorted, so the order says nothing

    def unsent(self, survey):
        return [p for p, in self.db.execute("SELECT person FROM invited WHERE survey = ? AND sent = 0", (survey,))]

    def mark_sent(self, survey, person, reached=True):
        with self.lock:
            self.db.execute("UPDATE invited SET sent = ? WHERE survey = ? AND person = ?", (1 if reached else 2, survey, person))

    def to_remind(self, survey):
        """Reached, hasn't replied, and hasn't been reminded yet."""
        return [p for p, in self.db.execute("SELECT person FROM invited WHERE survey = ? AND sent = 1 AND replied = 0 "
                                            "AND person NOT IN (SELECT person FROM reminded WHERE survey = ?)", (survey, survey))]

    def mark_reminded(self, survey, person):
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO reminded VALUES (?, ?)", (survey, person))

    def invited(self, survey):
        """(people messaged, people who couldn't be reached)"""
        n = Counter(s for s, in self.db.execute("SELECT sent FROM invited WHERE survey = ?", (survey,)))
        return n[1], n[2]

    def remember(self, survey):
        self.db.execute("INSERT OR IGNORE INTO started VALUES (?)", (survey,))

    def latest(self):
        row = self.db.execute("SELECT survey FROM started ORDER BY survey DESC LIMIT 1").fetchone()
        return row and row[0]

    # --- replying
    def reply(self, survey, person, scores, comment=""):
        """Save one reply and return its kind: ok, hold, urgent or already. scores is {question number: score}, or one score."""
        with self.lock:
            return self._reply(survey, person, scores if isinstance(scores, dict) else {0: scores}, comment)

    def _reply(self, survey, person, scores, comment):
        kind, text = screen(comment, self.names) if comment.strip() else ("ok", None)
        if text and not self.names:
            text = mask_likely_names(text, self.places)
        who = self.people[person]
        self.db.execute("BEGIN IMMEDIATE")                          # all of it, or none of it
        try:
            first = self.db.execute("UPDATE invited SET replied = 1 WHERE survey = ? AND person = ? AND replied = 0", (survey, person)).rowcount
            if first:
                for question, score in scores.items():
                    self.db.execute("INSERT INTO score VALUES (?, ?, ?, ?, ?, ?)", (secrets.token_hex(8), survey, who["team"], who["department"], question, int(score)))
                if text:
                    self.db.execute("INSERT INTO comment VALUES (?, ?, ?, ?)", (secrets.token_hex(8), survey, text, who["department"] if self.keep_departments else ""))
                self.db.execute("INSERT INTO tally VALUES (?, ?, 1) ON CONFLICT DO UPDATE SET n = n + 1", (survey, kind))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return kind if first else "already"

    # --- reading
    def reply_count(self, survey):
        return self.db.execute("SELECT COUNT(*) FROM invited WHERE survey = ? AND replied = 1", (survey,)).fetchone()[0]

    def comments(self, survey):
        """{short id: text}. The short ids are what the AI cites as evidence."""
        rows = self.db.execute("SELECT text FROM comment WHERE survey = ? ORDER BY id", (survey,)).fetchall()
        return {f"c{i}": text for i, (text,) in enumerate(rows, 1)}

    def comment_departments(self, survey):
        """{short id: department}, for the code that counts. Never given to the AI."""
        return {f"c{i}": d for i, (d,) in enumerate(self.db.execute("SELECT department FROM comment WHERE survey = ? ORDER BY id", (survey,)), 1)}

    def close(self, survey):
        """Keep how many replied in each department, so who replied can be forgotten. And where a department has only a few
        comments it can't be reported, so there is no reason to keep it beside them."""
        turnout = self.turnout(survey)
        with self.lock:
            self.db.executemany("INSERT OR REPLACE INTO turnout VALUES (?, ?, ?)", [(survey, d, n) for d, n in turnout.items()])
            self.db.execute("INSERT OR IGNORE INTO closed VALUES (?)", (survey,))
            self.db.execute("UPDATE comment SET department = '' WHERE survey = ? AND department IN "
                            "(SELECT department FROM comment WHERE survey = ? GROUP BY department HAVING COUNT(*) < ?)", (survey, survey, MIN))

    def is_closed(self, survey):
        return bool(self.db.execute("SELECT 1 FROM closed WHERE survey = ?", (survey,)).fetchone())

    def known(self, survey):
        """The codes of everyone in this survey."""
        return {p for p, in self.db.execute("SELECT person FROM invited WHERE survey = ?", (survey,))}

    def turnout(self, survey):
        """{department: how many replied}"""
        kept = Counter(dict(self.db.execute("SELECT department, n FROM turnout WHERE survey = ?", (survey,))))
        return kept or Counter(self.people[p]["department"] for p, in self.db.execute("SELECT person FROM invited WHERE survey = ? AND replied = 1", (survey,)) if p in self.people)

    def data(self, survey, plan):
        """Everything the results page needs, in the shape the Cowork plugin uses."""
        scores = {}
        for question, department, score in self.db.execute("SELECT question, department, score FROM score WHERE survey = ?", (survey,)):
            scores.setdefault(question, []).append([department, score])
        aside = dict(self.db.execute("SELECT kind, n FROM tally WHERE survey = ?", (survey,)))
        return {"questions": [{**q, "scores": scores.get(i, [])} for i, q in enumerate(plan["questions"])], "open_question": plan["open_question"],
                "replied": self.turnout(survey), "comments": self.comments(survey), "comment_departments": self.comment_departments(survey), "aside": {k: aside.get(k, 0) for k in ("urgent", "hold")}}

    def save_draft(self, survey, draft):
        self.db.execute("INSERT OR REPLACE INTO draft VALUES (?, ?)", (survey, json.dumps(draft)))

    def draft(self, survey):
        row = self.db.execute("SELECT themes FROM draft WHERE survey = ?", (survey,)).fetchone()
        return json.loads(row[0]) if row else None

    def publish(self, survey):
        """The result for the terminal and the demo page. It covers the first question."""
        groups = {}
        for department, score in self.db.execute("SELECT department, score FROM score WHERE survey = ? AND question = 0", (survey,)):
            groups.setdefault(department, []).append(score)
        everyone = [s for g in groups.values() for s in g]
        body = {"replies": len(everyone), "invited": len(self.people), "score": round(sum(everyone) / len(everyone), 2) if everyone else None,
                "departments": hide_small(groups),
                "themes": sorted(({"title": t["title"], "summary": t["summary"], "people": len(t["comment_ids"])} for t in self.draft(survey)["themes"]),
                                 key=lambda t: -t["people"]),
                "comments": len(self.comments(survey))}
        self.db.execute("INSERT OR REPLACE INTO result VALUES (?, ?)", (survey, json.dumps(body)))
        return body

    def result(self, survey):
        row = self.db.execute("SELECT body FROM result WHERE survey = ?", (survey,)).fetchone()
        return json.loads(row[0]) if row else None

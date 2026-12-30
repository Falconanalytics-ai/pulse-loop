"""Where replies are kept: one SQLite file inside the company.

Three tables that are never joined: who has replied, what they scored, and what they wrote. A
comment is not stored with a name, a team, a score or a time. Rows have random ids, because rows in
arrival order would give away who wrote what. Someone could still recognise a colleague's writing.
"""
import json
import secrets
import sqlite3
from pathlib import Path

from pulse.checks import hide_small, screen

TABLES = """
CREATE TABLE IF NOT EXISTS invited (survey TEXT, person TEXT, sent INT DEFAULT 0, replied INT DEFAULT 0, PRIMARY KEY (survey, person));
CREATE TABLE IF NOT EXISTS score   (id TEXT PRIMARY KEY, survey TEXT, team TEXT, department TEXT, score INT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS comment (id TEXT PRIMARY KEY, survey TEXT, text TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS tally   (survey TEXT, kind TEXT, n INT, PRIMARY KEY (survey, kind));
CREATE TABLE IF NOT EXISTS draft   (survey TEXT PRIMARY KEY, themes TEXT);
CREATE TABLE IF NOT EXISTS result  (survey TEXT PRIMARY KEY, body TEXT);
"""


class Store:
    def __init__(self, path, people):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA secure_delete = ON")
        self.db.executescript(TABLES)
        self.people = {p["id"]: p for p in people}
        self.names = sorted({part for p in people for part in p["name"].split()})
        self.places = sorted({p[k] for p in people for k in ("team", "department", "location")})

    # --- sending
    def invite(self, survey):
        self.db.executemany("INSERT OR IGNORE INTO invited (survey, person) VALUES (?, ?)", [(survey, p) for p in self.people])

    def unsent(self, survey):
        return [p for p, in self.db.execute("SELECT person FROM invited WHERE survey = ? AND sent = 0", (survey,))]

    def mark_sent(self, survey, person):
        self.db.execute("UPDATE invited SET sent = 1 WHERE survey = ? AND person = ?", (survey, person))

    # --- replying
    def reply(self, survey, person, score, comment=""):
        """Save one reply and return its kind: ok, hold, urgent or already."""
        kind, text = screen(comment, self.names) if comment.strip() else ("ok", None)
        who = self.people[person]
        self.db.execute("BEGIN IMMEDIATE")                          # all of it, or none of it
        try:
            first = self.db.execute("UPDATE invited SET replied = 1 WHERE survey = ? AND person = ? AND replied = 0", (survey, person)).rowcount
            if first:
                self.db.execute("INSERT INTO score VALUES (?, ?, ?, ?, ?)", (secrets.token_hex(8), survey, who["team"], who["department"], int(score)))
                if text:
                    self.db.execute("INSERT INTO comment VALUES (?, ?, ?)", (secrets.token_hex(8), survey, text))
                self.db.execute("INSERT INTO tally VALUES (?, ?, 1) ON CONFLICT DO UPDATE SET n = n + 1", (survey, kind))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return kind if first else "already"

    # --- reading
    def reply_count(self, survey):
        return self.db.execute("SELECT COUNT(*) FROM score WHERE survey = ?", (survey,)).fetchone()[0]

    def comments(self, survey):
        """{short id: text}. The short ids are what the AI cites as evidence."""
        rows = self.db.execute("SELECT text FROM comment WHERE survey = ? ORDER BY id", (survey,)).fetchall()
        return {f"c{i}": text for i, (text,) in enumerate(rows, 1)}

    def save_draft(self, survey, themes):
        self.db.execute("INSERT OR REPLACE INTO draft VALUES (?, ?)", (survey, json.dumps(themes)))

    def draft(self, survey):
        row = self.db.execute("SELECT themes FROM draft WHERE survey = ?", (survey,)).fetchone()
        return json.loads(row[0]) if row else []

    def publish(self, survey):
        groups = {}
        for department, score in self.db.execute("SELECT department, score FROM score WHERE survey = ?", (survey,)):
            groups.setdefault(department, []).append(score)
        everyone = [s for g in groups.values() for s in g]
        body = {"replies": len(everyone), "invited": len(self.people), "score": round(sum(everyone) / len(everyone), 2),
                "departments": hide_small(groups),
                "themes": sorted(({"title": t["title"], "summary": t["summary"], "people": len(t["comment_ids"])} for t in self.draft(survey)),
                                 key=lambda t: -t["people"]),
                "comments": len(self.comments(survey))}
        self.db.execute("INSERT OR REPLACE INTO result VALUES (?, ?)", (survey, json.dumps(body)))
        self.db.execute("DELETE FROM draft WHERE survey = ?", (survey,))
        return body

    def result(self, survey):
        row = self.db.execute("SELECT body FROM result WHERE survey = ?", (survey,)).fetchone()
        return json.loads(row[0]) if row else None

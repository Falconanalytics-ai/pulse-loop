"""Rules that run in plain code, before and after the AI. No AI is used in this file.

Each check returns a list of problems in plain English. An empty list means it passed. The same
sentences go back to the AI when it has to try again, so they never repeat what an employee wrote.
"""
import re

MIN = 5          # never show anything built on fewer people than this

LEADING = r"\b(don'?t you|wouldn'?t you|do you agree|how much do you (love|enjoy|value)|obviously|of course|amazing|excellent|great|exciting|improved|still struggling)\b"
IDENTIFYING = r"\b(your (name|age|job title|role|team|manager|start date|location|office)|how old|which (team|office|manager)|who (is|do you)|how long have you (worked|been))\b"
SENSITIVE = r"\b(health|illness|disab\w+|pregnan\w+|religio\w+|ethnic\w*|sexual\w*|politic\w*|union|medication|therapy)\b"


def question_problems(question):
    """Is this a fair question that keeps people unidentified?"""
    q, found = question.lower(), []
    if re.search(LEADING, q):
        found.append("It pushes people towards an answer.")
    if re.search(IDENTIFYING, q):
        found.append("The answer could identify the person.")
    if re.search(SENSITIVE, q):
        found.append("It asks about a sensitive personal topic.")
    if re.search(r"\b(and|or)\b", q):
        found.append("It may ask two things at once.")
    if len(q.split()) > 22:
        found.append("It is too long to read in a chat message.")
    return found


# --- What an employee wrote -------------------------------------------------------------------

URGENT = (r"harass|assault|threat(en|s)|discriminat|racis|sexis|bull(y|ied)|unsafe|touch(ed|es|ing) me|"
          r"hurt (myself|me)|\bkill|suicid|end my life|can'?t go on|retaliat")
SELF_IDENTIFYING = r"\b(i'?m|i am|as) (the|our) (only|head|lead|first|newest)\b|\bthe only (one|person|woman|man)\b"
CONTACT = r"[\w.+-]+@[\w-]+\.\w+|<@\w+>|\bE\d{3,}\b|\+?\d[\d\s().-]{7,}\d"
ALSO_WORDS = {"will", "mark", "may", "grace", "art", "rich"}       # names that are ordinary words too


def screen(comment, names):
    """Return (kind, safe_text). Runs before a comment is saved or sent to any AI.

    ok      names and contact details are replaced, the rest is kept
    hold    the person gives themselves away, so only the score is kept
    urgent  someone may need help, so nothing is kept and they are shown who to contact
    """
    if re.search(URGENT, comment, re.I):
        return "urgent", None
    if re.search(SELF_IDENTIFYING, comment, re.I):
        return "hold", None
    text = re.sub(CONTACT, "[removed]", comment)
    plain = [n for n in names if n.lower() not in ALSO_WORDS]
    if plain:
        text = re.sub(rf"\b({'|'.join(map(re.escape, plain))})\b", "[name]", text, flags=re.I)
    tricky = [n for n in names if n.lower() in ALSO_WORDS]
    if tricky:                                                      # only with a capital, mid-sentence
        text = re.sub(rf"(?<=[a-z,] )({'|'.join(n.title() for n in tricky)})\b", "[name]", text)
    return "ok", text


NOT_NAMES = set("i i'm i'd i'll i've slack teams microsoft google zoom outlook excel word workday sap jira ceo hr it ok q1 q2 q3 q4 "
                "monday tuesday wednesday thursday friday saturday sunday mondays tuesdays wednesdays thursdays fridays "
                "january february march april may june july august september october november december english".split())


def mask_likely_names(comment, places=()):
    """For when there is no list of names. Removes capitalised words, except known ones and the start of a sentence.

    It removes some words that aren't names, and misses a name that starts a sentence or has no capital.
    """
    known = NOT_NAMES | {w.lower() for p in places for w in p.split()}
    return re.sub(r"(?<=[\w,;:'\u2019)] )[A-Z][\w'\u2019-]*", lambda m: m[0] if re.sub(r"['\u2019]s$", "", m[0]).lower().replace("\u2019", "'") in known else "[name?]", comment)


# --- What the AI wrote ------------------------------------------------------------------------

NUMBERS = r"\d|%|\b(two|three|four|five|six|seven|eight|nine|ten|dozen|half|most|majority|everyone|nobody)\b"


def theme_problems(themes, comments, names, places=()):
    """Is every theme backed by enough people, and free of anything that points at one person?"""
    found, written = [], {i: re.findall(r"[a-z']+", c.lower()) for i, c in comments.items()}
    for theme in themes:
        title, ids = theme["title"], theme["comment_ids"]
        text = f"{title}. {theme['summary']}"
        if len(set(ids)) != len(ids) or not set(ids) <= set(comments):
            found.append("A theme points to comments that don't exist, or counts one twice.")
        if len(set(ids) & set(comments)) < MIN:
            found.append(f"A theme rests on fewer than {MIN} people.")
        if re.search(NUMBERS, text, re.I):
            found.append("A theme states an amount. Leave counting to the code.")
        if screen(text, names)[1] != text or any(re.search(rf"\b{re.escape(p)}\b", text, re.I) for p in places):
            found.append("A theme names a person, a team or a place.")
        words = " ".join(re.findall(r"[a-z']+", text.lower()))
        if any(" ".join(w[k:k + 6]) in words for w in written.values() for k in range(len(w) - 5)):
            found.append("A theme copies an employee's own words.")
    return sorted(set(found))


def hide_small(groups):
    """groups: {name: [scores]}. Return rows, with small groups hidden.

    If exactly one group is hidden, anyone could work it out from the company total, so the next
    smallest is hidden as well.
    """
    hidden = {g for g, s in groups.items() if len(s) < MIN}
    if len(hidden) == 1 and len(groups) > 1:
        hidden.add(min((g for g in groups if g not in hidden), key=lambda g: len(groups[g])))
    return [{"group": g, "people": None if g in hidden else len(s),
             "score": None if g in hidden else round(sum(s) / len(s), 2)} for g, s in sorted(groups.items())]

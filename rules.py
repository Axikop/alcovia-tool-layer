"""
STEP 5 of 6: RULES (called by the tools in STEP 4 whenever they need a decision)

Every judgement call about the data lives here, so there is one place to
review "is this answer right?" and "should this action be allowed?".

What is in this file:
  A. Which sessions are upcoming or past      (by the clock, not the status column)
  B. Roadmap warnings                         (a log that contradicts a "done" milestone)
  C. FAQ search                               (hide internal ones, newest policy wins,
                                               say nothing rather than guess)
  D. Reschedule rules                         (the checks that decide if an action may happen)

Where we are in the flow: tools.py (STEP 4) has already confirmed WHO is asking
(access.py, STEP 3). These functions decide WHAT is true or allowed. They never
choose which students a caller can reach. The only thing they know about the
caller is the role, which find_faqs uses to hide internal FAQs from families.
"""
import re
from datetime import timedelta

from data import IST, db, fail, parse_log_date

# Business rules. These come from the FAQ entries (the newest version of each).
MIN_NOTICE_HOURS = 12          # F017: at least 12 hours' notice to reschedule
MAX_RESCHEDULES_PER_MONTH = 3  # F017: up to 3 sessions a month per student
BREAK_START = (12, 30)         # F016: no sessions 30 Dec to 3 Jan (inclusive)
BREAK_END = (1, 3)
# Not from the FAQs: our own sanity limit, so a typo cannot park a session years away.
MAX_DAYS_AHEAD = 90


# --------------------------------------------------------------- A. sessions

def sessions_for(student_id, status):
    """A student's sessions, earliest first. status: 'upcoming', 'past' or None."""
    now = db["now"]
    found = [s for s in db["sessions"].values() if s["student_id"] == student_id]
    # Go by the clock, not the status column: S006 happened but still says "scheduled",
    # and S009 is cancelled so it is not "upcoming" even though it is in the future.
    if status == "upcoming":
        found = [s for s in found if s["_start"] > now and s["status"] == "scheduled"]
    elif status == "past":
        found = [s for s in found if s["_start"] <= now]
    return sorted(found, key=lambda s: s["_start"])


# ------------------------------------------------------------- B. roadmaps 

def roadmap_warnings(roadmap, student_id):
    """Progress logs written after the roadmap was last updated can contradict it."""
    updated = parse_log_date(roadmap["updated_at"])
    warnings = []
    for goal in roadmap["goals"]:
        for m in goal["milestones"]:
            if m["status"] != "done":
                continue
            for log in db["logs"]:
                if log["student_id"] != student_id or (updated and log["date"] <= updated):
                    continue
                text = log["text"].lower()
                if m["title"].lower() in text and ("pending" in text or "not submitted" in text):
                    warnings.append(
                        f"Milestone '{m['title']}' is marked done, but a progress log on "
                        f"{log['date'].isoformat()} says it is still pending. "
                        "Check with the coach before treating it as complete.")
    return warnings


# ---------------------------------------------------------------- C. FAQs 

STOPWORDS = set("""a an the is are was were be do does did can could should would will i me my we our
you your it its of to for in on at by with and or how what when where who why which about there this that
tell give get need want know please much many have has""".split())

# People say things differently from the FAQ text. Each word on the left is
# treated as the word on the right (applied to the question and the FAQ alike).
SYNONYMS = {
    "move": "reschedule", "postpone": "reschedule", "rebook": "reschedule", "shift": "reschedule",
    "holiday": "break", "holidays": "break", "vacation": "break", "christmas": "break",
    "different": "change", "switch": "change", "swap": "change",
    "duration": "long", "minutes": "long", "length": "long",
    "upi": "payment", "card": "payment", "cards": "payment", "instalment": "payment",
    "instalments": "payment", "installments": "payment", "pay": "payment", "paying": "payment",
    "payments": "payment",
    "hold": "pause", "paused": "pause", "absent": "miss", "skip": "miss",
    "programme": "program", "price": "fee", "cost": "fee",
    "emi": "payment", "privacy": "protected", "kids": "sibling", "siblings": "sibling",
    "refundable": "refund", "class": "session", "classes": "session", "child": "student",
}
# A few phrases that only mean something together.
PHRASES = {"money back": "refund", "new year": "break", "net banking": "payment",
           "change my session": "reschedule session", "change a session": "reschedule session",
           "change the timing": "reschedule"}
# Words that turn up in many FAQs. Matching only one of these proves nothing:
# "what is the session fee" must not return the FAQ about rescheduling a session.
COMMON_WORDS = {"session", "student", "mentor", "program", "alcovia", "change", "parent"}


def stem(word):
    """Very light stemming so 'tracked', 'tracking' and 'track' all match."""
    for suffix in ("ments", "ment", "ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            if suffix == "s" and word.endswith("ss"):
                continue
            word = word[:-len(suffix)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


def tokens(text):
    text = text.lower()
    for phrase, replacement in PHRASES.items():
        text = text.replace(phrase, replacement)
    out = set()
    for word in re.findall(r"[a-z0-9]+", text):
        if word in STOPWORDS:
            continue
        out.add(stem(SYNONYMS.get(word, word)))
    return out


COMMON = {stem(word) for word in COMMON_WORDS}


def asks_what_is(text):
    return text.lower().strip().startswith(("what is", "what's", "tell me about", "explain", "describe"))


def find_faqs(query, role):
    """Up to 5 FAQs that answer the query. An empty list means we have no answer."""
    wanted = tokens(query)

    # Hide internal FAQs from teens and parents.
    visible = [f for f in db["faqs"] if f["audience"] == "all" or role == "coach"]

    # Some questions appear twice with different answers (refund, reschedule).
    # Only the most recently updated one is current.
    newest = {}
    for f in visible:
        key = " ".join(sorted(tokens(f["question"])))
        if key not in newest or f["updated_at"] > newest[key]["updated_at"]:
            newest[key] = f

    scored = []
    for f in newest.values():
        q_tokens = tokens(f["question"])
        in_question = wanted & q_tokens
        in_answer = (wanted & tokens(f["answer"])) - in_question
        coverage = len(in_question | in_answer) / max(len(wanted), 1)

        # We only call something an answer if the question text matches, or the
        # answer text matches on several words. One stray word is not enough:
        # "book a flight" must not return the FAQ that happens to say "book".
        both_what_is = asks_what_is(query) and asks_what_is(f["question"])
        specific = in_question - COMMON or len(in_question) >= 2 or (both_what_is and coverage == 1)
        by_question = specific and coverage >= 0.34
        by_answer = len(in_answer) >= 4 and coverage >= 0.75
        if not (by_question or by_answer):
            continue

        score = 2 * len(in_question) + len(in_answer) + len(in_question) / max(len(q_tokens), 1)
        if both_what_is:
            score += 0.5  # "what is X?" should find the FAQ that is called "What is X?"
        scored.append((score, f["updated_at"], f))
    scored.sort(key=lambda row: row[:2], reverse=True)
    return [f for *_, f in scored[:5]]


# ------------------------------------------------------------ D. reschedule 

def in_winter_break(dt):
    day = dt.astimezone(IST)
    return (day.month, day.day) >= BREAK_START or (day.month, day.day) <= BREAK_END


def overlaps(start_a, minutes_a, start_b, minutes_b):
    return start_a < start_b + timedelta(minutes=minutes_b) and \
           start_b < start_a + timedelta(minutes=minutes_a)


def month_of(dt):
    local = dt.astimezone(IST)
    return [local.year, local.month]


def check_reschedule_rules(session, student, new_start):
    """Every rule about moving a session lives here. Raises an error if it must be refused."""
    now = db["now"]
    sid = student["student_id"]

    if student["status"] != "active":
        fail("invalid_request", f"This student's programme is {student['status']}; sessions cannot be moved.")
    if session["status"] != "scheduled":
        fail("invalid_request", f"This session is {session['status']} and cannot be rescheduled.")
    if session["_start"] <= now:
        fail("invalid_request", "This session is in the past and cannot be rescheduled.")
    if session["_start"] - now < timedelta(hours=MIN_NOTICE_HOURS):
        fail("invalid_request",
             f"Sessions need at least {MIN_NOTICE_HOURS} hours' notice to be rescheduled.")
    if new_start <= now:
        fail("invalid_request", "The new time must be in the future.")
    if new_start == session["_start"]:
        fail("invalid_request", "The session is already at that time.")
    if in_winter_break(new_start):
        fail("invalid_request", "There are no sessions from 30 December to 3 January.")
    if new_start - now > timedelta(days=MAX_DAYS_AHEAD):
        fail("invalid_request", f"Sessions can only be moved up to {MAX_DAYS_AHEAD} days ahead.")

    used = sum(1 for a in db["actions"]
               if a["type"] == "reschedule_session" and a["student_id"] == sid
               and a["month"] == month_of(now))
    if used >= MAX_RESCHEDULES_PER_MONTH:
        fail("invalid_request",
             f"This student has already rescheduled {MAX_RESCHEDULES_PER_MONTH} sessions this month.")

    for other in db["sessions"].values():
        if other is session or other["status"] != "scheduled":
            continue
        same_person = other["student_id"] == sid or other["mentor_id"] == session["mentor_id"]
        if same_person and overlaps(new_start, session["duration_min"],
                                    other["_start"], other["duration_min"]):
            fail("invalid_request", "That time clashes with another session. Please pick a different time.")
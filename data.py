"""
STEP 1 of 6: DATA (runs once, when the server starts, and again on /reset)

What happens in this file, in order:
  1. Define the shared pieces everyone else uses: the error type, the time
     helpers, and the in-memory database (`db`).
  2. Read the eight JSON files from the data/ folder.
  3. Clean the messy parts as we load them, so no other file has to worry:
       - " aarav khanna"          -> "Aarav Khanna"
       - progress dates "17/12/2026" -> real dates (the rest are YYYY-MM-DD)
       - log student_id "st003"   -> "ST003"
       - session S057 listed twice -> kept once
       - session times in UTC ("Z") -> real datetimes we compare by instant
  4. Reset the action log file to empty.
  5. Provide record_action(), which the 3 action tools use to write to the log.

What comes next: STEP 2 (app.py) starts handling requests using this data.
"""
import json
import os
import threading
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
ACTION_LOG = os.path.join(BASE_DIR, "actions_log.jsonl")

IST = timezone(timedelta(hours=5, minutes=30))

# One lock for everything. The data is small, so simple beats clever here:
# it stops two requests from both passing a check and then both writing.
lock = threading.RLock()

# The whole "database". Plain dicts and lists, filled by load_data().
db = {}


# ------------------------------------------------------------------ errors 

class ToolError(Exception):
    """Raised anywhere in the code; app.py turns it into {"ok": false, "error": ...}."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def fail(code, message):
    raise ToolError(code, message)


# ------------------------------------------------------------ time helpers 

def parse_datetime(value):
    """Parse an ISO datetime that carries a timezone. Returns an aware datetime."""
    if not isinstance(value, str) or not value.strip():
        fail("invalid_request", "A datetime string is required.")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        fail("invalid_request", f"'{value}' is not a valid ISO 8601 datetime.")
    if dt.tzinfo is None:
        fail("invalid_request",
             "The datetime must include a timezone offset, e.g. 2026-12-28T17:30:00+05:30.")
    try:
        dt.astimezone(IST)  # e.g. 9999-12-31T23:59:59-05:00 has no IST equivalent
    except OverflowError:
        fail("invalid_request", f"'{value}' is outside the supported date range.")
    return dt


def show_time(dt):
    # Always show times in IST so the same instant never looks like two answers.
    return dt.astimezone(IST).isoformat()


def parse_log_date(text):
    """Progress log dates are mostly YYYY-MM-DD but a few are DD/MM/YYYY."""
    text = str(text).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


# ---------------------------------------------------------- load and clean 

def read_json(name):
    with open(os.path.join(DATA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def clean_name(name):
    # students.json has " aarav khanna" (leading space, all lowercase)
    name = " ".join(str(name).split())
    if name == name.lower():
        name = name.title()
    return name


def load_data():
    # "now" comes from meta.json, never from the system clock.
    db["now"] = parse_datetime(read_json("meta.json")["now"])

    db["students"] = {}
    for s in read_json("students.json"):
        s["name"] = clean_name(s["name"])
        db["students"][s["student_id"]] = s
    db["parents"] = {p["parent_id"]: p for p in read_json("parents.json")}
    db["coaches"] = {c["coach_id"]: c for c in read_json("coaches.json")}
    db["roadmaps"] = {r["student_id"].upper(): r for r in read_json("roadmaps.json")}

    # sessions.json has a duplicated row (S057), so key by session_id
    db["sessions"] = {}
    for s in read_json("sessions.json"):
        if s["session_id"] not in db["sessions"]:
            s["_start"] = parse_datetime(s["start"])
            db["sessions"][s["session_id"]] = s

    db["logs"] = []
    for entry in read_json("progress_logs.json"):
        day = parse_log_date(entry["date"])
        if day is None:
            continue  
        db["logs"].append({
            "log_id": entry["log_id"],
            "student_id": entry["student_id"].strip().upper(),  # one is "st003"
            "date": day,
            "text": entry["text"],
        })

    db["faqs"] = read_json("faqs.json")
    db["actions"] = []
    db["counters"] = {"task": 0, "feedback": 0, "action": 0}


def reset_state():
    """Back to the original data and an empty action log."""
    with lock:
        load_data()
        open(ACTION_LOG, "w", encoding="utf-8").close()


# ------------------------------------------------------------- action log 

def record_action(kind, caller, student_id, details):
    """Called only after an action has succeeded: remember it in memory and in the file."""
    db["counters"]["action"] += 1
    entry = {
        "action_id": db["counters"]["action"],
        "type": kind,
        "at": show_time(db["now"]),
        "caller_id": caller["id"],
        "role": caller["role"],
        "student_id": student_id,
    }
    entry.update(details)
    db["actions"].append(entry)
    with open(ACTION_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
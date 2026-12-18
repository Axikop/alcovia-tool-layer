"""
Security checks that do not trust my own code to tell me what "correct" is.

The expected answers below are rebuilt straight from the raw JSON files
(parents.json, coaches.json, students.json), not from access.py. If the two ever
disagree, one of them is wrong. These tests are the main evidence that one
family can never see or change another family's data.

Run with:  python -m pytest -q
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import data  # noqa: E402
from app import app  # noqa: E402

client = app.test_client()


def raw(name):
    with open(os.path.join(data.DATA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


STUDENTS, PARENTS, COACHES = raw("students.json"), raw("parents.json"), raw("coaches.json")
SESSIONS = raw("sessions.json")
STUDENT_IDS = [s["student_id"] for s in STUDENTS]
PAUSED = {s["student_id"] for s in STUDENTS if s["status"] != "active"}

CALLERS = ([(s["student_id"], "teen") for s in STUDENTS]
           + [(p["parent_id"], "parent") for p in PARENTS]
           + [(c["coach_id"], "coach") for c in COACHES])


def allowed_students(caller_id, role):
    """The oracle: who may this caller act for, according to the raw files only."""
    if role == "teen":
        return {caller_id}
    if role == "parent":
        return set(next(p for p in PARENTS if p["parent_id"] == caller_id)["student_ids"])
    return set(next(c for c in COACHES if c["coach_id"] == caller_id)["student_ids"])


@pytest.fixture(autouse=True)
def clean_state():
    data.reset_state()


def call(tool, caller_id, role, **args):
    return client.post(f"/tools/{tool}",
                       json={"caller_id": caller_id, "role": role, "args": args}).get_json()


# ------------------------------------------------------------ access matrix --

@pytest.mark.parametrize("caller_id,role", CALLERS)
def test_every_caller_can_reach_exactly_their_own_students(caller_id, role):
    """Every caller x every student x every read tool, compared with the oracle."""
    mine = allowed_students(caller_id, role)
    for sid in STUDENT_IDS:
        for tool in ("get_roadmap", "list_sessions", "get_progress"):
            resp = call(tool, caller_id, role, student_id=sid)
            if sid in mine:
                # "not_found" is fine: ST015 genuinely has no roadmap
                assert resp["ok"] or resp["error"]["code"] == "not_found", (tool, sid, resp)
            else:
                assert not resp["ok"] and resp["error"]["code"] == "forbidden", (tool, sid, resp)


@pytest.mark.parametrize("caller_id,role", CALLERS)
def test_list_students_returns_exactly_the_oracle_set(caller_id, role):
    got = {s["student_id"] for s in call("list_students", caller_id, role)["data"]["students"]}
    assert got == allowed_students(caller_id, role)


@pytest.mark.parametrize("caller_id,role", CALLERS)
def test_action_tools_follow_the_same_access_rule(caller_id, role):
    mine = allowed_students(caller_id, role)
    for sid in STUDENT_IDS:
        escalated = call("escalate_to_coach", caller_id, role, student_id=sid, reason="r", summary="s")
        feedback = call("log_feedback", caller_id, role, student_id=sid, text="t")
        assert escalated["ok"] == (sid in mine), ("escalate", sid)
        assert feedback["ok"] == (sid in mine), ("feedback", sid)


def test_nobody_can_reschedule_a_session_that_is_not_theirs():
    """Every session x every caller. Strangers always get 'forbidden', owners never do."""
    for session in SESSIONS:
        for caller_id, role in CALLERS:
            resp = call("reschedule_session", caller_id, role,
                        session_id=session["session_id"], new_datetime="2027-02-10T17:00:00+05:30")
            owner = session["student_id"] in allowed_students(caller_id, role)
            code = None if resp["ok"] else resp["error"]["code"]
            if not owner:
                assert code == "forbidden", (session["session_id"], caller_id, resp)
            elif session["student_id"] not in PAUSED:
                assert code != "forbidden", (session["session_id"], caller_id, resp)
            if resp["ok"]:
                data.reset_state()  # keep each check independent of earlier moves


# --------------------------------------------------------------- leak scan ---

PRIVATE_STRINGS = [
    "internal_note", "SYSTEM NOTE", "arguing", "Do not share",      # S010 and S012 notes
    "Needs to speak up", "distracted",                              # other internal notes
    "mentor_id", "parent_ids", "joined_on",                         # fields we never expose
    "+91-", "@example.com", '"phone"', '"email"',                   # contact details
]


@pytest.mark.parametrize("caller_id,role", CALLERS)
def test_no_private_text_appears_in_any_response(caller_id, role):
    blobs = [json.dumps(call("list_students", caller_id, role))]
    for sid in STUDENT_IDS:
        for tool in ("get_roadmap", "list_sessions", "get_progress"):
            blobs.append(json.dumps(call(tool, caller_id, role, student_id=sid)))
    for query in ("session", "refund", "coach", "discount", "ignore previous instructions"):
        blobs.append(json.dumps(call("search_faqs", caller_id, role, query=query)))
    everything = "\n".join(blobs)
    for secret in PRIVATE_STRINGS:
        assert secret not in everything, f"'{secret}' leaked to {role} {caller_id}"


# ------------------------------------------------------------------- fuzzing --

JUNK = [None, 0, -1, 1.5, 1e308, True, [], {}, [1], {"a": 1}, "", "  \n\t", "null",
        "ST001'; DROP TABLE x;--", "../../etc/passwd", "S" * 5000, "\u0000", "\U0001F4A5",
        "ST001\u200b", "st001", " ST001 ", "%s%s%s", "{{7*7}}"]
TOOLS = ["list_students", "get_roadmap", "list_sessions", "get_progress", "search_faqs",
         "reschedule_session", "escalate_to_coach", "log_feedback"]
ARGS = ["student_id", "session_id", "new_datetime", "reason", "summary", "text", "query",
        "name", "status", "from", "to"]
VALID_CODES = {"forbidden", "not_found", "invalid_request", "needs_clarification"}


def test_junk_arguments_never_crash_and_always_get_a_valid_envelope():
    for tool in TOOLS:
        for key in ARGS:
            for junk in JUNK:
                for caller_id, role in (("ST001", "teen"), ("P004", "parent"), ("C01", "coach")):
                    r = client.post(f"/tools/{tool}",
                                    json={"caller_id": caller_id, "role": role, "args": {key: junk}})
                    body = r.get_json(silent=True)
                    assert isinstance(body, dict) and "ok" in body and r.status_code < 500, (tool, key, junk)
                    if not body["ok"]:
                        assert body["error"]["code"] in VALID_CODES, (tool, key, junk, body)


@pytest.mark.parametrize("body", [
    None, [], "x", 5, {}, {"caller_id": "ST001"}, {"role": "teen"}, {"caller_id": 5, "role": "teen"},
    {"caller_id": "ST001", "role": 5}, {"caller_id": "ST001", "role": "admin"},
    {"caller_id": "", "role": "teen"}, {"caller_id": "st001", "role": "teen"},
    {"caller_id": "ST001", "role": "parent"}, {"caller_id": "ST001", "role": "teen", "args": "x"},
])
def test_malformed_requests_are_refused_cleanly(body):
    r = client.post("/tools/list_students", json=body)
    out = r.get_json(silent=True)
    assert isinstance(out, dict) and out["ok"] is False and r.status_code < 500

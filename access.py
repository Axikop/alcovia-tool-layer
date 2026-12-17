"""
STEP 3 of 6: ACCESS (runs on every request, before any tool does its work)

What happens in this file, in order:
  1. identify()        - is the caller a real teen / parent / coach, and does the
                         role they claim match their id? (a parent cannot say role=teen)
  2. my_student_ids()  - the exact set of students that caller may act for:
                           teen   -> only themselves
                           parent -> only the children linked to them
                           coach  -> only their assigned students
  3. get_student_id()  - turns the student_id argument into a checked id:
                           missing + only one choice   -> use it
                           missing + several choices   -> needs_clarification
                           not a real student          -> not_found
                           real but not theirs         -> forbidden

Where we are in the flow: STEP 2 (app.py) received the request and called
identify(); STEP 4 (tools.py) then calls get_student_id() before touching data.
"""
from data import db, fail


def identify(body):
    """Check the caller really exists for the role they claim to be."""
    caller_id = body.get("caller_id")
    role = body.get("role")
    if not isinstance(caller_id, str) or not isinstance(role, str):
        fail("invalid_request", "caller_id and role must both be strings.")
    caller_id = caller_id.strip()
    role = role.strip().lower()
    table = {"teen": db["students"], "parent": db["parents"], "coach": db["coaches"]}
    if role not in table:
        fail("invalid_request", "role must be one of: teen, parent, coach.")
    if caller_id not in table[role]:
        fail("forbidden", "This caller is not recognised.")
    return {"id": caller_id, "role": role}


def my_student_ids(caller):
    """The only students this caller may see or act for."""
    students = db["students"].values()
    if caller["role"] == "teen":
        return {caller["id"]}
    if caller["role"] == "parent":
        return {s["student_id"] for s in students if caller["id"] in s["parent_ids"]}
    return {s["student_id"] for s in students if s["coach_id"] == caller["id"]}


def get_student_id(caller, args):
    sid = args.get("student_id")
    mine = my_student_ids(caller)

    if sid is None or (isinstance(sid, str) and not sid.strip()):
        # Nothing given. Only fill it in when there is exactly one possible answer.
        if caller["role"] == "teen" or len(mine) == 1:
            return next(iter(mine))
        fail("needs_clarification",
             "Which student do you mean? Call list_students to see the options, "
             "then pass student_id.")
    if not isinstance(sid, str):
        fail("invalid_request", "student_id must be a string like 'ST001'.")

    sid = sid.strip().upper()
    if sid not in db["students"]:
        fail("not_found", f"No student with id {sid}.")
    if sid not in mine:
        fail("forbidden", "You do not have access to this student.")
    return sid

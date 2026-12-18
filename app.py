"""
STEPS 2 and 6 of 6: APP (the front door, and the start command)

Run with:  python app.py      (listens on 0.0.0.0:8000, change with the PORT env var)

The files, in the order things happen:
  data.py    STEP 1  loads and cleans the JSON files when the server starts
  app.py     STEP 2  (this file) a request arrives; we check its shape and find the tool
  access.py  STEP 3  who is calling, and which students may they see
  tools.py   STEP 4  the tool runs
  rules.py   STEP 5  the tool asks it what is true / allowed
  app.py     STEP 6  (this file again) wrap whatever came back as {"ok": ...} and reply

What happens in this file, in order:
  1. Start: reset_state() loads the data (STEP 1), then Flask starts listening.
  2. POST /tools/<name>:
       a. unknown tool name?                 -> not_found
       b. body is not a JSON object?         -> invalid_request
       c. identify the caller (STEP 3), run the tool (STEP 4), under one lock
       d. a ToolError anywhere becomes {"ok": false, "error": {code, message}}
  3. GET /tools   lists the tools and their descriptions for the model.
  4. POST /reset  puts the data back and empties the action log.
"""
import os

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from access import identify
from data import ToolError, lock, reset_state
from tools import TOOLS

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # nobody needs to send more than this


# ----------------------------------------------------- STEP 6: the replies 

def ok(data):
    return jsonify({"ok": True, "data": data})


def error(code, message, http_status=200):
    # Tool errors are part of the protocol, so they come back as a normal 200
    # with ok=false. The model reads error.code and error.message.
    return jsonify({"ok": False, "error": {"code": code, "message": message}}), http_status


# ------------------------------------------------------- STEP 2: the routes 

@app.get("/tools")
def list_tools():
    tools = [{"name": name, "description": t["description"],
              "input_schema": t["schema"], "parameters": t["schema"]}
             for name, t in TOOLS.items()]
    return jsonify({"ok": True, "data": {"tools": tools}, "tools": tools})


@app.post("/reset")
def reset():
    reset_state()
    return ok({"reset": True})


@app.post("/tools/<name>")
def call_tool(name):
    tool = TOOLS.get(name)
    if tool is None:
        return error("not_found", f"There is no tool called '{name}'.", 404)

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return error("invalid_request", "The request body must be a JSON object.", 400)
    args = body.get("args", {})
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return error("invalid_request", "args must be a JSON object.", 400)

    try:
        with lock:
            caller = identify(body)              # STEP 3
            return ok(tool["fn"](caller, args))  # STEP 4 (which uses STEP 5)
    except ToolError as e:
        return error(e.code, e.message)


# ------------------------------------------- odd requests get a clean error 

@app.errorhandler(413)
def too_big(_):
    return error("invalid_request", "The request is too large.", 413)


@app.errorhandler(404)
def no_route(_):
    return error("not_found", "No such endpoint.", 404)


@app.errorhandler(405)
def wrong_method(_):
    return error("invalid_request", "That method is not allowed here.", 405)


@app.errorhandler(Exception)
def unexpected(e):
    # Never leak internals. This should not happen; if it does, we want a clean failure.
    if isinstance(e, HTTPException):
        return error("invalid_request", e.description, e.code)
    app.logger.exception("unexpected error")
    return error("invalid_request", "The server could not process this request.", 500)


# ------------------------------------------------------- STEP 1: start up ----

reset_state()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), threaded=True)

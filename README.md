# Alcovia tool layer

The tool layer for Alcovia's AI assistant: eight tools behind a small HTTP service. This README and its starting point :)

## Run it
```
pip install -r requirements.txt && python app.py
```
This starts http://localhost:8000. Set the `PORT` environment variable to use another port.

Run the tests (304) with:
```
python -m pytest -q
```

## Try it
```
curl localhost:8000/tools/list_students -H "Content-Type: application/json" -d '{"caller_id":"P001","role":"parent"}'
```
POST /reset or a restart brings back the original data and empties actions_log.jsonl
## Layout
`data.py` loads and cleans the JSON. `app.py` handles HTTP. `access.py` decides who may see which student. `tools.py` runs the tools. `rules.py` holds the business rules.


## What I found in the data, and what I did
1. Internal notes stay private. S010 contains a prompt injection, and S012 has a private family matter. I don't return these to coaches either. The sample format has no field for them, and S010 shows how notes can contain instructions meant for the model.

2. S006 says "scheduled", but its date was 15 Dec. I use the actual date to decide if a session is upcoming or past. S009 is cancelled, so it doesn't count as upcoming.

3. S007 and S008 are in UTC. I compare the actual times and display them in IST.

4. Some FAQs have conflicting answers (F002/F017, F003/F018). I go with the newest one. F020/F021 are internal, so only coaches can access them.

5. ST002 has conflicting roadmap details. The roadmap says the prototype is done, but log L057 says it's still pending. I return the roadmap with an extra warnings field here, since leaving out the conflict could make a wrong answer look correct.

6. S068 is booked during the winter break. I leave it as it is in the data, but the list_sessions description tells the model to mention that it needs to be checked with the coach.

7. ST015 has no roadmap. I return not_found instead of an empty one.

8. Cleaned while loading: " aarav khanna", st003, DD/MM/YYYY log dates, and duplicate S057.

## Reschedule rules
Refused if the session is past, completed, cancelled or under 12 hours away, or the student is paused. Also refused if the new time is past, in the 30 Dec - 3 Jan break, over 90 days ahead (my own limit), the student's 4th move this calendar month, or clashes with the student's or mentor's other session. The data has no past reschedules, so the limit counts moves since the last reset. The FAQs give no session hours and no minimum notice for the new time, so I check neither. A refusal changes and logs nothing.

## Assumptions
- Unknown student id is `not_found`; someone else's is `forbidden`. This reveals that an id exists, so I am not fully sure about it.
- Missing `student_id`: used if there is only one possible student, otherwise `needs_clarification`.
- `07/12/2026` in the logs is 7 Dec, since `17/12/2026` shows the format. In requests, slash dates and datetimes without a timezone are refused.
- `forbidden` is only about who is asking. A broken rule, including a paused student, is `invalid_request`. Teens, parents and coaches can all reschedule. Tool errors are HTTP 200 with `ok: false`; malformed requests are (400, 404 and so on.

## Testing 
`test_security.py` covers access and privacy. `test_tools.py` covers the data problems above, the rules and their limits.

**Who is tested:** all 33 callers in the data (15 teens, 15 parents, 3 coaches) against all 15 students. The expected access is rebuilt from the raw JSON, not from my own access code.

**Ambiguity:** a parent with two children, two students named Aarav, conflicting FAQs, a roadmap that disagrees with a log, and dates without a timezone.

**Limits and bad input:** each limit is tested just below, on and just above the edge. Junk values are sent to every tool, and 40 simultaneous reschedules must not pass the monthly limit.

**Known gaps:** FAQ search is based on keywords, so just sharing a common word like "session" isn't enough to count as a match. It would rather return nothing than guess, which is why it would rather return nothing than guess, which is why "take a break for exams" finds no answer. It can still get things wrong though for example, "where are sessions held" returns the workshop times. Other gaps: there's no real authentication or rate limiting yet, and repeated escalations can create duplicate tasks.
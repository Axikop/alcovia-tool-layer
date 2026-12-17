# Alcovia tool layer

The tool layer for Alcovia's AI assistant: eight tools behind a small HTTP service. This README and its starting point :)


## What I found in the data, and what I did
- **`S007` is in UTC** (11:30 IST today). I compare real instants and show everything in IST.
- Smaller mess: `" aarav khanna"`, `st003`, `DD/MM/YYYY` dates, and a duplicated `S057`. All are cleaned while loading.

## Assumptions (where the brief was silent)
- An unknown student ID returns not_found, while a student the caller isn't allowed to access returns forbidden. I realize this could reveal whether a student ID exists, but I chose to keep the responses separate because they give the model clearer feedback. I'm still not entirely sure this is the right trade-off.


- Missing `student_id`: a teen or a parent with one child gets that child; a parent with several gets `needs_clarification`.


- `07/12/2026` is read as 7 Dec, because `17/12/2026` proves the format is DD/MM.

# NOTES

## For Mike

Three things were broken, and all three are fixed.

**Same text 2-3 times.** Your form builder waits 2 seconds for an answer. Our AI step took longer, so it sent the lead again, and every resend texted the customer again. 21 customers got extra texts. Now each lead is saved immediately and gets exactly one text.

**The lady with water through her ceiling** (Tue Nov 10, 7:33pm). The AI only read the first 160 characters, and some of its answers were misread as "routine". Now it reads the whole message, and a backup check always catches burst pipes, flooding, sewage and gas. 16 past emergencies were mislabelled, including 2 gas smells. Rosa has the list.

**After-hours.** It used the server's clock, 6 hours ahead of Austin. 47 customers were told "office closed" during the day. Fixed. At night, emergencies now text Rosa.

## For our team

### Issues, ranked by impact on Mike's business

| # | Issue | Cause | Status |
|---|---|---|---|
| 1 | Emergencies tagged routine (16 of 124 unique leads, 2 of them gas smells) | Message cut to 160 characters before the model saw it; the model's `"Emergency"` (capital E) and answers wrapped in ```` ```json ```` fences were treated as invalid and became `routine`; every failure defaulted to `routine`; vague prompt | **Fixed** (`app/llm.py`) |
| 2 | Duplicate texts (21 customers) and lost leads | Duplicate check hashed the whole request body, which changes on every retry (`delivered_at`); processing took longer than the form builder's 2s timeout; SMS sent before the lead was saved; a lead with no email failed the `NOT NULL` insert after the text was sent, returned 500, was retried 3 times and never saved | **Fixed** (`app/leads.py`, `app/main.py`) |
| 3 | After-hours wrong | `datetime.now()` on a UTC server compared with 8-18, so "business hours" were really 2am-noon in Austin. 47 customers told "closed" during business hours, 5 told "we'll reach out shortly" at night. Reply always said "tomorrow", wrong on Friday night and Saturday. Nobody was alerted to night emergencies | **Fixed** (`app/hours.py`); night alert added (Subtask B) |
| 4 | Unsigned webhooks accepted | `verify_signature` returns True when the signature header is missing, so anyone can create leads and make us text any number (spam, SMS bill). A real-looking secret is the default in `config.py` | Flagged. Needs a decision: are unsigned dashboard tests still needed? Rotate the secret |
| 5 | `/leads` has no login | Customer names, phones and addresses are readable by anyone who can reach port 8000 | Flagged. Put it behind basic auth or a VPN |
| 6 | Production code isn't in the repo | `sms.py` raises `NotImplementedError` for Twilio, "configured on the production server only" | Flagged. Get the real sending code into the repo before deploying |
| 7 | Crash after answering the webhook | If the server dies between saving a lead and texting, the lead stays `pending` with no text | Flagged. A small job that retries `pending` leads |
| 8 | Model writes customer texts unchecked | It could promise times or prices | Reduced (prompt forbids it). Fixed templates would be safer |
| 9 | Phone numbers not normalized | `(512) 555-0190` passed to SMS as typed | **Fixed** (normalized to +1...) |
| 10 | Small things | Non-constant-time signature compare; times on `/leads` shown in UTC; no holiday calendar | Listed |

### What I did to the live data

`scripts/migrate_db.py` (with `--dry-run`). Run on a copy: `Copy-Item data\prod_snapshot.db data\working.db; python scripts\migrate_db.py data\working.db`. I did not modify `data/prod_snapshot.db` itself.

1. Full backup next to the database before any change.
2. All changes in one transaction; it checks that no lead was lost and no message changed, otherwise it rolls back (tested).
3. **Duplicates:** 26 retry rows marked `duplicate_of` the original, **not deleted**. Matched on `submission_id`; for 45 older rows without one, same phone + message within 2 minutes (7 duplicates found that way). Hidden from `/leads` (`?include_duplicates=true` shows them).
4. **after_hours** recomputed in Austin time: 64 rows.
5. **Urgency:** 16 unique leads raised to `emergency` and flagged `needs_review`. Urgency is never lowered. 5 of them were after hours (#62, #85, #91, #116, #150) and 2 were gas smells (#9, #150): Rosa should confirm those customers were looked after. The script prints the list.
6. Every old value is recorded in a `lead_changes` table, so any change can be reversed.
7. Running it a second time does nothing. Result: still 150 leads, 124 unique.

Not changed: old leads the classifier put too low but that aren't emergencies (e.g. "No hot water this morning" stored as `routine`). Re-running them through a real model is a next step.

### Subtask B

See `SPEC.md`. Built: night emergency alert to Rosa (`ALERT_PHONE`), at most once per lead, and the customer is only told "we've passed it to our on-call team" if the alert really went out. Tests in `tests/test_alerts.py` cover the dripping faucet and Danny's hose bib never alerting, retries, failures, weekends and Spanish.

**Classifier test** (`eval/classifier_cases.json`, `scripts/eval_classifier.py`): 20 cases (8 emergency, 5 soon, 7 routine), most deliberately tricky: past tense, Spanish, downplayed, "EMERGENCY!!!" for a quote, "pouring rain", "flood zone", Danny's hose bib.

| Model | Pipeline (model + safety net) | Model alone | Missed emergencies | False emergencies |
|---|---|---|---|---|
| Mock (no real model) | **15/20** | 11/20 | 0 | 3 |

**This was run in mock mode only**: I didn't install Ollama on my machine. The mock is a keyword matcher, so the 5 failures are its own keyword mistakes ("ceiling" stain, burst pipe "last winter", "flood zone" → emergency). The safety net itself added 4 correct emergencies and 0 false ones. Next: run the same script on `llama3.2` (`LLM_MODE=openai_compat`). Caveat: I wrote the safety-net rules and the test cases at the same time, so the pipeline number is optimistic.

### What I'd do next

1. Run the classifier test on a real model; then a hold-out test on real leads labelled by Rosa, tracking the missed-emergency rate.
2. Require webhook signatures, rotate the secret, add a login to `/leads`.
3. Retry leads stuck in `pending`; alert someone when a lead is flagged `needs_review`.
4. Alert acknowledgement and escalation (Rosa replies OK; if not within 15 minutes, text the next person), plus overnight cover once Mike and Rosa decide.
5. Monday summary as specified in `SPEC.md` (add `job_type` to the classifier first).

### Assumptions and questions

Questions for Mike and Rosa and the assumptions I used are in `SPEC.md` sections 4 and 5. I didn't email AgileMorph; I wrote assumptions down instead.

### How I worked

I used Claude as my AI coding assistant. I built the fixes one at a time, running the tests and committing after each step, as the commit history shows.
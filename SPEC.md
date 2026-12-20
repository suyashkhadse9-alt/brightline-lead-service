# SPEC: Night emergency alert and Monday lead summary

## 1. Mike's request vs Rosa's email: decision

**Night alerts go to Rosa, not straight to a tech. We tell Mike, and changing the recipient is a config value (`ALERT_PHONE`), not a code change.**

Why:
- Mike and Rosa want the same outcome: real emergencies handled fast, nobody woken for a drippy faucet. They only differ on who gets the first text.
- The classifier will sometimes be wrong. If a false alarm reaches Rosa, it costs her one look at a text she offered to read. If it reaches a tech, it wakes someone up, and Danny nearly quit over exactly that.
- Rosa runs dispatch and knows who is on call, so "whoever's on call gets told right away" still happens, with one person checking first.
- Mike owns the business and hasn't seen Rosa's email, so we don't overrule him quietly. We send **one short message to both of them** explaining what we built, why, and the one thing they need to decide together.

**The open risk:** Rosa is up until about midnight. A burst pipe at 3am could sit until she wakes. Until Mike and Rosa decide who covers midnight to 8am, alerts still go to Rosa's number, and we flag this as the first question.

## 2. Night emergency alert (built)

- **When:** a new lead whose final urgency is `emergency` and that arrived outside business hours (Mon-Fri 8am-6pm, Austin time). Evenings, nights and weekends all count.
- **What counts as an emergency:** the model's answer, plus a strict keyword safety net (burst pipe, water through a ceiling or wall, flooding, sewage backing up, gas smell, sump pump failing in rain, no water at all; English and Spanish). The net can only raise urgency. Tests make sure a dripping faucet, a running toilet or a leaky hose bib never trigger it.
- **To:** `ALERT_PHONE` (Rosa). If it isn't set, no alert is sent and the lead is flagged `needs_review`.
- **Once per lead:** the alert is claimed in the database before sending, so form-builder retries and repeated processing never send a second one.
- **Alert text** (plain SMS, at most 2 segments): `URGENT Brightline lead #151 (Tue 9:42 PM): Linda Morales, 2214 Elm St. "water coming through the ceiling..." Call +15125550142`
- **Customer text:** "we've passed your message to our on-call team, someone will call you as soon as possible", plus one safety line (turn off the main water valve; for gas, leave the house and call 911). **This is only sent if the alert actually went out.** Otherwise the customer gets the normal after-hours text, so we never promise a call nobody knows about.
- **If sending fails:** recorded as `failed` and flagged `needs_review`, so it shows up for Rosa in the morning.
- **Not built yet:** Rosa replying "OK" to acknowledge, with escalation if nobody answers in 15 minutes (needs inbound SMS). An on-call rota.

## 3. Monday summary email (spec only, not built)

- **When:** every Monday at 7am Austin time, covering the previous Monday to Sunday.
- **To:** Mike (Rosa too if he agrees).
- **Contents:** number of leads (retry duplicates excluded) and change from last week; split by urgency; split by business hours vs after hours; split by job type (water heater, leak, drain/sewer, toilet, fixture, gas, install/quote, other); night alerts sent and any that failed; leads still flagged `needs_review`.
- **How:** a small scheduled script, separate from the web service, sending through a transactional email provider. It records each week it has sent, so it never sends twice, and sends a short "no leads this week" email instead of nothing.
- **Needs first:** a `job_type` field from the classifier, since "what kind" most likely means type of job.

## 4. Questions for Mike and Rosa

1. Do you both agree to Rosa-first? Who covers midnight to 8am?
2. Rosa's mobile number. The on-call techs' numbers and rota.
3. Is "night" all after-hours time including weekends, or something narrower like 9pm-7am? What about holidays?
4. If Rosa doesn't respond within 15 minutes, should we escalate? To whom?
5. Can we promise customers a call-back time? Is there a 24/7 number to put in the text?
6. Do you handle gas, or should gas leads only be told to leave and call 911 / the gas company?
7. Summary: which email address? Does "what kind" mean type of job or urgency?

## 5. Assumptions until we hear back

- "Night" = any time outside Mon-Fri 8am-6pm Austin time. No holiday calendar.
- Alerts go to Rosa at all hours.
- Only `emergency` triggers an alert, never `soon`.
- No specific call-back time is promised to customers.
- The summary groups by job type and also shows urgency.
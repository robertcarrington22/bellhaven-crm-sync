# Bellhaven website → CRM sync

A daily job that keeps the CRM in line with Bellhaven Senior Living's public website. It scrapes every location, matches each one to its CRM account, and turns every difference into a proposal with evidence. A person approves or rejects each proposal in a local review app. **Nothing writes to the CRM without approval.**

Built for Clipboard's Sales Operations Analyst take-home.

- **Writeup** (matching approach, AI use, what's next): [`submission/README.md`](submission/README.md)
- **Demo script:** [`submission/DEMO.md`](submission/DEMO.md)
- **Decision, QA and agent logs:** [`logs/`](logs/)

## How it fits together

```
 daily (cron / Actions)                          a person, in the browser
 ───────────────────────                         ────────────────────────
 scrape.py ──► website locations (35)
                    │
 crm.py ────► accounts + contacts (read only)
                    │
 match.py ───► proposals (pure functions,  ──►  state.py  ──►  app.py review queue
               no network, no DB)               SQLite:          │ Approve      │ Reject
                                                proposals,       ▼              ▼
                                                decisions,     apply.py      never proposed
                                                audit log      re-checks,    again
                                                                then writes
                                                                via crm.py
```

| File | Job |
|---|---|
| `bellhaven/config.py` | Every setting in one place: thresholds, SOP trigger, care-type map, survivor overrides |
| `bellhaven/scrape.py` | Walks the directory's Next links plus the home and about pages, then parses each location page |
| `bellhaven/crm.py` | Thin API client. Pages through reads; refuses to send fields the API doesn't allow to change |
| `bellhaven/match.py` | The classification. Address-first matching, duplicates, the change-of-ownership SOP, accounts gone from the site |
| `bellhaven/state.py` | SQLite. Fingerprinted proposals, so re-runs never re-propose a decided item |
| `bellhaven/pipeline.py` | The daily run. Read-only. Refuses to propose if the website or CRM came back incomplete |
| `bellhaven/apply.py` | Runs one approved proposal: stale check, SOP re-check, no double create, resumable |
| `bellhaven/app.py` | Flask review app on 127.0.0.1:5050 |
| `bellhaven/verify.py` | Read-only end-state check against the live CRM |
| `tests/test_bellhaven.py` | 20 offline tests against a fake CRM |
| `.github/workflows/daily-sync.yml`, `schedule/crontab.txt` | Daily schedule (written, not deployed) |

## Run it

```
pip install -r requirements.txt
cp .env.example .env              # add the CRM token
python tests/test_bellhaven.py    # offline, no token needed
python -m bellhaven.pipeline      # propose (never writes)
python -m bellhaven.app           # review at http://127.0.0.1:5050
python -m bellhaven.verify        # check the end state
```

## Design choices and trade-offs

- **Propose, then approve.** Each proposal holds the exact API calls approval will make, plus the values it expects to find. The tool is wrong some of the time, and a reviewer can see exactly what will change before anything writes. The cost is one click per change. The next step is batch approval for routine kinds, once the review history earns it.
- **Deterministic matching, no LLM in the pipeline.** Every decision traces to a rule and a number on the card, and the same input always gives the same output.
- **SQLite for state.** One file, nothing to host. The catch is that the scheduled job and the review app must share that file. `schedule/crontab.txt` runs the job next to the app. The Actions workflow keeps its own copy and says so; hosting it for real means moving state to a shared database.
- **Idempotency by fingerprint.** A proposal's id hashes what it changes (kind, target, values). Wording and evidence are left out, so tomorrow's run recognizes yesterday's decision.
- **Failure handling.**
  - Before each write, the app re-reads the account or contact and refuses if it changed since the proposal.
  - Progress is saved after each API call, so a failure halfway through resumes and never creates an account twice.
  - Approvals run one at a time.
  - Every write is logged with what was sent and what came back.
  - Each run saves a full CRM snapshot.

### What I'd revisit as it grows
- Shared state store and alerting (counts of new proposals, failed or refused runs).
- At thousands of accounts, block candidates by zip before scoring. Today every location is scored against every account, which is fine at 121 accounts.
- More outside sources (state licensing, CMS facility data) to settle closures without a person.

# Decisions log

Registered at: ~4:53pm ET Dec 14, 2026 (inferred from sandbox `updated_at`; Robert to confirm)
Deadline (registered + 48h): ~4:53pm ET Dec 16, 2026   Submitted at: ____________

## Deliverables (from the brief)
- [x] Scraper: every Bellhaven location (name, address, city, state, zip, care offerings) — `bellhaven/scrape.py`
- [x] Matching + classification against the CRM — `bellhaven/match.py`
- [x] Local review app, approve/reject, writes only on approve — `bellhaven/app.py`, `bellhaven/apply.py`
- [x] Daily schedule, safe re-runs — `.github/workflows/daily-sync.yml`, `schedule/crontab.txt`, `bellhaven/state.py`
- [ ] Robert reviews and approves in the app (not done by Claude)
- [ ] `python -m bellhaven.verify` passes after approvals
- [ ] 2-minute demo recorded

## Assumptions and decisions
| # | Ambiguity | What I chose | Why | What would change my mind |
|---|---|---|---|---|
| 1 | Is the directory the full list? | No. Also crawl home + about pages for `/communities/<slug>` links | Home says 35, directory says 34; Findlay is linked only from home | — |
| 2 | Primary match key | Street address (+zip or city/state); name only rescues a PO Box or blank street | Names change on acquisition, buildings don't. Name-only matching produced 2 false positives (Union Square, Maplewood) | — |
| 3 | SOP "revenue history" and "AR > 0" | Both must be strictly > 0 to protect the old account | Brief: "revenue history AND outstanding AR greater than zero" | Billing defines revenue history differently |
| 4 | Sandusky: under Bellhaven, gone from site, Millstone account at same address, rev 130000 / AR 5200 | CHOW link: set only `chow_current_account` on the old account, pointing at the existing Millstone account. No new account | SOP says leave the old account exactly as is and point to the current owner's account. Creating a 2nd Millstone account would be a duplicate | Millstone account is not actually the same facility |
| 5 | Alliance, Coldwater: under Bellhaven, not on site, rev 0, nothing else at the address | Status → Needs Review + dated note. Parent unchanged | No evidence of a sale or closure (no hidden page, no contacts, no revenue). The website already proved incomplete (directory omitted Findlay), so absence isn't proof of closure | Ops confirms closure → set `NOT_ON_SITE_STATUS = "Inactive"` |
| 6 | Duplicate survivor | revenue > 0, then already under Bellhaven, then admin is a contact, then phone matches, then name similarity, contact count, street similarity, Active, lowest id | Keeps the account billing and reps already use | — |
| 7 | Kettering: 3 accounts at 3313 Wilmington Pike, none under Bellhaven, rev 0, no contacts | Rule picks Kettering Care Centre (highest name similarity); others marked duplicate; survivor renamed + re-parented | Business reason too: Bellhaven bought all of Harborview (2025) but only "select communities" from Cedar Trail, so the Harborview account is Bellhaven's own lineage | Evidence for another copy → `SURVIVOR_OVERRIDES` |
| 8 | Losing duplicate has contacts | Move contacts to survivor in the same approval | Inactive account with live contacts hides people from reps | — |
| 9 | Cosmetic name differences ("Healthcare Centre" vs "Health Care Center") | Not proposed. Flag `SYNC_COSMETIC_NAMES` in config | Keeps the review queue to real changes | Team wants exact website spelling |
| 10 | Phone mismatches | Evidence only, never proposed | Many differ; brief scopes name/address/care; website phone may be a call center | — |
| 11 | A rejected proposal | Never re-proposed (fingerprint); a Reopen button undoes a mistaken reject | Brief: re-runs must not re-propose decided items | — |
| 12 | CRM changed between proposal and approval | Refuse the write (stale check) and re-check SOP on re-parents | Reviewer approved a change to the state they saw | — |

## Noticed (not asked for)
| What | Evidence (count + example) | Why it matters | Action |
|---|---|---|---|
| Directory hides a community | Directory 34, home 35; Bellhaven Meadows of Findlay only on home | Scraping only the directory misses it | Crawl seed pages too; warn on count mismatch |
| Same-name traps | "Amberly Manor" under Juniper in Colorado Springs; "Union Square Senior Living" in New Albany at a different street | Name matching would wrongly re-parent another operator's account | Address-first matching; near misses shown in the app |
| Acquired-group residue | 7 duplicate accounts from Harborview / Cedar Trail at Bellhaven addresses | Reps may work the wrong account; revenue splits | Marked duplicate, contacts moved |
| Fields the API accepts | 422 messages list mutable fields; bad status and missing parent_id rejected server-side | Learned the write contract without creating junk | Client refuses non-mutable fields too |

## Cut for time
- Contact sync (administrator on site vs contacts in CRM) — shown as evidence only.
- Email/Slack alert when the daily run finds new proposals.

## Added Dec 14 (review of the SOP edge)
| # | Ambiguity | What I chose | Why | What would change my mind |
|---|---|---|---|---|
| 13 | Negative AR or revenue (a customer credit) on an account that must move | Follow the SOP literally (not > 0 → move directly), drop confidence to medium, and flag on the card: confirm with billing that no refund is pending | The SOP's test is "> 0"; a credit isn't outstanding AR. But a refund still runs through the old account, so a human should look. None in the current CRM (AR range 0–12,400) | Billing says credits also need the old account → add `or ar < 0` to `sop_protected` |

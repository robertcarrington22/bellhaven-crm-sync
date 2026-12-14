# QA log

## Raw row counts (everything reconciles to these)
| Source | Rows |
|---|---|
| Website locations scraped | 35 (directory says 34; home says 35) |
| CRM accounts (before) | 121: 112 Active, 9 Inactive, 0 Needs Review |
| CRM children of Bellhaven parent (before) | 29 |
| CRM contacts | 67 |

## Classification (run #1, Dec 14)
| Result | Count |
|---|---|
| Match, no change | 16 |
| Proposals | 27: 4 create, 2 CHOW+create, 1 CHOW link, 4 re-parent, 5 rename, 2 address fix, 7 duplicate, 2 needs review |

## Expected end state if all 27 are approved
| Measure | Before | After | Derivation |
|---|---|---|---|
| Accounts | 121 | 127 | +4 creates +2 CHOW creates |
| Inactive | 9 | 16 | +7 duplicates |
| Needs Review | 0 | 2 | Alliance, Coldwater |
| Active | 112 | 109 | 112 + 6 − 7 − 2 |
| Children of Bellhaven | 29 | 39 | +6 new +4 re-parented |
| Active, not retired children | 29 | 35 | 39 − Sandusky (CHOW) − Owosso dup − Alliance − Coldwater = 35 = website count |
Second derivation: `python -m bellhaven.verify` matches each of the 35 locations to exactly one live account under Bellhaven and must report 0 problems.

## Changes applied
Every write is in the `audit` table (`state/pipeline.db`) and the app's Write log page, with the request sent and the response.
Undo: `state/snapshots/crm_*.json` holds the full CRM before each run; each note records old values.

## Verification
- Second run changes nothing: run #2 found the same 27, 0 new. ✔
- Offline tests: `python tests/test_bellhaven.py`, 20 passing. ✔
- Baseline `verify` before approvals: 19 problems, each maps to a pending proposal. ✔
- After approvals: `verify` → ____ (Robert to run)

# Demo script (~2 minutes) and live-change prep

## Before recording
1. `python -m bellhaven.app` and open http://127.0.0.1:5050. It should show 27 pending.
2. Approve 25 cards yourself, reading each one. Leave two pending:
   - **Tiffin** "Change of ownership" (the approve)
   - **Coldwater** "Flag for review" (the reject, reopened afterwards)
3. Click **Run pipeline now**. It should show 0 new. If a card shows "stale", the CRM changed. Re-run, and it comes back as pending.
4. Open the CRM browser for Tiffin in a second tab. The link is on the card. Note that `chow_current_account` is blank.
5. Start the recorder (Loom works). Share it as "anyone with the link can view".

## After recording
1. Reopen Coldwater and approve it.
2. Run `python -m bellhaven.verify`. It should show 0 problems.
3. Paste the video link and the repo link into the form.

## Recording
| Time | Show | Say |
|---|---|---|
| 0:00 | App header | "35 communities on the website, 121 CRM accounts. 16 matched clean, and 27 changes are waiting for review. Nothing writes until I click approve." |
| 0:15 | **Tiffin CHOW card**: SOP box | "Tiffin is under Cedar Trail with 84,000 revenue and 12,400 open AR, so the SOP says I don't touch the old account. Approving creates a new one under Bellhaven and links it." Open "Exact API calls". |
| 0:40 | Click **Approve & write** | Point at the flash with the new account id. |
| 0:50 | CRM browser tab, refresh Tiffin | "The old account is unchanged except chow_current_account, which now points at the new one." Click through to the new account. |
| 1:10 | A **reject**: Kettering survivor duplicate, or any card | "If I disagree, I reject, and the daily run never proposes it again." Click Reject, then Reopen so the final CRM stays correct. |
| 1:30 | Click **Run pipeline now** | "This is what runs daily. 0 new. Decided items aren't re-proposed." |
| 1:45 | Terminal: `python -m bellhaven.verify` | "Every website community maps to exactly one active account under Bellhaven, with 0 problems." |

## Live-change seams (walkthrough)
All in `bellhaven/config.py` unless noted:
- `ADDRESS_MATCH` / `NAME_MATCH`: match thresholds.
- `CHOW_MIN_REVENUE` / `CHOW_MIN_AR`: the SOP trigger. For example, protect only when AR > 1000.
- `SYNC_COSMETIC_NAMES`: also push exact website spelling.
- `CARE_MAP`: website offering → CRM care_type.
- `SURVIVOR_OVERRIDES`: pick a duplicate survivor by hand. Example: `{"bellhaven-of-kettering": "0016KTS1UAWBRXS09J"}`. Re-run, and the old Kettering proposals become "superseded" while 4 new ones appear. A bad id is ignored with a warning.
- `NOT_ON_SITE_STATUS`: `"Needs Review"` (default) or `"Inactive"` for Alliance and Coldwater. Re-run, and the two cards change from "Flag for review" to "Inactivate".
- Decide both before approving the affected cards. Once Kettering's duplicates are retired, those accounts are no longer candidates, and the override is ignored.
- Survivor rule: `Matcher.survivor_key` in `match.py`, one tuple, in priority order.
- New proposal type: add a method on `Matcher` and return `self._p(...)` with ops. The app renders it with no other change.

Likely questions:
- *Why not match on name?* Union Square and Maplewood: same name and city, different building.
- *What if approval fails halfway?* Progress is saved after each op, so a retry resumes from the failed op.
- *What if someone edits the CRM before I approve?* The stale check refuses the write and tells you to re-run.

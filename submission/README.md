# Writeup: Bellhaven website → CRM sync

Robert Carrington · Sales Operations Analyst take-home · Clipboard

## The answer
The website lists 35 Bellhaven communities. The CRM had 16 of them right. The other 19 needed 27 changes. The pipeline proposed them and I approved them one by one in the review app. Now every website community maps to exactly one active account under Bellhaven, and `python -m bellhaven.verify` checks that against the live CRM.

| Case | Count | Examples |
|---|---|---|
| Confident match, no change | 16 | Altoona, Akron, Wooster |
| New account (not in CRM) | 4 | Amberly Manor, Bellhaven at Union Square, Batavia, Carlisle |
| Wrong parent, re-parent directly (SOP allows) | 4 | Lima (AR 0), Findlay (AR 0), Zanesville (rev 0), Kettering (rev 0) |
| Wrong parent, SOP-protected: new account + `chow_current_account` link | 2 | Marietta (rev 51,250 / AR 3,800), Tiffin (rev 84,000 / AR 12,400) |
| Outdated name | 5 | Riverbend Manor Care Center → Bellhaven of Chagrin Falls |
| Wrong address | 2 | Ashtabula (PO Box → street), Portsmouth (zip 45626 → 45662) |
| Duplicate, retired to a survivor | 7 | Monroe ×2, Kettering ×2, Owosso, Port Clinton, Erie |
| Under Bellhaven, gone from site, sold (CHOW link to the buyer's account) | 1 | Sandusky → Millstone Care of Sandusky |
| Under Bellhaven, gone from site, no evidence why → Needs Review | 2 | Alliance, Coldwater |

## 1. Matching approach

**Address first, name second.** A building doesn't move, but its name changes when it's bought. A location matches an account when:
- the house number is the same,
- the street is at least 90% similar after normalizing ("Northwest Avenue" = "NW Ave"), and
- the zip matches, or the city and state do.

A name only rescues an account whose street is blank or a PO Box (Ashtabula). Even then it compares only the distinctive part of the name ("ashtabula", not "Bellhaven of"). The data had two traps a name match falls into:
- "Union Square Senior Living", a different building in the same town.
- "Amberly Manor", which belongs to another operator in Colorado.

**Likely match.** The distinctive name matches and the street matches, but the house number differs (3165 vs 3156). That's probably a typo. It's never an automatic match: the card asks me to confirm. If I reject it, the next run proposes a new account instead.

**Duplicates.** When several accounts match one location, one survives. The rule, in order:
1. has revenue
2. already under Bellhaven
3. the website's administrator is one of its contacts
4. phone matches the website
5. name similarity
6. contact count
7. lowest id

The brief allows no merge and no delete. So each loser gets `duplicate_of_account` set to the survivor and status Inactive, and its contacts move to the survivor. A config setting, `SURVIVOR_OVERRIDES`, overrules the rule for one location.

**The SOP.** Re-parent only when revenue or outstanding AR is 0. If both are > 0, I leave the old account exactly as it is, create a new account under Bellhaven, and set `chow_current_account` on the old one. The SOP is re-checked right before the write. A negative AR is literally not > 0, so it moves directly, but the card is flagged: a credit may still be owed to the customer. The live data has none.

**Accounts gone from the website.**
- Another account at the same address (same zip, same house number) means the building changed hands. With revenue and AR > 0 (Sandusky), I set the CHOW link to that existing account. Creating a second account there would have made a new duplicate.
- With no such account (Alliance, Coldwater), nothing in the data says closed, sold, or just missing from the site. The site has already proved incomplete: the directory leaves Findlay out. So these get Needs Review with a dated note, not a guess.

**Phones and cosmetic name differences** ("Centre" vs "Center") are shown as evidence but never proposed. Many phones differ in a way that looks random, so they're too weak to act on.

**Safety. Nothing writes without my click.**
- Before every write, the app re-reads the account or contact. If anything changed since the proposal, it refuses.
- If approval fails halfway (the account is created but the link isn't), a retry finishes the link and doesn't create a second account.
- Notes keep the old values and the date.
- Every run saves a CRM snapshot, and every write goes to a log.

**Daily, and safe to re-run.** Each proposal is keyed by a fingerprint of what it would change. Decided items are never proposed again. Approved fixes drop out because the CRM now matches. A second run on the same data finds 0 new. If the website half-loads, the run proposes nothing: it compares the count it found with the count the site states. Otherwise every missed community would look "gone from the site".

## 2. How I used AI tools
I used Claude Code to explore, build, test and review. No LLM runs inside the pipeline: matching is plain, deterministic code that I can explain line by line.

How I directed it:
- **Hand answer key first.** Before any matching code existed, I had it classify all 35 locations by hand from the raw site and CRM. The code had to reproduce that list exactly.
- **Learn the API without creating junk.** The API spec doesn't list the editable fields. Claude sent only requests the server had to reject; the 422 errors listed the fields. The account was re-read afterwards: unchanged.
- **Every bug becomes a test first.** There are 20 offline tests against a fake CRM.

What checking its work caught before any write (the full record is in `logs/AGENT-LOG.md`):
1. A normalizer bug ("Northwest" ≠ "NW") misclassified Chesterton and Toledo.
2. Name matching let "Bellhaven" dominate, so "Bellhaven of X" matched every "Bellhaven of Y" in the same city.
3. Two name-only false matches, Union Square and Maplewood, would have created bad links.
4. A mistyped house number would have created a duplicate instead of a fix. Now it's a likely match.
5. Duplicates of an SOP-protected account would have pointed at the account being retired.
6. A final audit (code review, system design, debug) found and fixed six more issues:
   - The app didn't escape scraped website text.
   - A double-click on Approve could create twice.
   - A card that went stale could never be approved again.
   - A missing placeholder id would have sent a blank value.
   - A half-loaded website would have produced 21 to 29 false "gone from site" proposals.
   - The hosted schedule keeps its own state copy. This one is documented, not fixed.

Time spent: ____ (actual, mine to fill in).

## 3. What I'd build next
1. **Guards at entry, not just a nightly sweep.** The drift comes from acquisitions bringing in old accounts (the 7 duplicates and 6 wrong parents), renames that never reached the CRM, and typos. Two cheap guards would stop most of it:
   - a street + zip duplicate check when an account is created
   - a required "acquired from" step that runs this SOP whenever a facility changes parent
2. **Shared state for the hosted schedule.** Decisions live in a local SQLite file. To run hosted for real, that file moves to a small hosted database, so the scheduled job and the review app see the same decisions.
3. **Alerts.** A daily message with the count of new proposals and a link to the queue, plus an alert when a run refuses to propose because the website came back short.
4. **More sources than one website.** State licensing and CMS facility lists give an outside check on closures and sales. That would settle cases like Alliance and Coldwater without a person.
5. **Batch approval for high-confidence routine cases** (address fixes, renames), only after a few weeks of review history show zero rejections in that class.

## Run it
```
python -m bellhaven.pipeline     # scrape + read CRM + store proposals. Never writes to the CRM.
python -m bellhaven.app          # review app at http://127.0.0.1:5050. Approve = write. Reject = never again.
python -m bellhaven.verify       # read-only end-state check
python tests/test_bellhaven.py   # 20 offline tests against a fake CRM
```

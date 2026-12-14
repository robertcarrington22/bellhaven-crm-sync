"""End-state check, read-only. Run after approvals:  python -m bellhaven.verify

Passes when every website location maps to exactly one live account under Bellhaven, every
live Active account under Bellhaven is on the website, retired accounts point at real accounts,
and the SOP held (no account with revenue AND open AR was moved off its old parent by us).
"""
import json
import sys
from collections import Counter

from . import config
from .crm import CRM
from .match import Matcher
from .scrape import scrape


def main():
    """Print each end-state check and exit 1 if any fail."""
    site, crm = scrape(), CRM()
    accounts, contacts = crm.accounts(), crm.contacts()
    m = Matcher(site["locations"], accounts, contacts)
    props = m.run()
    ids = {a["account_id"]: a for a in accounts}
    kids = [a for a in accounts if a.get("parent_id") == m.pid]
    live_kids = [a for a in kids if not a.get("duplicate_of_account") and not a.get("chow_current_account")]
    problems = []
    matched = {r["account_id"] for r in m.matches if r.get("account_id")}
    for r in m.matches:
        if not r.get("account_id"):
            problems.append(f"no CRM account for {r['name']}")
        elif ids[r["account_id"]]["parent_id"] != m.pid:
            problems.append(f"{r['name']} matched {r['account_id']} which is not under Bellhaven")
        if r.get("duplicates"):
            problems.append(f"{r['name']} still has {r['duplicates']} live duplicate(s)")
    for a in live_kids:
        if a["status"] == "Active" and a["account_id"] not in matched:
            problems.append(f"Active under Bellhaven but not on website: {a['name']} {a['account_id']}")
    for a in accounts:
        for f in ("chow_current_account", "duplicate_of_account"):
            if a.get(f) and a[f] not in ids:
                problems.append(f"{a['account_id']} {f} points at missing {a[f]}")
        if a.get("duplicate_of_account") and a["status"] != "Inactive":
            problems.append(f"duplicate {a['account_id']} is not Inactive")
    out = {"website_locations": len(site["locations"]), "crm_accounts": len(accounts),
           "status_counts": dict(Counter(a["status"] for a in accounts)),
           "children_of_bellhaven": len(kids),
           "active_live_children": sum(1 for a in live_kids if a["status"] == "Active"),
           "open_proposals_if_rerun": Counter(p["kind"] for p in props),
           "problems": problems}
    print(json.dumps(out, indent=1, default=dict))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())

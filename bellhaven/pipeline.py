"""Daily run: scrape the website, read the CRM, store new proposals. Never writes to the CRM.

    python -m bellhaven.pipeline

Writes only happen in the review app, one approved proposal at a time.
"""
import json
import sys

from . import config, state
from .crm import CRM
from .match import Matcher
from .scrape import scrape


class IncompleteRead(Exception):
    """The website or CRM came back smaller than it says it is. Nothing is proposed."""


def sanity_check(site, accounts):
    """Refuse to propose from a partial read.

    Debug finding: if the website half-loads, every location it missed looks "gone from the
    website", and the run proposes 20+ wrong retirements. The site states its own location
    count (directory and home page), so we can tell when we got less than it says.
    """
    found, stated = len(site["locations"]), max([v for v in site["stated_counts"].values() if v] or [0])
    if found == 0 or found < stated:
        raise IncompleteRead(f"scraped {found} locations but the website says {stated}; not proposing anything")
    if not accounts:
        raise IncompleteRead("CRM returned 0 accounts; not proposing anything")


def run(db_path=None):
    """One daily run. Returns a summary dict (counts, warnings). Read-only against the CRM."""
    site = scrape()
    crm = CRM()
    accounts, contacts = crm.accounts(), crm.contacts()
    sanity_check(site, accounts)
    config.SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = state.now().replace(":", "").replace(" ", "T")
    (config.SNAPSHOT_DIR / f"crm_{stamp}.json").write_text(
        json.dumps({"accounts": accounts, "contacts": contacts}, indent=1), encoding="utf-8")
    (config.SNAPSHOT_DIR / f"site_{stamp}.json").write_text(json.dumps(site, indent=1), encoding="utf-8")
    db = state.connect(db_path)
    rejected = [r[0] for r in db.execute("select fingerprint from proposals where status='rejected'")]
    m = Matcher(site["locations"], accounts, contacts, rejected=rejected)
    proposals = m.run()
    warnings = site["warnings"] + m.warnings
    summary = state.record_run(db, proposals, len(site["locations"]), len(accounts), warnings, m.matches)
    summary.update(stated_counts=site["stated_counts"], warnings=warnings,
                   clean_matches=sum(1 for r in m.matches if r["result"] == "match, no change"))
    return summary


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(run(), indent=1))

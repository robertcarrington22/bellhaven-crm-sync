"""Offline tests: matcher cases, SOP branches, idempotent re-runs, and the write path.

    python -m pytest tests -q      (or: python tests/test_bellhaven.py)

A FakeCRM stands in for the API, so nothing here touches the real sandbox.
"""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bellhaven import state
from bellhaven.apply import execute, Stale
from bellhaven.match import Matcher, norm_name, norm_street

PID = "P_BELL"


def acct(i, name, street, city="Dayton", st="OH", zip_="45402", parent=PID, rev=0, ar=0, status="Active", care="Assisted Living"):
    return {"account_id": i, "name": name, "parent_id": parent, "parent_name": parent, "billing_street": street,
            "billing_city": city, "billing_state": st, "billing_zip": zip_, "care_type": care, "status": status,
            "phone": "", "lifetime_revenue": rev, "outstanding_ar": ar, "chow_current_account": "",
            "duplicate_of_account": "", "note": ""}


def loc(slug, name, street, city="Dayton", st="OH", zip_="45402", care=("Assisted Living",)):
    return {"slug": slug, "url": f"https://x/communities/{slug}", "name": name, "street": street, "city": city,
            "state": st, "zip": zip_, "care_offerings": list(care), "administrator": "", "phone": "",
            "notices": [], "found_on": ["directory"]}


def base_accounts():
    return [acct(PID, "Bellhaven Senior Living (Parent Account)", "1 HQ", parent=""),
            acct("P_OTHER", "Other Group (Parent Account)", "2 HQ", parent=""),
            acct("A1", "Bellhaven of Alpha", "100 Main Street"),                                  # clean
            acct("A2", "Old Name Manor", "200 Oak Ave"),                                          # rename
            acct("A3", "Bellhaven of Gamma", "300 Elm Rd", parent="P_OTHER", rev=0, ar=0),        # reparent
            acct("A4", "Bellhaven of Delta", "400 Pine Dr", parent="P_OTHER", rev=5000, ar=100),  # chow create
            acct("A5", "Bellhaven of Eps", "500 Birch Ln"),                                       # survivor
            acct("A6", "Other of Eps", "500 Birch Lane", parent="P_OTHER"),                        # duplicate
            acct("A7", "Bellhaven of Gone", "700 Ash Ct", rev=9000, ar=50),                       # sold
            acct("A8", "Buyer of Gone", "700 Ash Court", parent="P_OTHER"),                        # buyer
            acct("A9", "Bellhaven of Vanished", "900 Fir Pl")]                                    # needs review


def base_locations():
    return [loc("alpha", "Bellhaven of Alpha", "100 Main St"),
            loc("beta", "Bellhaven of Beta", "200 Oak Avenue"),
            loc("gamma", "Bellhaven of Gamma", "300 Elm Road"),
            loc("delta", "Bellhaven of Delta", "400 Pine Drive"),
            loc("eps", "Bellhaven of Eps", "500 Birch Ln"),
            loc("new", "Bellhaven of Zeta", "1 New Way")]


class FakeCRM:
    def __init__(self, accounts, contacts=()):
        self.a = {x["account_id"]: copy.deepcopy(x) for x in accounts}
        self.c = {x["contact_id"]: copy.deepcopy(x) for x in contacts}
        self.n = 0

    def accounts(self, **kw):
        return [copy.deepcopy(x) for x in self.a.values() if all(x.get("billing_" + k) == v for k, v in kw.items())]

    def contacts(self):
        return list(self.c.values())

    def account(self, i):
        return copy.deepcopy(self.a[i])

    def patch_account(self, i, f):
        self.a[i].update(f)
        return self.a[i]

    def create_account(self, f):
        self.n += 1
        i = f"NEW{self.n}"
        self.a[i] = acct(i, f["name"], f["billing_street"], f["billing_city"], f["billing_state"], f["billing_zip"],
                         parent=f["parent_id"])
        self.a[i].update(f)
        return self.a[i]

    def contact(self, i):
        return copy.deepcopy(self.c[i])

    def patch_contact(self, i, f):
        self.c[i].update(f)
        return self.c[i]


def kinds(props):
    return sorted((p["kind"], p["account_id"]) for p in props)


def test_normalizers():
    assert norm_street("4850 Northwest Sylvania Avenue") == norm_street("4850 NW Sylvania Ave")
    assert norm_street("3313 Wilmington Pk") == norm_street("3313 Wilmington Pike")
    assert norm_name("Bellhaven Rehab and Health Care Center") == norm_name("Bellhaven Rehabilitation & Healthcare Centre")


def test_same_name_different_street_is_not_a_match():
    accts = base_accounts() + [acct("T1", "Zeta Senior Living", "240 Market St", parent="P_OTHER")]
    props = Matcher(base_locations(), accts, []).run()
    assert ("create", None) in kinds(props) and not any(p["account_id"] == "T1" for p in props)


def test_po_box_matched_by_name():
    accts = base_accounts() + [acct("T2", "Bellhaven of Zeta", "PO Box 517")]
    props = {p["account_id"]: p for p in Matcher(base_locations(), accts, []).run()}
    assert props["T2"]["kind"] == "address_fix" and None not in props


def test_survivor_override():
    from bellhaven import config
    try:
        config.SURVIVOR_OVERRIDES = {"eps": "A6"}           # keep the other-parent copy instead
        props = Matcher(base_locations(), base_accounts(), []).run()
        dup = next(p for p in props if p["kind"] == "duplicate")
        assert dup["account_id"] == "A5" and dup["ops"][0]["set"]["duplicate_of_account"] == "A6"
        assert ("reparent", "A6") in kinds(props)
        config.SURVIVOR_OVERRIDES = {"eps": "NOT_A_MATCH"}  # bad override is ignored, with a warning
        m = Matcher(base_locations(), base_accounts(), [])
        assert ("duplicate", "A6") in kinds(m.run()) and m.warnings
    finally:
        config.SURVIVOR_OVERRIDES = {}


def test_not_on_site_status_setting():
    from bellhaven import config
    try:
        config.NOT_ON_SITE_STATUS = "Inactive"
        p = next(p for p in Matcher(base_locations(), base_accounts(), []).run() if p["account_id"] == "A9")
        assert p["ops"][0]["set"] == {"status": "Inactive"}
        config.NOT_ON_SITE_STATUS = "Closed"
        try:
            Matcher(base_locations(), base_accounts(), []).run(); assert False
        except ValueError:
            pass
    finally:
        config.NOT_ON_SITE_STATUS = "Needs Review"


def test_mistyped_house_number_is_a_likely_match_not_a_create():
    accts = base_accounts() + [acct("T3", "Bellhaven of Zeta", "11 New Way")]   # site says 1 New Way
    props = {p["account_id"]: p for p in Matcher(base_locations(), accts, []).run()}
    assert props["T3"]["kind"] == "likely_match" and None not in props          # no create
    assert props["T3"]["ops"][0]["set"] == {"billing_street": "1 New Way"}
    rejected = [props["T3"]["fingerprint"]]                                     # reviewer says: different buildings
    after = Matcher(base_locations(), accts, [], rejected=rejected).run()
    assert ("create", None) in kinds(after) and ("needs_review", "T3") in kinds(after)


def test_every_case_classified():
    props = Matcher(base_locations(), base_accounts(), []).run()
    assert kinds(props) == sorted([
        ("rename", "A2"), ("reparent", "A3"), ("chow_create", "A4"), ("duplicate", "A6"),
        ("chow_pointer", "A7"), ("needs_review", "A9"), ("create", None)])


def test_sop_branches():
    props = {p["account_id"]: p for p in Matcher(base_locations(), base_accounts(), []).run()}
    chow = props["A4"]["ops"]
    assert chow[0]["op"] == "create_account" and chow[0]["set"]["parent_id"] == PID
    assert chow[1]["set"] == {"chow_current_account": "$new"}       # old account: only the link changes
    assert props["A3"]["ops"][0]["set"] == {"parent_id": PID}       # no revenue -> direct move
    assert props["A7"]["ops"][0]["set"] == {"chow_current_account": "A8"}  # sold: point at buyer, no 2nd account


def test_revenue_only_or_ar_only_moves_directly():
    for rev, ar in ((5000, 0), (0, 100)):
        accts = base_accounts()
        accts[5]["lifetime_revenue"], accts[5]["outstanding_ar"] = rev, ar   # A4
        p = {p["account_id"]: p for p in Matcher(base_locations(), accts, []).run()}
        assert p["A4"]["kind"] == "reparent"


def test_negative_ar_moves_directly_but_is_flagged():
    accts = base_accounts()
    accts[5]["lifetime_revenue"], accts[5]["outstanding_ar"] = 5000, -250    # A4: credit balance
    p = {p["account_id"]: p for p in Matcher(base_locations(), accts, []).run()}["A4"]
    assert p["kind"] == "reparent" and p["confidence"] == "medium"
    assert p["evidence"]["flags"] and "-250" in p["reason"]


def test_chow_survivor_with_bellhaven_copy_links_to_it():
    # A4 (other parent, rev+AR) has a duplicate already under Bellhaven: link to it, don't create.
    accts = base_accounts() + [acct("D1", "Bellhaven of Delta", "400 Pine Drive", rev=0, ar=0)]
    crm, db = FakeCRM(accts), state.connect(":memory:")
    props = Matcher(base_locations(), crm.accounts(), []).run()
    mine = [p for p in props if p["location_slug"] == "delta"]
    assert [p["kind"] for p in mine] == ["chow_pointer"]
    state.record_run(db, props, 6, len(accts), [], [])
    execute(db, crm, mine[0]["fingerprint"])
    assert crm.a["A4"]["chow_current_account"] == "D1" and crm.a["A4"]["parent_id"] == "P_OTHER" and crm.n == 0
    assert not [p for p in Matcher(base_locations(), crm.accounts(), []).run() if p["location_slug"] == "delta"]


def test_chow_survivor_retires_duplicates_into_new_account():
    contacts = [{"contact_id": "C9", "account_id": "D2", "name": "Lee", "title": "Admin"}]
    accts = base_accounts() + [acct("D2", "Delta Care", "400 Pine Dr", parent="P_OTHER")]
    crm, db = FakeCRM(accts, contacts), state.connect(":memory:")
    props = Matcher(base_locations(), crm.accounts(), contacts).run()
    mine = [p for p in props if p["location_slug"] == "delta"]
    assert [p["kind"] for p in mine] == ["chow_create"]
    state.record_run(db, props, 6, len(accts), [], [])
    execute(db, crm, mine[0]["fingerprint"])
    new = crm.a["A4"]["chow_current_account"]
    assert new.startswith("NEW") and crm.a["D2"]["duplicate_of_account"] == new and crm.a["D2"]["status"] == "Inactive"
    assert crm.c["C9"]["account_id"] == new
    assert not [p for p in Matcher(base_locations(), crm.accounts(), contacts).run() if p["location_slug"] == "delta"]


def test_contact_moved_elsewhere_blocks_duplicate_write():
    contacts = [{"contact_id": "C1", "account_id": "A6", "name": "Pat", "title": "DON"}]
    crm, db = FakeCRM(base_accounts(), contacts), state.connect(":memory:")
    props = Matcher(base_locations(), crm.accounts(), contacts).run()
    state.record_run(db, props, 6, 11, [], [])
    dup = next(p for p in props if p["kind"] == "duplicate")
    crm.c["C1"]["account_id"] = "A1"                       # someone re-homed the contact meanwhile
    try:
        execute(db, crm, dup["fingerprint"]); assert False
    except Stale:
        pass
    assert crm.c["C1"]["account_id"] == "A1"


def test_rerun_after_decisions_proposes_nothing_new():
    crm = FakeCRM(base_accounts())
    db = state.connect(":memory:")
    first = Matcher(base_locations(), crm.accounts(), []).run()
    state.record_run(db, first, 6, 11, [], [])
    for i, p in enumerate(first):
        if p["kind"] == "needs_review":
            state.set_status(db, p["fingerprint"], "rejected")
        else:
            execute(db, crm, p["fingerprint"])
    again = Matcher(base_locations(), crm.accounts(), []).run()
    s = state.record_run(db, again, 6, len(crm.a), [], [])
    assert s["new"] == 0, [p["title"] for p in again]
    assert [p["kind"] for p in again] == ["needs_review"]          # the rejected one, not re-proposed
    assert crm.a["A4"]["parent_id"] == "P_OTHER" and crm.a["A4"]["chow_current_account"].startswith("NEW")
    assert crm.a["A6"]["duplicate_of_account"] == "A5" and crm.a["A6"]["status"] == "Inactive"
    assert crm.a["A2"]["name"] == "Bellhaven of Beta" and crm.a["A3"]["parent_id"] == PID


def test_stale_and_sop_guard_block_writes():
    crm = FakeCRM(base_accounts())
    db = state.connect(":memory:")
    props = Matcher(base_locations(), crm.accounts(), []).run()
    state.record_run(db, props, 6, 11, [], [])
    rename = next(p for p in props if p["kind"] == "rename")
    crm.a["A2"]["name"] = "Someone Else Renamed It"
    try:
        execute(db, crm, rename["fingerprint"]); assert False
    except Stale:
        pass
    assert crm.a["A2"]["name"] == "Someone Else Renamed It"
    rep = next(p for p in props if p["kind"] == "reparent")
    crm.a["A3"].update(lifetime_revenue=1, outstanding_ar=1)
    try:
        execute(db, crm, rep["fingerprint"]); assert False
    except Stale:
        pass
    assert crm.a["A3"]["parent_id"] == "P_OTHER"


def test_stale_card_comes_back_as_pending_on_next_run():
    # A stale rename that today's run still wants (same target name) returns to pending with
    # fresh expect-values, so the reviewer can approve it against the new state.
    crm, db = FakeCRM(base_accounts()), state.connect(":memory:")
    props = Matcher(base_locations(), crm.accounts(), []).run()
    state.record_run(db, props, 6, 11, [], [])
    rename = next(p for p in props if p["kind"] == "rename")
    crm.a["A2"]["name"] = "Someone Else Renamed It"
    try:
        execute(db, crm, rename["fingerprint"]); assert False
    except Stale:
        pass
    assert state.get(db, rename["fingerprint"])["status"] == "stale"
    state.record_run(db, Matcher(base_locations(), crm.accounts(), []).run(), 6, 11, [], [])
    p = state.get(db, rename["fingerprint"])
    assert p["status"] == "pending"
    execute(db, crm, rename["fingerprint"])
    assert crm.a["A2"]["name"] == rename["ops"][0]["set"]["name"]


def test_partial_scrape_proposes_nothing():
    from bellhaven.pipeline import sanity_check, IncompleteRead
    accts = base_accounts()
    for site in ({"locations": base_locations()[:3], "stated_counts": {"directory": 6, "home": 6}},
                 {"locations": [], "stated_counts": {}}):
        try:
            sanity_check(site, accts); assert False
        except IncompleteRead:
            pass
    sanity_check({"locations": base_locations(), "stated_counts": {"directory": 5, "home": None}}, accts)


def test_missing_placeholder_never_sends_none():
    from bellhaven.apply import _resolve
    assert _resolve("$new", {"new": "X1"}) == "X1" and _resolve("Inactive", {}) == "Inactive"
    try:
        _resolve("$new", {}); assert False
    except ValueError:
        pass


def test_review_app_escapes_scraped_text():
    from bellhaven.app import _fmt
    assert _fmt("<script>x</script>") == "&lt;script&gt;x&lt;/script&gt;"
    assert "<b>" not in _fmt(["<b>a</b>", "c"])


def test_duplicate_moves_contacts():
    contacts = [{"contact_id": "C1", "account_id": "A6", "name": "Pat", "title": "DON"}]
    crm = FakeCRM(base_accounts(), contacts)
    db = state.connect(":memory:")
    props = Matcher(base_locations(), crm.accounts(), contacts).run()
    state.record_run(db, props, 6, 11, [], [])
    dup = next(p for p in props if p["kind"] == "duplicate")
    execute(db, crm, dup["fingerprint"])
    assert crm.c["C1"]["account_id"] == "A5"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("ALL TESTS PASSED")

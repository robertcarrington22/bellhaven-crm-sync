"""Match website locations to CRM accounts and turn every difference into a proposal.

Pure functions: no network, no database. Input is the scrape, the accounts, the contacts.
Output is a list of proposals. Each proposal carries its evidence and the exact API operations
that approving it would run. Nothing here writes anything.

How a location finds its account (address first, name second):
  * by address: same house number, normalized street similarity >= ADDRESS_MATCH, and
    (same zip, or same city and state); or
  * by name: distinctive-name similarity >= NAME_MATCH, same city and state, and the CRM street
    is unusable (blank or a PO Box). A real street that disagrees means a different building.
  * "likely": same distinctive name, same town, same street, different house number. Never an
    automatic match; it becomes a confirm-this proposal, and only if nothing else claimed it.
Parent accounts and accounts already retired (duplicate_of_account or chow_current_account set)
never match, which is what makes re-runs converge instead of re-proposing finished work.

The cases, and which method builds each proposal:
  match, fields differ ........ _survivor_fixes   reparent / chow_create / rename / address_fix /
                                                   care_type / reactivate
  several accounts match ...... _duplicate        loser -> duplicate_of_account + Inactive
  SOP-protected, wrong parent . _survivor_fixes   chow_create (or _chow_link if a Bellhaven copy exists)
  no account matches .......... _likely_match or _create
  under Bellhaven, not on site  _not_on_site      chow_pointer / duplicate / needs_review

Every proposal is a dict: fingerprint, kind, title, reason, confidence, location_slug,
account_id, ops (the API calls), evidence (what the review card shows).
"""
import datetime as dt
import hashlib
import json
import re
from difflib import SequenceMatcher

from . import config

NAME_SUBS = [(r"&", " and "), (r"\bcentre\b", "center"), (r"\bhealthcare\b", "health care"),
             (r"\brehab\b", "rehabilitation"), (r"\bsr\b", "senior"), (r"\bst\b", "saint")]
NAME_DROP = {"the", "at", "of", "and", "a"}
STREET_SUBS = {"street": "st", "avenue": "ave", "av": "ave", "road": "rd", "drive": "dr",
               "boulevard": "blvd", "lane": "ln", "court": "ct", "parkway": "pkwy",
               "highway": "hwy", "pk": "pike", "pke": "pike", "place": "pl", "circle": "cir",
               "north": "n", "south": "s", "east": "e", "west": "w", "terrace": "ter",
               "northwest": "nw", "northeast": "ne", "southwest": "sw", "southeast": "se",
               "suite": "ste", "trail": "trl"}


def norm_name(s):
    """Lowercase, spell out variants (& -> and, Centre -> center), drop filler words.

    'The Willows at Ashtabula Healthcare Centre' -> 'willows ashtabula health care center'
    """
    s = (s or "").lower()
    for pat, rep in NAME_SUBS:
        s = re.sub(pat, rep, s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return " ".join(w for w in s.split() if w not in NAME_DROP)


# Words that every operator's names share. Name matching compares what is left ("ashtabula"),
# so "Bellhaven of Alpha" never matches "Bellhaven of Gamma" just because both say Bellhaven.
GENERIC = {"bellhaven", "senior", "living", "care", "center", "health", "nursing", "rehabilitation",
           "community", "communities", "home", "residence", "facility", "group"}


def core_name(s):
    """The distinctive part of a name: norm_name minus GENERIC words. 'Bellhaven of Lima' -> 'lima'."""
    return " ".join(w for w in norm_name(s).split() if w not in GENERIC)


def house_number(s):
    """Leading house number as a string, or None. '3156 W Prospect Rd' -> '3156'."""
    m = re.match(r"\s*(\d+)", s or "")
    return m.group(1) if m else None


def norm_street(s):
    """Lowercase, strip punctuation, abbreviate (Avenue -> ave, Northwest -> nw) via STREET_SUBS."""
    s = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())
    return " ".join(STREET_SUBS.get(w, w) for w in s.split())


def street_body(s):
    """Street without its house number: '3156 W Prospect Rd' -> 'w prospect rd'."""
    return re.sub(r"^\d+\s*", "", norm_street(s))


def sim(a, b):
    """Similarity of two strings, 0..1 (difflib ratio, 3 decimals). Blank on either side is 0."""
    if not a or not b:
        return 0.0
    return round(SequenceMatcher(None, a, b).ratio(), 3)


def norm_phone(p):
    """Last 10 digits only, so '(419) 555-0100' and '419.555.0100' compare equal."""
    return re.sub(r"\D", "", p or "")[-10:]


def fingerprint(kind, account_id, slug, ops):
    """Stable id for a proposal: hash of what it changes (kind, target, values to set).

    Evidence, wording, dates and expect-values are left out on purpose, so tomorrow's run of
    the same change gets the same id and is recognized as already decided.
    """
    body = json.dumps({"k": kind, "a": account_id, "s": slug,
                       "o": [{k: v for k, v in op.items() if k in ("op", "account_id", "contact_id", "set")}
                             for op in ops]}, sort_keys=True)
    return hashlib.sha1(body.encode("utf-8")).hexdigest()[:16]


def sop_protected(acct):
    """SOP: revenue history AND outstanding AR means billing needs the old account kept."""
    return (float(acct.get("lifetime_revenue") or 0) > config.CHOW_MIN_REVENUE
            and float(acct.get("outstanding_ar") or 0) > config.CHOW_MIN_AR)


def care_types(loc):
    """Website care offerings mapped to CRM care_type values, in website order (unmapped dropped)."""
    return [config.CARE_MAP[o] for o in loc["care_offerings"] if o in config.CARE_MAP]


def _acct_view(a, contacts):
    """The account fields a review card shows, plus its contacts as 'Name (Title)'."""
    keep = ["account_id", "name", "parent_name", "billing_street", "billing_city", "billing_state",
            "billing_zip", "care_type", "status", "phone", "lifetime_revenue", "outstanding_ar",
            "chow_current_account", "duplicate_of_account", "note"]
    v = {k: a.get(k) for k in keep}
    v["contacts"] = [f"{c['name']} ({c.get('title') or 'no title'})" for c in contacts.get(a["account_id"], [])]
    return v


def _loc_view(loc):
    """The website fields a review card shows."""
    return {k: loc[k] for k in ["name", "street", "city", "state", "zip", "care_offerings",
                                "administrator", "phone", "url", "found_on", "notices"]}


class Matcher:
    """One comparison of the website against the CRM. Build it, call run(), read .matches/.warnings.

    locations: scrape() output. accounts / contacts: full CRM lists. today: date stamped into
    notes (tests pin it). rejected: fingerprints a reviewer already rejected.
    """

    def __init__(self, locations, accounts, contacts, today=None, rejected=()):
        self.today = today or dt.date.today().isoformat()
        self.rejected = set(rejected)  # fingerprints a reviewer rejected; lets a rejected match fall back to create
        self.locations = locations
        self.accounts = {a["account_id"]: a for a in accounts}
        self.contacts = {}
        for c in contacts:
            self.contacts.setdefault(c["account_id"], []).append(c)
        parent_ids = {a["parent_id"] for a in accounts if a.get("parent_id")}
        self.parent_ids = parent_ids | {a["account_id"] for a in accounts if "(Parent Account)" in (a["name"] or "")}
        bh = [a for a in accounts if a["name"] == config.PARENT_NAME]
        if len(bh) != 1:
            raise ValueError(f"expected exactly one parent named {config.PARENT_NAME!r}, found {len(bh)}")
        self.parent = bh[0]
        self.pid = self.parent["account_id"]
        self.warnings = []

    # ---------- candidate search ----------
    def live(self):
        """Accounts that can still be matched: not a parent, not already retired."""
        return [a for a in self.accounts.values()
                if a["account_id"] not in self.parent_ids
                and not a.get("duplicate_of_account") and not a.get("chow_current_account")]

    def score(self, loc, a):
        """Every comparison between one location and one account. 'match' and 'likely' decide;
        the rest is evidence shown on the card."""
        st = sim(norm_street(loc["street"]), norm_street(a.get("billing_street")))
        nm = sim(norm_name(loc["name"]), norm_name(a.get("name")))
        core = sim(core_name(loc["name"]), core_name(a.get("name")))
        same_zip = loc["zip"] == (a.get("billing_zip") or "")
        same_city = (loc["city"].lower() == (a.get("billing_city") or "").lower()
                     and loc["state"] == (a.get("billing_state") or ""))
        h1, h2 = house_number(loc["street"]), house_number(a.get("billing_street"))
        same_number = h1 == h2 or None in (h1, h2)
        by_addr = st >= config.ADDRESS_MATCH and same_number and (same_zip or same_city)
        # Name only rescues an account whose street is unusable (blank or a PO Box). A real street
        # that disagrees means a different building: Maplewood Senior Care Center at 431 Main St
        # is not Bellhaven of Maplewood at 210 Orchard Ln, whatever the names say.
        crm_street = (a.get("billing_street") or "").strip()
        unusable = not crm_street or bool(re.match(r"(?i)\s*p\.?\s*o\.?\s*box", crm_street))
        by_name = core >= config.NAME_MATCH and same_city and unusable
        body = sim(street_body(loc["street"]), street_body(a.get("billing_street")))
        # Likely the same facility with a mistyped address: same distinctive name, same town, same
        # street but a different house number (3165 vs 3156 W Prospect Rd). Never auto-matched;
        # proposed for a human to confirm, and only when nothing else claims the location.
        likely = (core >= config.NAME_MATCH and (same_city or same_zip) and not same_number
                  and body >= config.ADDRESS_MATCH)
        return {"street_sim": st, "street_body_sim": body, "name_sim": nm, "core_name_sim": core,
                "same_zip": same_zip, "same_city": same_city, "same_number": same_number,
                "by_address": by_addr, "by_name": by_name, "match": by_addr or by_name, "likely": likely}

    def admin_is_contact(self, loc, a):
        """True if the website's administrator is one of the account's contacts (loose name match)."""
        adm = (loc.get("administrator") or "").lower()
        return bool(adm) and any(c["name"].lower() in adm or adm in c["name"].lower()
                                 for c in self.contacts.get(a["account_id"], []))

    def survivor_key(self, loc, a, s):
        """Higher sorts first. Order is the documented survivor rule."""
        return (float(a.get("lifetime_revenue") or 0) > 0,          # has billing history
                a.get("parent_id") == self.pid,                       # already in the right family
                self.admin_is_contact(loc, a),                        # site administrator is a contact
                norm_phone(a.get("phone")) == norm_phone(loc["phone"]) != "",
                s["name_sim"],
                len(self.contacts.get(a["account_id"], [])),
                s["street_sim"],
                a.get("status") == "Active")

    # ---------- proposal builder ----------
    def _p(self, kind, title, reason, confidence, loc, account_id, ops, evidence):
        """Package one proposal and stamp its fingerprint."""
        slug = loc["slug"] if loc else None
        return {"fingerprint": fingerprint(kind, account_id, slug, ops), "kind": kind, "title": title,
                "reason": reason, "confidence": confidence, "location_slug": slug,
                "account_id": account_id, "ops": ops, "evidence": evidence}

    def _patch(self, a, fields, note=None, sop_guard=False):
        """A PATCH op that only runs if the account still holds today's values ('expect').

        note is appended to the account's existing note at write time. sop_guard makes apply.py
        re-check the SOP just before a re-parent.
        """
        return {"op": "patch_account", "account_id": a["account_id"], "set": fields,
                "expect": {k: a.get(k) for k in fields if k != "note"},
                "note_append": note, "sop_guard": sop_guard}

    def _new_account_fields(self, loc, note):
        """POST body for a new Bellhaven account, taken entirely from the website listing."""
        ct = care_types(loc)
        return {"name": loc["name"], "parent_id": self.pid, "billing_street": loc["street"],
                "billing_city": loc["city"], "billing_state": loc["state"], "billing_zip": loc["zip"],
                "care_type": ct[0] if ct else "", "phone": loc["phone"], "status": "Active", "note": note}

    def run(self):
        """Classify every location and every Bellhaven account. Returns the list of proposals.

        Pass 1: each location takes every live account that matches it ("claimed"). The best one
        survives (survivor_key); the rest are duplicates. Pass 2: locations with no match get a
        likely-match or a create, using only accounts nobody claimed. Last: Bellhaven accounts
        nobody claimed are not on the website (_not_on_site).
        """
        props, claimed, matches, unmatched = [], {}, [], []
        live = self.live()
        for loc in self.locations:
            scored = [(a, self.score(loc, a)) for a in live]
            hits = [(a, s) for a, s in scored if s["match"]]
            near = sorted([(a, s) for a, s in scored if not s["match"] and
                           (s["name_sim"] >= 0.5 or s["street_sim"] >= 0.7) and
                           (s["same_city"] or s["same_zip"])],
                          key=lambda x: -max(x[1]["name_sim"], x[1]["street_sim"]))[:3]
            ev_base = {"website": _loc_view(loc),
                       "near_misses": [{"account": _acct_view(a, self.contacts), "scores": s} for a, s in near]}
            if not hits:
                unmatched.append((loc, scored, ev_base))   # decided after every location has claimed
                continue
            hits.sort(key=lambda x: (self.survivor_key(loc, *x), [-ord(c) for c in x[0]["account_id"]]), reverse=True)
            forced = config.SURVIVOR_OVERRIDES.get(loc["slug"])
            if forced:
                pick = [h for h in hits if h[0]["account_id"] == forced]
                if pick:
                    hits = pick + [h for h in hits if h[0]["account_id"] != forced]
                else:
                    self.warnings.append(f"SURVIVOR_OVERRIDES: {forced} is not one of the accounts matching "
                                         f"{loc['slug']}; override ignored")
            surv, s_score = hits[0]
            for a, _ in hits:
                if a["account_id"] in claimed:
                    self.warnings.append(f"{a['account_id']} matches both {claimed[a['account_id']]} and {loc['slug']}")
                claimed[a["account_id"]] = loc["slug"]
            if surv.get("parent_id") != self.pid and sop_protected(surv) and len(hits) > 1:
                # The survivor must stay put (SOP), so it can't be the live record. If a copy already
                # sits under Bellhaven, that copy is the current account: link old -> it, retire the
                # rest into it. Otherwise the CHOW proposal creates the new account and retires the
                # duplicates into that new account in the same approval (no chain through a retired id).
                bh = [h for h in hits[1:] if h[0].get("parent_id") == self.pid]
                if bh:
                    cur, c_score = bh[0]
                    new = [self._chow_link(loc, surv, cur, ev_base)]
                    for loser, l_score in hits[1:]:
                        if loser["account_id"] != cur["account_id"]:
                            new.append(self._duplicate(loc, cur, c_score, loser, l_score, ev_base))
                    new += self._survivor_fixes(loc, cur, c_score, ev_base)
                    surv, s_score = cur, c_score
                else:
                    new = self._survivor_fixes(loc, surv, s_score, ev_base, losers=hits[1:])
                props += new
                matches.append({"slug": loc["slug"], "name": loc["name"], "account_id": surv["account_id"],
                                "crm_name": surv["name"], "scores": s_score, "duplicates": len(hits) - 1,
                                "result": f"match, {len(new)} proposal(s) (CHOW with duplicates)"})
                continue
            for loser, l_score in hits[1:]:
                props.append(self._duplicate(loc, surv, s_score, loser, l_score, ev_base))
            new = self._survivor_fixes(loc, surv, s_score, ev_base)
            props += new
            matches.append({"slug": loc["slug"], "name": loc["name"], "account_id": surv["account_id"],
                            "crm_name": surv["name"], "scores": s_score, "duplicates": len(hits) - 1,
                            "result": "match, no change" if not new and len(hits) == 1 else
                                      f"match, {len(new) + len(hits) - 1} proposal(s)"})
        for loc, scored, ev_base in unmatched:
            likely = sorted([(a, s) for a, s in scored if s["likely"] and a["account_id"] not in claimed],
                            key=lambda x: -(x[1]["core_name_sim"] + x[1]["street_body_sim"]))
            p = self._likely_match(loc, *likely[0], ev_base) if likely else None
            if p and p["fingerprint"] not in self.rejected:
                props.append(p)
                claimed[likely[0][0]["account_id"]] = loc["slug"]
                matches.append({"slug": loc["slug"], "name": loc["name"], "account_id": likely[0][0]["account_id"],
                                "crm_name": likely[0][0]["name"], "scores": likely[0][1],
                                "result": "likely match, address conflict (needs confirm)"})
            else:
                props.append(self._create(loc, ev_base))
                matches.append({"slug": loc["slug"], "name": loc["name"], "result": "no CRM account"})
        props += self._not_on_site(claimed)
        self.matches = matches
        return props

    # ---------- cases ----------
    def _likely_match(self, loc, a, s, ev):
        """Same name, same street, different house number. Approve = fix the address; the next run
        then matches it normally and proposes any rename or re-parent. Reject = create instead."""
        addr = {"billing_street": loc["street"], "billing_city": loc["city"],
                "billing_state": loc["state"], "billing_zip": loc["zip"]}
        diff = {k: v for k, v in addr.items() if v != (a.get(k) or "")}
        old = ", ".join(f"{k}='{a.get(k)}'" for k in diff)
        note = (f"[{self.today}] Confirmed same facility as website listing {loc['url']}; address corrected. "
                f"Old values: {old}.")
        reason = (f"No account at the website's address, but {a['name']} ({a['account_id']}) has the same "
                  f"distinctive name (similarity {s['core_name_sim']}) on the same street with a different house "
                  f"number: '{a.get('billing_street')}' vs '{loc['street']}'. Probably a typo. Approve to correct "
                  "the address (the next run then handles any rename or re-parent). Reject if they are different "
                  "buildings: the next run then proposes a new account instead.")
        return self._p("likely_match", f"Confirm match: {loc['name']} = {a['name']}?", reason, "medium",
                       loc, a["account_id"], [self._patch(a, diff, note)],
                       dict(ev, crm={"account": _acct_view(a, self.contacts), "scores": s}))

    def _create(self, loc, ev):
        """No CRM account for this location: create one under Bellhaven."""
        note = f"[{self.today}] Created by Bellhaven website sync from {loc['url']}. No CRM account matched."
        ops = [{"op": "create_account", "set": self._new_account_fields(loc, note), "save_as": "new"}]
        n = len(ev["near_misses"])
        reason = ("Listed on the Bellhaven website, no CRM account at this address or with this name in "
                  f"{loc['city']}, {loc['state']}." + (f" {n} near miss(es) shown below were ruled out." if n else ""))
        return self._p("create", f"Create {loc['name']}", reason, "high", loc, None, ops, ev)

    def _duplicate(self, loc, surv, s_score, loser, l_score, ev):
        """Brief: no merge, no delete. Point the loser at the survivor, mark it Inactive, and move
        its contacts to the survivor so none are left on an inactive account."""
        note = (f"[{self.today}] Duplicate of {surv['account_id']} ({surv['name']}), same facility "
                f"as website listing {loc['url']}. Marked Inactive by Bellhaven sync.")
        ops = [self._patch(loser, {"duplicate_of_account": surv["account_id"], "status": "Inactive"}, note)]
        flags = []
        for c in self.contacts.get(loser["account_id"], []):
            ops.append({"op": "patch_contact", "contact_id": c["contact_id"],
                        "set": {"account_id": surv["account_id"]}, "expect": {"account_id": loser["account_id"]}})
            flags.append(f"Contact {c['name']} moves to the survivor so nobody is orphaned on an inactive account.")
        if float(loser.get("lifetime_revenue") or 0) > 0 or float(loser.get("outstanding_ar") or 0) > 0:
            flags.append("Loser has revenue or open AR. Check with billing before approving.")
        e = dict(ev, survivor={"account": _acct_view(surv, self.contacts), "scores": s_score},
                 duplicate={"account": _acct_view(loser, self.contacts), "scores": l_score},
                 survivor_rule=("set by SURVIVOR_OVERRIDES in config.py" if config.SURVIVOR_OVERRIDES.get(loc["slug"]) == surv["account_id"] else
                                "revenue > 0, then already under Bellhaven, then site administrator is a "
                                "contact, then phone matches site, then name similarity, then contact count, "
                                "then street similarity, then Active, then lowest account_id"),
                 flags=flags)
        conf = "high" if l_score["by_address"] else "medium"
        reason = (f"Same facility as {surv['account_id']} ({surv['name']}): street similarity "
                  f"{l_score['street_sim']}, name similarity {l_score['name_sim']}. Survivor chosen by the rule below.")
        return self._p("duplicate", f"Mark duplicate: {loser['name']} -> {surv['name']}", reason, conf,
                       loc, loser["account_id"], ops, e)

    def _chow_link(self, loc, old, cur, ev):
        """SOP-protected account whose replacement already exists under Bellhaven: only set
        chow_current_account on the old account. No second account is created."""
        ops = [{"op": "patch_account", "account_id": old["account_id"],
                "set": {"chow_current_account": cur["account_id"]},
                "expect": {"chow_current_account": old.get("chow_current_account"), "parent_id": old.get("parent_id")},
                "note_append": None, "sop_guard": False}]
        sop = {"lifetime_revenue": old.get("lifetime_revenue"), "outstanding_ar": old.get("outstanding_ar"),
               "protected": True, "current_parent": old.get("parent_name") or "(none)"}
        reason = (f"{old['name']} is under {sop['current_parent']} with revenue {old.get('lifetime_revenue')} and open "
                  f"AR {old.get('outstanding_ar')}, so the SOP keeps it exactly as it is. {cur['name']} "
                  f"({cur['account_id']}) is already under Bellhaven at the same address, so it is the current "
                  "account: chow_current_account points to it and no new account is created.")
        return self._p("chow_pointer", f"Change of ownership: {old['name']} -> {cur['name']}", reason, "high",
                       loc, old["account_id"], ops,
                       dict(ev, sop=sop, crm={"account": _acct_view(old, self.contacts)},
                            same_address_elsewhere=[{"account": _acct_view(cur, self.contacts)}]))

    def _survivor_fixes(self, loc, a, s, ev, losers=()):
        """Everything that differs between a matched account and its website listing.

        Wrong parent follows the SOP: revenue AND open AR > 0 -> chow_create (old account untouched,
        new account, link); otherwise -> reparent. Then rename, address, care type, reactivate, each
        its own proposal so a reviewer can take one and leave another. losers: duplicates to
        retire into the new account when this is a chow_create.
        """
        ev = dict(ev, crm={"account": _acct_view(a, self.contacts), "scores": s})
        out, wrong_parent = [], a.get("parent_id") != self.pid
        sop = {"lifetime_revenue": a.get("lifetime_revenue"), "outstanding_ar": a.get("outstanding_ar"),
               "protected": sop_protected(a), "current_parent": a.get("parent_name") or "(none)"}
        if wrong_parent and sop_protected(a):
            # SOP branch 1: keep the old account untouched, create the new one, link old -> new.
            note = (f"[{self.today}] Created by Bellhaven sync for change of ownership. Previous account "
                    f"{a['account_id']} under {a.get('parent_name') or 'no parent'} kept for billing "
                    f"(revenue {a.get('lifetime_revenue')}, open AR {a.get('outstanding_ar')}).")
            ops = [{"op": "create_account", "set": self._new_account_fields(loc, note), "save_as": "new"},
                   {"op": "patch_account", "account_id": a["account_id"], "set": {"chow_current_account": "$new"},
                    "expect": {"chow_current_account": a.get("chow_current_account"), "parent_id": a.get("parent_id")},
                    "note_append": None, "sop_guard": False}]
            for loser, _ in losers:
                dnote = (f"[{self.today}] Duplicate of the new Bellhaven account for {loc['name']} (created in the "
                         f"same change of ownership). Marked Inactive by Bellhaven sync.")
                ops.append(dict(self._patch(loser, {"duplicate_of_account": "$new", "status": "Inactive"}, dnote)))
                for c in self.contacts.get(loser["account_id"], []):
                    ops.append({"op": "patch_contact", "contact_id": c["contact_id"], "set": {"account_id": "$new"},
                                "expect": {"account_id": loser["account_id"]}})
            reason = (f"Website lists this community under Bellhaven; CRM has it under {sop['current_parent']}. "
                      f"SOP check: revenue {a.get('lifetime_revenue')} > 0 AND open AR {a.get('outstanding_ar')} > 0, "
                      "so the old account stays exactly as it is. A new account is created under Bellhaven and "
                      "the old account's chow_current_account points to it."
                      + (f" {len(losers)} duplicate(s) at this address are retired into the new account in the "
                         "same approval." if losers else ""))
            return [self._p("chow_create", f"Change of ownership: {a['name']}", reason, "high",
                            loc, a["account_id"], ops, dict(ev, sop=sop))]
        if wrong_parent:
            note = (f"[{self.today}] Re-parented from {sop['current_parent']} to Bellhaven by website sync. "
                    f"SOP check passed: revenue {a.get('lifetime_revenue')}, open AR {a.get('outstanding_ar')}.")
            rev, ar = float(a.get("lifetime_revenue") or 0), float(a.get("outstanding_ar") or 0)
            why = (f"revenue is {a.get('lifetime_revenue')}, not > 0" if not rev > config.CHOW_MIN_REVENUE
                   else f"outstanding AR is {a.get('outstanding_ar')}, not > 0")
            flags = []
            if ar < 0 or rev < 0:
                # A negative balance is a credit owed to the customer. The SOP's literal test (> 0) says
                # move it directly, but billing may still need the old account to issue the refund.
                flags.append(f"Negative balance (revenue {a.get('lifetime_revenue')}, AR {a.get('outstanding_ar')}): "
                             "likely a customer credit. The SOP's literal rule allows a direct move; confirm with "
                             "billing that no refund is pending on this account before approving.")
            out.append(self._p("reparent", f"Re-parent {a['name']} to Bellhaven",
                               f"Website lists it under Bellhaven; CRM parent is {sop['current_parent']}. "
                               f"SOP check: {why}, so the existing account moves directly.",
                               "medium" if flags or not s["by_address"] else "high", loc, a["account_id"],
                               [self._patch(a, {"parent_id": self.pid}, note, sop_guard=True)],
                               dict(ev, sop=sop, flags=flags)))
        if norm_name(a["name"]) != norm_name(loc["name"]) or (config.SYNC_COSMETIC_NAMES and a["name"] != loc["name"]):
            note = f"[{self.today}] Renamed from '{a['name']}' to match website ({loc['url']})."
            conf = "high" if s["by_address"] and s["same_zip"] else "medium"
            out.append(self._p("rename", f"Rename '{a['name']}' -> '{loc['name']}'",
                               f"Same address (street similarity {s['street_sim']}), different name. "
                               "The website is the source of truth for the current name.",
                               conf, loc, a["account_id"], [self._patch(a, {"name": loc["name"]}, note)], ev))
        addr = {"billing_street": loc["street"], "billing_city": loc["city"],
                "billing_state": loc["state"], "billing_zip": loc["zip"]}
        diff = {k: v for k, v in addr.items()
                if (norm_street(v) != norm_street(a.get(k)) if k == "billing_street" else v != (a.get(k) or ""))}
        if diff:
            old = ", ".join(f"{k}='{a.get(k)}'" for k in diff)
            note = f"[{self.today}] Address corrected to website. Old values: {old}."
            out.append(self._p("address_fix", f"Fix address on {a['name']}",
                               f"CRM differs from the website on {', '.join(diff)}. Old values are kept in the note.",
                               "high" if s["by_address"] or s["by_name"] else "medium", loc, a["account_id"],
                               [self._patch(a, diff, note)], ev))
        ct = care_types(loc)
        unmapped = [o for o in loc["care_offerings"] if o not in config.CARE_MAP]
        if unmapped:
            self.warnings.append(f"{loc['slug']}: care offering(s) not in CARE_MAP: {unmapped}")
        if ct and (a.get("care_type") or "") not in ct:
            note = f"[{self.today}] care_type '{a.get('care_type')}' -> '{ct[0]}' from website offerings {loc['care_offerings']}."
            out.append(self._p("care_type", f"Set care type on {a['name']} to {ct[0]}",
                               f"CRM care_type '{a.get('care_type') or '(blank)'}' is not among the website's "
                               f"offerings {loc['care_offerings']}.", "medium", loc, a["account_id"],
                               [self._patch(a, {"care_type": ct[0]}, note)], ev))
        if a.get("status") != "Active":
            note = f"[{self.today}] Reactivated: community is listed on the website ({loc['url']})."
            out.append(self._p("reactivate", f"Reactivate {a['name']}",
                               f"CRM status is {a.get('status')} but the website lists this community.",
                               "medium", loc, a["account_id"], [self._patch(a, {"status": "Active"}, note)], ev))
        return out

    def _not_on_site(self, claimed):
        """Bellhaven accounts that no website location claimed.

        Another account at the same address (same zip, same house number, street >= ADDRESS_MATCH)
        means the building is still running under someone else: SOP-protected -> chow_pointer to
        that account, otherwise -> duplicate of it. No such account -> needs_review (or Inactive,
        per NOT_ON_SITE_STATUS). Nothing is guessed beyond what the data shows.
        """
        out = []
        for a in self.live():
            if a.get("parent_id") != self.pid or a["account_id"] in claimed:
                continue
            others = [(b, sim(norm_street(a.get("billing_street")), norm_street(b.get("billing_street"))))
                      for b in self.live() if b["account_id"] != a["account_id"] and b.get("parent_id") != self.pid
                      and (b.get("billing_zip") or "") == (a.get("billing_zip") or "")]
            same_addr = sorted([(b, s) for b, s in others if s >= config.ADDRESS_MATCH
                                and house_number(a.get("billing_street")) == house_number(b.get("billing_street"))],
                               key=lambda x: -x[1])
            ev = {"crm": {"account": _acct_view(a, self.contacts)},
                  "sop": {"lifetime_revenue": a.get("lifetime_revenue"), "outstanding_ar": a.get("outstanding_ar"),
                          "protected": sop_protected(a), "current_parent": a.get("parent_name")},
                  "same_address_elsewhere": [{"account": _acct_view(b, self.contacts), "street_sim": s}
                                             for b, s in same_addr],
                  "website": {"searched": f"{len(self.locations)} website locations; none match this account"}}
            if same_addr and sop_protected(a):
                new = same_addr[0][0]
                ops = [{"op": "patch_account", "account_id": a["account_id"],
                        "set": {"chow_current_account": new["account_id"]},
                        "expect": {"chow_current_account": a.get("chow_current_account"), "parent_id": a.get("parent_id")},
                        "note_append": None, "sop_guard": False}]
                out.append(self._p("chow_pointer", f"Change of ownership: {a['name']} -> {new['name']}",
                                   f"Under Bellhaven in CRM but gone from the website. {new['name']} "
                                   f"({new['account_id']}, under {new.get('parent_name')}) sits at the same address, "
                                   "so the facility changed hands. SOP: revenue and open AR are both > 0, so the old "
                                   "account stays exactly as it is and chow_current_account points to the existing "
                                   "new-owner account (no second account is created).",
                                   "medium", None, a["account_id"], ops, ev))
            elif same_addr:
                new = same_addr[0][0]
                note = (f"[{self.today}] Not on Bellhaven website; same facility as {new['account_id']} "
                        f"({new['name']}). Marked duplicate by Bellhaven sync.")
                out.append(self._p("duplicate", f"Mark duplicate: {a['name']} -> {new['name']}",
                                   "Under Bellhaven in CRM, gone from the website, and another account holds the "
                                   "same address. No billing history to preserve.", "medium", None, a["account_id"],
                                   [self._patch(a, {"duplicate_of_account": new["account_id"], "status": "Inactive"}, note)], ev))
            else:
                status = config.NOT_ON_SITE_STATUS
                if status not in ("Needs Review", "Inactive"):
                    raise ValueError(f"NOT_ON_SITE_STATUS must be 'Needs Review' or 'Inactive', got {status!r}")
                base = (f"[{self.today}] Not found on the Bellhaven website (checked {len(self.locations)} "
                        "listed communities). No other CRM account at this address.")
                if status == "Needs Review":
                    note = base + " Needs a human to confirm closed, sold, or a website omission."
                    title = f"Flag for review: {a['name']}"
                    why = "I don't guess: status goes to Needs Review with a dated note; parent unchanged."
                else:
                    note = base + " Marked Inactive per NOT_ON_SITE_STATUS; reactivate if it reappears."
                    title = f"Inactivate: {a['name']}"
                    why = "NOT_ON_SITE_STATUS is Inactive: status goes to Inactive with a dated note; parent unchanged."
                out.append(self._p("needs_review", title,
                                   "Under Bellhaven in CRM but not on the website, and no evidence of where it went. " + why,
                                   "medium", None, a["account_id"],
                                   [self._patch(a, {"status": status}, note)], ev))
        return out

"""Thin client for the CRM sandbox API.

Learned by probing (no writes): PATCH/POST reject unknown fields with a 422 that lists the
mutable ones, reject bad status values, and reject a parent_id that does not exist. So the
server validates for us; this client still only sends fields from the mutable lists below.
"""
import requests

from . import config

ACCOUNT_FIELDS = ["name", "parent_id", "status", "note", "care_type", "phone", "billing_street",
                  "billing_city", "billing_state", "billing_zip", "chow_current_account",
                  "duplicate_of_account"]
CONTACT_FIELDS = ["name", "title", "email", "phone", "is_active", "account_id"]


class CRMError(Exception):
    """Any 4xx/5xx from the API, or a request this client refuses to send."""
    pass


class CRM:
    """Session with the bearer token. Reads page through everything; writes only send mutable fields."""
    def __init__(self, api_url=None, token=None):
        self.api = api_url or config.API_URL
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token or config.TOKEN}",
                               "Content-Type": "application/json"})

    def _req(self, method, path, **kw):
        """One HTTP call. Returns parsed JSON; raises CRMError on 4xx/5xx."""
        r = self.s.request(method, self.api + path, timeout=config.HTTP_TIMEOUT, **kw)
        if r.status_code >= 400:
            raise CRMError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json()

    def _all(self, path, **params):
        """Follow pagination (100 per page) until 'total' rows are read."""
        out, page = [], 1
        while True:
            d = self._req("GET", path, params={**params, "page": page, "page_size": 100})
            out += d["data"]
            if len(out) >= d["total"] or not d["data"]:
                return out
            page += 1

    def accounts(self, **params):
        """Every account (optional filters, e.g. zip=...)."""
        return self._all("/accounts", **params)

    def contacts(self, **params):
        """Every contact."""
        return self._all("/contacts", **params)

    def account(self, account_id):
        """One account, read fresh (used for stale checks just before a write)."""
        return self._req("GET", f"/accounts/{account_id}")

    def patch_account(self, account_id, fields):
        """PATCH an account. Only ACCOUNT_FIELDS may be sent."""
        bad = set(fields) - set(ACCOUNT_FIELDS)
        if bad:
            raise CRMError(f"refusing to send non-mutable fields {bad}")
        return self._req("PATCH", f"/accounts/{account_id}", json=fields)

    def create_account(self, fields):
        """POST a new account; returns it, including the new account_id."""
        bad = set(fields) - set(ACCOUNT_FIELDS)
        if bad:
            raise CRMError(f"refusing to send non-mutable fields {bad}")
        d = self._req("POST", "/accounts", json=fields)
        d = d.get("data", d) if isinstance(d, dict) else d
        if not d.get("account_id"):
            raise CRMError(f"create returned no account_id: {d}")
        return d

    def contact(self, contact_id):
        """One contact, read fresh (stale check before moving it)."""
        return self._req("GET", f"/contacts/{contact_id}")

    def patch_contact(self, contact_id, fields):
        """PATCH a contact (used to move it to the surviving account)."""
        bad = set(fields) - set(CONTACT_FIELDS)
        if bad:
            raise CRMError(f"refusing to send non-mutable fields {bad}")
        return self._req("PATCH", f"/contacts/{contact_id}", json=fields)

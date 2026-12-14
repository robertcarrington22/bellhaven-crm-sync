"""Execute one approved proposal against the CRM. Only the review app calls this.

Safety checks before every write:
  * stale check: re-read the account; if any field we are about to change no longer holds the
    value we saw when proposing, stop. The reviewer approved a change to *that* state, not this one.
  * SOP re-check on re-parents: if the account now has revenue AND open AR, refuse.
  * create check: if an account already exists at this address and zip, refuse (no double create).
Progress is saved after each op, so a failure halfway (create done, link not done) resumes
from the failed op on retry instead of creating a second account.
"""
from . import state
from .match import norm_street, sim, sop_protected
from . import config


class Stale(Exception):
    """The CRM changed since the proposal was made, or a safety check failed. Nothing was written for that op."""
    pass


def _check_expect(current, expect, label):
    """Raise Stale if any field no longer holds the value the proposal was built on."""
    for k, v in (expect or {}).items():
        if (current.get(k) or "") != (v or ""):
            raise Stale(f"{label}: {k} is now '{current.get(k)}', proposal expected '{v}'. Re-run the pipeline.")


def _resolve(v, saved):
    """Swap a "$new" placeholder for the id an earlier create op saved.

    Fails loudly if nothing was saved: sending None would blank a field in the CRM.
    """
    if not (isinstance(v, str) and v.startswith("$")):
        return v
    if v[1:] not in saved:
        raise ValueError(f"placeholder {v} has no saved id; the create step did not run first")
    return saved[v[1:]]


def execute(db, crm, fp):
    """Run every op of one proposal, in order, with the checks in the module docstring.

    Returns the saved progress ({"done", "saved", "log"}). Raises Stale when the CRM moved
    since the proposal was made; nothing is written for the op that tripped the check.
    """
    p = state.get(db, fp)
    if p["status"] not in ("pending", "error"):
        raise ValueError(f"proposal is {p['status']}")
    progress = (p.get("result") or {}).get("progress", {"done": 0, "saved": {}, "log": []})
    saved = progress["saved"]
    try:
        for i, op in enumerate(p["ops"]):
            if i < progress["done"]:
                continue
            fields = {k: _resolve(v, saved) for k, v in op["set"].items()}
            if op["op"] == "create_account":
                for a in crm.accounts(zip=fields["billing_zip"]):
                    if sim(norm_street(a.get("billing_street")), norm_street(fields["billing_street"])) >= config.ADDRESS_MATCH \
                            and not a.get("chow_current_account") and not a.get("duplicate_of_account") \
                            and a.get("parent_id") == fields.get("parent_id"):
                        raise Stale(f"an account already exists here under the same parent: {a['account_id']} {a['name']}")
                resp = crm.create_account(fields)
                saved[op.get("save_as", "new")] = resp["account_id"]
            elif op["op"] == "patch_account":
                cur = crm.account(op["account_id"])
                _check_expect(cur, op.get("expect"), op["account_id"])
                if op.get("sop_guard") and sop_protected(cur):
                    raise Stale(f"{op['account_id']} now has revenue {cur.get('lifetime_revenue')} and AR "
                                f"{cur.get('outstanding_ar')}; SOP forbids a direct re-parent. Re-run the pipeline.")
                if op.get("note_append"):
                    fields["note"] = ((cur.get("note") or "") + "\n" + op["note_append"]).strip()
                resp = crm.patch_account(op["account_id"], fields)
            elif op["op"] == "patch_contact":
                _check_expect(crm.contact(op["contact_id"]), op.get("expect"), op["contact_id"])
                resp = crm.patch_contact(op["contact_id"], fields)
            else:
                raise ValueError(f"unknown op {op['op']}")
            state.audit(db, fp, op["op"], {"op": op, "sent": fields}, resp)
            progress["done"] = i + 1
            progress["log"].append({"op": op["op"], "id": resp.get("account_id") or resp.get("contact_id")})
            state.set_status(db, fp, "error" if i + 1 < len(p["ops"]) else "applied",
                             result={"progress": progress})
    except Stale as e:
        state.set_status(db, fp, "stale" if progress["done"] == 0 else "error", note=str(e), result={"progress": progress})
        raise
    except Exception as e:
        state.set_status(db, fp, "error", note=str(e)[:500], result={"progress": progress})
        raise
    return progress

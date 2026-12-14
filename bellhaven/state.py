"""SQLite state: proposals, decisions, and an audit trail of every API write.

A proposal is keyed by its fingerprint (kind + target + desired values). Once a fingerprint is
approved, rejected, or applied it is never proposed again, so a daily re-run is safe: it only
adds genuinely new findings. A pending proposal that a later run no longer produces (someone
fixed it in the CRM by hand) is marked 'superseded' instead of lingering.
"""
import json
import sqlite3
import datetime as dt

from . import config

SCHEMA = """
create table if not exists runs (
  run_id integer primary key autoincrement, started_at text, finished_at text,
  locations integer, accounts integer, proposed integer, new integer, already_decided integer,
  superseded integer, warnings text, matches text);
create table if not exists proposals (
  fingerprint text primary key, run_id integer, kind text, title text, reason text,
  confidence text, location_slug text, account_id text, ops text, evidence text,
  status text default 'pending', created_at text, decided_at text, decision_note text,
  result text);
create table if not exists audit (
  id integer primary key autoincrement, ts text, fingerprint text, action text,
  request text, response text);
"""
DECIDED = ("approved", "rejected", "applied")


def now():
    """UTC timestamp string used everywhere in the DB."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def connect(path=None):
    """Open (and create if needed) the state DB. ':memory:' for tests."""
    path = path or config.STATE_DB
    if str(path) != ":memory:":
        from pathlib import Path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path))
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def record_run(db, proposals, n_locations, n_accounts, warnings, matches):
    """Store one run's proposals. New fingerprints are added as pending; decided ones are counted and
    skipped; pending ones get fresh evidence; ones no longer produced become superseded."""
    started = now()
    cur = db.execute("insert into runs(started_at, locations, accounts, proposed, warnings, matches) "
                     "values (?,?,?,?,?,?)", (started, n_locations, n_accounts, len(proposals),
                                              json.dumps(warnings), json.dumps(matches)))
    run_id = cur.lastrowid
    existing = {r["fingerprint"]: r["status"] for r in db.execute("select fingerprint, status from proposals")}
    new = decided = 0
    current = set()
    for p in proposals:
        fp = p["fingerprint"]
        current.add(fp)
        if fp in existing:
            if existing[fp] in DECIDED:
                decided += 1
            elif existing[fp] in ("superseded", "stale"):
                # Came back, or went stale and today's run still wants the same change against
                # today's CRM values: reopen it with fresh evidence and expect-values. It goes back
                # to 'pending', so a human approves it again against the new state.
                db.execute("update proposals set status='pending', run_id=?, evidence=?, ops=?, reason=?, title=?, "
                           "confidence=?, decision_note='reopened by run ' || ? where fingerprint=?",
                           (run_id, json.dumps(p["evidence"]), json.dumps(p["ops"]), p["reason"], p["title"],
                            p["confidence"], run_id, fp))
            else:  # pending: refresh evidence so the reviewer sees today's data.
                # 'error' (half applied) is left alone: its saved progress must not change.
                db.execute("update proposals set run_id=?, evidence=?, ops=?, reason=?, title=?, confidence=? "
                           "where fingerprint=? and status='pending'",
                           (run_id, json.dumps(p["evidence"]), json.dumps(p["ops"]), p["reason"], p["title"],
                            p["confidence"], fp))
            continue
        new += 1
        db.execute("insert into proposals(fingerprint, run_id, kind, title, reason, confidence, location_slug, "
                   "account_id, ops, evidence, status, created_at) values (?,?,?,?,?,?,?,?,?,?, 'pending', ?)",
                   (fp, run_id, p["kind"], p["title"], p["reason"], p["confidence"], p["location_slug"],
                    p["account_id"], json.dumps(p["ops"]), json.dumps(p["evidence"]), now()))
    gone = [r["fingerprint"] for r in db.execute("select fingerprint from proposals where status in ('pending','stale')")
            if r["fingerprint"] not in current]
    for fp in gone:
        db.execute("update proposals set status='superseded', decision_note='no longer produced by run ' || ? "
                   "where fingerprint=?", (run_id, fp))
    db.execute("update runs set finished_at=?, new=?, already_decided=?, superseded=? where run_id=?",
               (now(), new, decided, len(gone), run_id))
    db.commit()
    return {"run_id": run_id, "proposed": len(proposals), "new": new, "already_decided": decided,
            "superseded": len(gone)}


def get(db, fp):
    """One proposal as a dict with ops/evidence/result decoded, or None."""
    r = db.execute("select * from proposals where fingerprint=?", (fp,)).fetchone()
    if not r:
        return None
    d = dict(r)
    for k in ("ops", "evidence", "result"):
        d[k] = json.loads(d[k]) if d[k] else None
    return d


def all_proposals(db):
    """Every proposal, open ones first."""
    return [get(db, r["fingerprint"]) for r in db.execute(
        "select fingerprint from proposals order by case status when 'pending' then 0 when 'error' then 1 "
        "when 'stale' then 2 else 3 end, kind, title")]


def set_status(db, fp, status, note=None, result=None):
    """Record a decision or apply result. note/result are kept if not given."""
    db.execute("update proposals set status=?, decided_at=?, decision_note=coalesce(?, decision_note), "
               "result=coalesce(?, result) where fingerprint=?",
               (status, now(), note, json.dumps(result) if result is not None else None, fp))
    db.commit()


def audit(db, fp, action, request, response):
    """Log one API write: what was sent and what came back."""
    db.execute("insert into audit(ts, fingerprint, action, request, response) values (?,?,?,?,?)",
               (now(), fp, action, json.dumps(request), json.dumps(response)))
    db.commit()


def last_run(db):
    """Most recent run row, or None."""
    r = db.execute("select * from runs order by run_id desc limit 1").fetchone()
    return dict(r) if r else None

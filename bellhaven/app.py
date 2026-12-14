"""Local review app. Every CRM write happens here, and only after a human clicks Approve.

    python -m bellhaven.app        then open http://127.0.0.1:5050
"""
import json
import threading
import traceback
from html import escape as esc

from flask import Flask, redirect, render_template_string, request, url_for, flash

from . import config, state, pipeline
from .apply import execute, Stale
from .crm import CRM

app = Flask(__name__)
app.secret_key = "local-review-only"

# One write at a time. Flask serves requests on threads, so a double-click on Approve could
# otherwise run two creates side by side before either one lands in the CRM.
WRITE_LOCK = threading.Lock()

KIND_LABEL = {"create": "New account", "chow_create": "Change of ownership (new account)",
              "chow_pointer": "Change of ownership (link)", "reparent": "Re-parent", "rename": "Rename",
              "address_fix": "Address fix", "care_type": "Care type", "reactivate": "Reactivate",
              "duplicate": "Duplicate", "needs_review": "Not on website",
              "likely_match": "Likely match (address conflict)"}

ROWS = [("Name", "name", "name"), ("Street", "street", "billing_street"), ("City", "city", "billing_city"),
        ("State", "state", "billing_state"), ("Zip", "zip", "billing_zip"), ("Phone", "phone", "phone"),
        ("Care", "care_offerings", "care_type"), ("Parent", None, "parent_name"), ("Status", None, "status"),
        ("Revenue", None, "lifetime_revenue"), ("Open AR", None, "outstanding_ar"),
        ("Administrator / contacts", "administrator", "contacts"), ("Note", None, "note")]

PAGE = """
<!doctype html><html><head><meta charset="utf-8"><title>Bellhaven sync review</title>
<style>
body{font:14px/1.45 system-ui,Segoe UI,sans-serif;margin:0;background:#f5f5f2;color:#1d1d1b}
header{background:#1d1d1b;color:#fff;padding:14px 24px;display:flex;gap:24px;align-items:center;flex-wrap:wrap}
header h1{font-size:17px;margin:0} header .stat{opacity:.85} header a{color:#fff}
main{max-width:1150px;margin:0 auto;padding:18px 24px}
.filters a{margin-right:10px;color:#1d1d1b}.filters a.on{font-weight:700}
.card{background:#fff;border:1px solid #ddd;border-radius:8px;padding:14px 18px;margin:12px 0}
.card.applied,.card.rejected,.card.superseded{opacity:.62}
.top{display:flex;justify-content:space-between;gap:12px;align-items:baseline}
.title{font-weight:650;font-size:15px}
.tag{display:inline-block;font-size:11px;padding:2px 7px;border-radius:10px;background:#eee;margin-right:4px}
.tag.high{background:#d9f0dd}.tag.medium{background:#fbeccb}.tag.pending{background:#dde8fb}
.tag.applied{background:#c8ecd0}.tag.rejected{background:#f6d4d4}.tag.error,.tag.stale{background:#f9c6a6}
.reason{margin:6px 0 10px}
table{border-collapse:collapse;width:100%;font-size:13px;margin:6px 0}
td,th{border-bottom:1px solid #eee;padding:4px 8px;text-align:left;vertical-align:top}
th{width:150px;color:#666;font-weight:500} td.diff{background:#fff3c4}
.sop{background:#f3f0ff;border-left:3px solid #7b61ff;padding:6px 10px;margin:8px 0}
.flag{background:#fff0e6;border-left:3px solid #e8833a;padding:6px 10px;margin:6px 0}
details{margin:6px 0} pre{background:#f7f7f7;padding:8px;overflow:auto;font-size:12px}
form.dec{display:flex;gap:8px;margin-top:8px} form.dec input[type=text]{flex:1;padding:6px}
button{padding:6px 14px;border-radius:6px;border:1px solid #999;cursor:pointer;background:#fff}
button.ok{background:#1f7a3a;color:#fff;border-color:#1f7a3a} button.no{background:#fff;color:#a12;border-color:#a12}
.flash{padding:8px 12px;border-radius:6px;margin:8px 0;background:#e8f4ff}.flash.err{background:#fde2e2}
.muted{color:#777}
</style></head><body>
<header><h1>Bellhaven → CRM sync review</h1>
{% if run %}<span class="stat">Last run #{{run.run_id}} {{run.finished_at}} · {{run.locations}} website locations · {{run.accounts}} CRM accounts · {{run.new}} new / {{run.already_decided}} already decided</span>{% endif %}
<form method="post" action="{{url_for('run_now')}}" style="margin:0"><button>Run pipeline now</button></form>
<a href="{{url_for('audit')}}">Write log</a> <a href="{{url_for('matches')}}">All matches</a></header>
<main>
{% for cat, m in get_flashed_messages(with_categories=true) %}<div class="flash {{cat}}">{{m}}</div>{% endfor %}
{% if warnings %}<div class="flag"><b>Run warnings:</b> {{warnings|join('; ')}}</div>{% endif %}
<div class="filters">Status:
{% for s,n in counts %}<a class="{{'on' if s==sel else ''}}" href="?status={{s}}">{{s}} ({{n}})</a>{% endfor %}
<a class="{{'on' if sel=='all' else ''}}" href="?status=all">all</a></div>
{% for p in props %}
<div class="card {{p.status}}" id="{{p.fingerprint}}">
 <div class="top"><div class="title">{{p.title}}</div>
 <div><span class="tag">{{label[p.kind]}}</span><span class="tag {{p.confidence}}">{{p.confidence}}</span><span class="tag {{p.status}}">{{p.status}}</span></div></div>
 <div class="reason">{{p.reason}}</div>
 {% set ev = p.evidence %}
 {% if ev.sop %}<div class="sop"><b>SOP check</b> · current parent: {{ev.sop.current_parent}} · lifetime revenue: {{ev.sop.lifetime_revenue}} · outstanding AR: {{ev.sop.outstanding_ar}} ·
   {% if ev.sop.protected %}<b>both &gt; 0 → keep old account untouched, link via chow_current_account</b>{% else %}<b>not both &gt; 0 → direct change allowed</b>{% endif %}</div>{% endif %}
 {% for f in ev.flags or [] %}<div class="flag">{{f}}</div>{% endfor %}
 {{ compare(p)|safe }}
 {% if ev.near_misses %}<details><summary>{{ev.near_misses|length}} near miss(es) ruled out</summary>
  <table><tr><th>Account</th><th>Address</th><th>Parent</th><th>Scores</th></tr>
  {% for n in ev.near_misses %}<tr><td>{{n.account.name}}<br><span class="muted">{{n.account.account_id}}</span></td><td>{{n.account.billing_street}}, {{n.account.billing_city}} {{n.account.billing_state}} {{n.account.billing_zip}}</td><td>{{n.account.parent_name}}</td><td>street {{n.scores.street_sim}} · name {{n.scores.name_sim}}</td></tr>{% endfor %}</table></details>{% endif %}
 {% if ev.survivor_rule %}<div class="muted">Survivor rule: {{ev.survivor_rule}}.</div>{% endif %}
 <details><summary>Exact API calls on approve</summary><pre>{{ ops_text(p) }}</pre></details>
 {% if p.decision_note %}<div class="muted">Note: {{p.decision_note}}</div>{% endif %}
 {% if p.result and p.result.progress %}<div class="muted">Writes: {% for l in p.result.progress.log %}{{l.op}} → {{crm_link(l.id)|safe}} {% endfor %}</div>{% endif %}
 <div class="muted">{% if p.account_id %}CRM: {{crm_link(p.account_id)|safe}} · {% endif %}{% if ev.website and ev.website.url %}<a href="{{ev.website.url}}" target="_blank">website page</a> · {% endif %}id {{p.fingerprint}}</div>
 {% if p.status in ('pending','error','stale') %}
 <form class="dec" method="post" action="{{url_for('decide', fp=p.fingerprint)}}">
  <input type="text" name="note" placeholder="Reviewer note (optional)">
  {% if p.status != 'stale' %}<button class="ok" name="d" value="approve">{{ 'Retry' if p.status=='error' else 'Approve & write' }}</button>{% endif %}
  <button class="no" name="d" value="reject">Reject</button></form>{% endif %}
 {% if p.status == 'rejected' %}<form class="dec" method="post" action="{{url_for('decide', fp=p.fingerprint)}}">
  <button name="d" value="reopen">Reopen (undo reject)</button></form>{% endif %}
</div>
{% else %}<p class="muted">Nothing here.</p>{% endfor %}
</main></body></html>
"""


def crm_link(account_id):
    """Link to the read-only CRM browser page for an account (opens in a new tab)."""
    if not account_id:
        return ""
    aid = esc(str(account_id))
    return f'<a target="_blank" href="{config.BASE_URL}/crm/{config.TOKEN}/accounts/{aid}">{aid}</a>'


def _fmt(v):
    """Render one table cell. Scraped website text is untrusted, so everything is HTML-escaped."""
    if isinstance(v, list):
        return esc("; ".join(map(str, v))) or "—"
    return "—" if v in (None, "") else esc(str(v))


def compare(p):
    """Side-by-side table (website vs CRM accounts) for a card; differing cells are highlighted."""
    ev = p["evidence"]
    cols = []
    if ev.get("website") and "name" in ev["website"]:
        cols.append(("Website", ev["website"], "site"))
    if ev.get("survivor"):
        cols.append(("CRM survivor (kept)", ev["survivor"]["account"], "crm"))
    if ev.get("duplicate"):
        cols.append(("CRM duplicate (retired)", ev["duplicate"]["account"], "crm"))
    if ev.get("crm"):
        cols.append(("CRM account", ev["crm"]["account"], "crm"))
    for x in ev.get("same_address_elsewhere", []):
        cols.append(("Same address, other account", x["account"], "crm"))
    if not cols:
        return ""
    site = ev.get("website") if ev.get("website") and "name" in ev["website"] else None
    html = ["<table><tr><th></th>" + "".join(f"<th>{c[0]}</th>" for c in cols) + "</tr>"]
    for label, skey, ckey in ROWS:
        vals = [(c[1].get(skey) if c[2] == "site" else c[1].get(ckey)) if (skey if c[2] == "site" else ckey) else None
                for c in cols]
        if all(v in (None, "", []) for v in vals):
            continue
        cells = []
        for c, v in zip(cols, vals):
            diff = (site and c[2] == "crm" and skey and label not in ("Care", "Phone", "Administrator / contacts")
                    and str(site.get(skey) or "").lower() != str(v or "").lower())
            cells.append(f'<td class="{"diff" if diff else ""}">{_fmt(v)}</td>')
        html.append(f"<tr><th>{label}</th>{''.join(cells)}</tr>")
    if ev.get("website", {}).get("notices"):
        html.append(f"<tr><th>Website notice</th><td colspan={len(cols)}>{_fmt(ev['website']['notices'])}</td></tr>")
    if ev.get("website", {}).get("found_on"):
        html.append(f"<tr><th>Found on</th><td colspan={len(cols)}>{_fmt(ev['website']['found_on'])}</td></tr>")
    if ev.get("website", {}).get("searched"):
        html.append(f"<tr><th>Website</th><td colspan={len(cols)}>{_fmt(ev['website']['searched'])}</td></tr>")
    return "".join(html) + "</table>"


def ops_text(p):
    """The exact API calls approving this card will make, as readable text."""
    lines = []
    for op in p["ops"]:
        if op["op"] == "create_account":
            lines.append("POST /api/v1/accounts " + json.dumps(op["set"], indent=1))
        elif op["op"] == "patch_account":
            body = dict(op["set"])
            if op.get("note_append"):
                body["note"] = "<existing note> + " + op["note_append"]
            lines.append(f"PATCH /api/v1/accounts/{op['account_id']} " + json.dumps(body, indent=1)
                         + (f"\n  only if current values still = {json.dumps(op['expect'])}" if op.get("expect") else "")
                         + ("\n  and only if SOP still allows a direct re-parent" if op.get("sop_guard") else ""))
        else:
            lines.append(f"PATCH /api/v1/contacts/{op['contact_id']} " + json.dumps(op["set"]))
    return "\n\n".join(lines).replace('"$new"', '"<id returned by the POST above>"')


@app.route("/")
def index():
    """Proposal list, filtered by ?status= (default pending)."""
    db = state.connect()
    props = state.all_proposals(db)
    sel = request.args.get("status", "pending")
    order = ["pending", "error", "stale", "applied", "rejected", "superseded"]
    counts = [(s, sum(1 for p in props if p["status"] == s)) for s in order]
    counts = [c for c in counts if c[1] or c[0] == "pending"]
    shown = props if sel == "all" else [p for p in props if p["status"] == sel]
    run = state.last_run(db)
    warnings = json.loads(run["warnings"]) if run and run["warnings"] else []
    return render_template_string(PAGE, props=shown, counts=counts, sel=sel, run=run, warnings=warnings,
                                  label=KIND_LABEL, compare=compare, ops_text=ops_text, crm_link=crm_link)


@app.post("/p/<fp>")
def decide(fp):
    """Approve (runs apply.execute under WRITE_LOCK), Reject, or Reopen one proposal."""
    db = state.connect()
    p = state.get(db, fp)
    note = request.form.get("note") or None
    if request.form["d"] == "reopen":
        state.set_status(db, fp, "pending", note="reopened by reviewer")
        flash(f"Reopened: {p['title']}.")
    elif request.form["d"] == "reject":
        state.set_status(db, fp, "rejected", note=note or "rejected by reviewer")
        flash(f"Rejected: {p['title']}. It will not be proposed again.")
    else:
        try:
            with WRITE_LOCK:
                prog = execute(db, CRM(), fp)
            if note:
                db.execute("update proposals set decision_note=? where fingerprint=?", (note, fp)); db.commit()
            flash(f"Approved and written: {p['title']} ({', '.join(l['op'] + ' ' + str(l['id']) for l in prog['log'])})")
        except Stale as e:
            flash(f"Not written, CRM changed since the proposal: {e}", "err")
        except Exception as e:
            traceback.print_exc()
            flash(f"Write failed: {e}", "err")
    return redirect(url_for("index", status=request.args.get("status", "pending")))


@app.post("/run")
def run_now():
    """Run the read-only pipeline from the browser."""
    try:
        s = pipeline.run()
        flash(f"Run #{s['run_id']}: {s['proposed']} proposals found, {s['new']} new, "
              f"{s['already_decided']} already decided (not re-proposed), {s['superseded']} superseded, "
              f"{s['clean_matches']} locations match with no change.")
    except Exception as e:
        traceback.print_exc()
        flash(f"Run failed: {e}", "err")
    return redirect(url_for("index"))


@app.route("/audit")
def audit():
    """Every API write the app has made, newest first."""
    db = state.connect()
    rows = db.execute("select a.*, p.title from audit a left join proposals p using(fingerprint) order by id desc").fetchall()
    body = "".join(f"<tr><td>{r['ts']}</td><td>{_fmt(r['title'])}</td><td>{r['action']}</td>"
                   f"<td><pre>{_fmt(json.dumps(json.loads(r['request'])['sent']))}</pre></td>"
                   f"<td><pre>{_fmt(r['response'][:400])}</pre></td></tr>"
                   for r in rows)
    return (f"<!doctype html><meta charset=utf-8><body style='font:13px system-ui;margin:20px'>"
            f"<a href='/'>← back</a><h2>Write log ({len(rows)} API writes)</h2><table border=1 cellpadding=4 "
            f"style='border-collapse:collapse'><tr><th>When</th><th>Proposal</th><th>Op</th><th>Sent</th>"
            f"<th>Response</th></tr>{body}</table>")


@app.route("/matches")
def matches():
    """How every website location was classified in the last run."""
    db = state.connect()
    run = state.last_run(db)
    ms = json.loads(run["matches"]) if run else []
    body = "".join(f"<tr><td>{_fmt(m['name'])}</td><td>{crm_link(m.get('account_id'))} {_fmt(m.get('crm_name', ''))}</td>"
                   f"<td>{_fmt(m['result'])}</td><td>{m.get('scores', {}).get('street_sim', '')}</td>"
                   f"<td>{m.get('scores', {}).get('name_sim', '')}</td></tr>" for m in ms)
    return (f"<!doctype html><meta charset=utf-8><body style='font:13px system-ui;margin:20px'>"
            f"<a href='/'>← back</a><h2>Every website location, last run</h2><table border=1 cellpadding=4 "
            f"style='border-collapse:collapse'><tr><th>Website</th><th>CRM account</th><th>Result</th>"
            f"<th>Street sim</th><th>Name sim</th></tr>{body}</table>")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=config.REVIEW_PORT, debug=False)

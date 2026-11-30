"""Local review app. Nothing is written to the CRM until a reviewer clicks Approve.

Run:  CRM_TOKEN=... python app.py   →  http://localhost:5000
"""
import datetime as dt
import json
import os
import threading

from flask import Flask, redirect, render_template_string, request, url_for

import crm

PROPOSALS = "data/proposals.json"
DECISIONS = "data/decisions.json"
CRM_BROWSER = os.environ.get("CRM_BROWSER_URL", "")  # e.g. the CRM browser link from the exercise page
lock = threading.Lock()
app = Flask(__name__)


def load(path, default):
    return json.load(open(path)) if os.path.exists(path) else default


def save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, path)


def execute(actions):
    """Run a proposal's actions in order. `$new` is replaced with the id of the account created earlier."""
    refs, log = {}, []
    for a in actions:
        fields = {k: (refs.get(v[1:], v) if isinstance(v, str) and v.startswith("$") else v)
                  for k, v in a["fields"].items()}
        if a["op"] == "create":
            res = crm.create(fields)
            new_id = res.get("account_id") or (res.get("data") or {}).get("account_id")
            if not new_id:
                raise RuntimeError(f"create returned no account_id: {res}")
            refs[a["ref"]] = new_id
            log.append(f"created {new_id}")
        elif a["op"] == "patch":
            crm.patch(a["account_id"], fields)
            log.append(f"patched {a['account_id']}: {', '.join(fields)}")
    return log


TEMPLATE = r"""
<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bellhaven CRM Review</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Lora:wght@500;600&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{
  --burgundy:#37171a; --burgundy-2:#5a2a2f; --yellow:#fafa64; --cream:#f8f4ea; --cream-2:#f0e9d9;
  --line:#e1ded4; --raspberry:#ca3051; --ink:#1f2937; --muted:#6b6259; --white:#fff; --green:#1f7a4d;
}
*{box-sizing:border-box}
body{margin:0;background:var(--cream);color:var(--ink);font:15px/1.55 Inter,system-ui,sans-serif}
a{color:inherit}
.top{background:var(--burgundy);color:var(--cream)}
.top-in{max-width:1080px;margin:0 auto;padding:18px 24px;display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
.brand{font-family:Lora,serif;font-size:22px;font-weight:600;letter-spacing:-.01em}
.brand span{background:var(--yellow);color:var(--burgundy);border-radius:6px;padding:0 8px;margin-left:6px}
.tabs a{color:var(--cream);text-decoration:none;margin-left:6px;padding:8px 16px;border-radius:999px;font-weight:500;font-size:14px}
.tabs a.on{background:var(--yellow);color:var(--burgundy)}
.tabs a:not(.on):hover{background:var(--burgundy-2)}
.hero{background:var(--burgundy);padding:8px 0 56px}
.hero-in{max-width:1080px;margin:0 auto;padding:0 24px}
.hero h1{font-family:Lora,serif;font-weight:500;color:var(--cream);font-size:34px;margin:8px 0 4px;letter-spacing:-.015em}
.hero p{color:#d9cfc4;margin:0;max-width:62ch}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;max-width:1080px;margin:-36px auto 0;padding:0 24px}
.stat{background:var(--white);border:1px solid var(--line);border-radius:16px;padding:16px 20px}
.stat b{display:block;font-family:Lora,serif;font-size:30px;font-weight:600;color:var(--burgundy);line-height:1.1}
.stat small{color:var(--muted);font-size:13px}
main{max-width:1080px;margin:0 auto;padding:24px 24px 80px}
.flash{border-radius:12px;padding:12px 16px;margin-bottom:16px;background:#e8f4ec;border:1px solid #b9dcc6;color:#174d33;font-weight:500}
.flash.err{background:#fbe9ed;border-color:#efb3c1;color:#8a1730}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin:4px 0 18px}
.chip{text-decoration:none;font-size:13px;font-weight:500;padding:7px 14px;border-radius:999px;border:1px solid var(--line);background:var(--white)}
.chip.on{background:var(--burgundy);color:var(--cream);border-color:var(--burgundy)}
.chip i{font-style:normal;opacity:.6;margin-left:4px}
.card{background:var(--white);border:1px solid var(--line);border-radius:18px;padding:20px 22px;margin:0 0 14px;transition:box-shadow .15s}
.card:hover{box-shadow:0 6px 24px rgba(55,23,26,.08)}
.head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.card h3{font-family:Lora,serif;font-weight:600;font-size:19px;margin:6px 0 2px;color:var(--burgundy)}
.why{color:var(--muted);font-size:13.5px;margin:0}
.id{font:12px ui-monospace,Menlo,monospace;color:var(--muted);white-space:nowrap}
.tag{display:inline-block;font-size:11px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;padding:3px 10px;border-radius:999px}
.t-chow{background:#fbe1e7;color:#8a1730}.t-reparent{background:#fff7b8;color:#5b4a00}
.t-duplicate{background:#efe6f5;color:#5a2a78}.t-new_location{background:#dff2e7;color:#17583a}
.t-not_on_website{background:#f0e9d9;color:#5a3b1c}.t-update{background:#e8eef9;color:#1e3a6e}
.sop{margin-top:12px;background:#fdf3f5;border:1px solid #f1c6d1;border-left:4px solid var(--raspberry);border-radius:10px;padding:10px 14px;font-size:14px}
.sop b{color:var(--raspberry)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:14px}
.box{background:var(--cream);border-radius:12px;padding:12px 14px;font-size:14px}
.box h4{margin:0 0 6px;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.box ul{margin:0;padding-left:18px}.box li{margin:3px 0}
table{width:100%;border-collapse:collapse;font-size:14px}
td,th{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line)}
th{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:600}
td.old{color:#9b3a4c;text-decoration:line-through;text-decoration-thickness:1px}
td.new{color:var(--green);font-weight:600}
details{margin-top:10px}
summary{cursor:pointer;font-size:13px;color:var(--muted);font-weight:500}
pre{background:#2a1214;color:#f3e9dc;border-radius:10px;padding:12px;font-size:12px;overflow:auto;white-space:pre-wrap}
form.act{display:flex;gap:10px;align-items:center;margin-top:16px;flex-wrap:wrap}
.btn{font:600 14px Inter,sans-serif;border-radius:999px;padding:10px 22px;cursor:pointer;border:1.5px solid transparent}
.approve{background:var(--yellow);color:var(--burgundy);border-color:var(--burgundy)}
.approve:hover{background:#eded3f}
.reject{background:transparent;color:var(--burgundy);border-color:var(--line)}
.reject:hover{border-color:var(--raspberry);color:var(--raspberry)}
.reason{flex:1;min-width:200px;border:1px solid var(--line);border-radius:999px;padding:10px 16px;font:14px Inter,sans-serif;background:var(--cream)}
.reason:focus{outline:2px solid var(--yellow);border-color:var(--burgundy)}
.empty{text-align:center;padding:60px 20px;background:var(--white);border:1px dashed var(--line);border-radius:18px}
.empty h2{font-family:Lora,serif;color:var(--burgundy)}
.hist{display:flex;gap:12px;align-items:center;justify-content:space-between}
.pill-ok{background:#dff2e7;color:#17583a}.pill-no{background:#fbe1e7;color:#8a1730}
@media(max-width:760px){.stats{grid-template-columns:1fr 1fr}.grid{grid-template-columns:1fr}.hero h1{font-size:26px}}
</style></head><body>
<div class="top"><div class="top-in">
  <div class="brand">Bellhaven<span>CRM Review</span></div>
  <nav class="tabs"><a href="{{url_for('index')}}" class="{{'on' if show!='decided'}}">Review queue</a><a href="{{url_for('index', show='decided')}}" class="{{'on' if show=='decided'}}">History</a></nav>
</div></div>
<div class="hero"><div class="hero-in">
  <h1>{{ 'Decision history' if show=='decided' else 'Proposed ownership changes' }}</h1>
  <p>Each card compares the Bellhaven website to your CRM. Nothing is written until you approve it.</p>
</div></div>
<div class="stats">
  <div class="stat"><b>{{pending_total}}</b><small>Awaiting review</small></div>
  <div class="stat"><b>{{approved}}</b><small>Approved &amp; written</small></div>
  <div class="stat"><b>{{rejected}}</b><small>Rejected</small></div>
  <div class="stat"><b>{{confident}}</b><small>Confident matches (no change)</small></div>
</div>
<main>
{% if msg %}<div class="flash {{'err' if 'ERROR' in msg}}">{{msg}}</div>{% endif %}
{% if show == 'decided' %}
  {% for k, d in decided.items()|reverse %}
  <div class="card"><div class="hist">
    <div><span class="tag t-{{d.type}}">{{labels.get(d.type, d.type)}}</span><h3>{{d.title}}</h3>
    {% if d.reason %}<p class="why">Reason: {{d.reason}}</p>{% endif %}</div>
    <div style="text-align:right"><span class="tag {{'pill-ok' if d.decision=='approved' else 'pill-no'}}">{{d.decision}}</span><div class="id" style="margin-top:6px">{{d.at.replace('T',' ')}}</div></div>
  </div>{% if d.log %}<details><summary>API log</summary><pre>{{d.log|join('\n')}}</pre></details>{% endif %}</div>
  {% else %}<div class="empty"><h2>No decisions yet</h2><p>Approve or reject items in the review queue.</p></div>{% endfor %}
{% else %}
  <div class="chips">
    <a class="chip {{'on' if not cur}}" href="{{url_for('index')}}">All<i>{{pending_total}}</i></a>
    {% for t, n in type_counts.items() %}<a class="chip {{'on' if cur==t}}" href="{{url_for('index', type=t)}}">{{labels.get(t,t)}}<i>{{n}}</i></a>{% endfor %}
  </div>
  {% for p in pending %}
  <div class="card" id="{{p.key}}">
    <div class="head">
      <div><span class="tag t-{{p.type}}">{{labels.get(p.type, p.type)}}</span>
        <h3>{{p.title}}</h3><p class="why">{{explain.get(p.type,'')}}</p></div>
      {% if p.account %}<div class="id">{{p.account.account_id}}</div>{% endif %}
    </div>
    {% for e in p.evidence if e.startswith('SOP') %}<div class="sop"><b>Billing SOP</b> · {{e[5:]}}</div>{% endfor %}
    <div class="grid">
      <div class="box"><h4>Evidence</h4><ul>{% for e in p.evidence if not e.startswith('SOP') %}<li>{{e}}</li>{% endfor %}</ul></div>
      <div class="box"><h4>{{ 'Proposed changes' if p.changes else 'Current CRM record' if p.account else 'New account' }}</h4>
        {% if p.changes %}<table><tr><th>Field</th><th>CRM today</th><th>Proposed</th></tr>
          {% for f, v in p.changes.items() %}<tr><td>{{f}}</td><td class="old">{{v[0] or '—'}}</td><td class="new">{{v[1]}}</td></tr>{% endfor %}</table>
        {% elif p.account %}<table>{% for f in ['name','parent_name','billing_street','billing_city','billing_zip','status','lifetime_revenue','outstanding_ar'] %}<tr><td>{{f}}</td><td>{{p.account[f] if p.account[f] not in (None,'') else '—'}}</td></tr>{% endfor %}</table>
        {% else %}<table>{% for f, v in p.actions[0].fields.items() if f!='note' %}<tr><td>{{f}}</td><td class="new">{{v}}</td></tr>{% endfor %}</table>{% endif %}
      </div>
    </div>
    <details><summary>Exact API calls on approve</summary><pre>{% for a in p.actions %}{{ 'POST /accounts' if a.op=='create' else 'PATCH /accounts/' ~ a.account_id }}  {{a.fields|tojson}}
{% endfor %}</pre></details>
    <form class="act" method="post" action="{{url_for('decide')}}">
      <input type="hidden" name="key" value="{{p.key}}"><input type="hidden" name="type" value="{{cur or ''}}">
      <button class="btn approve" name="decision" value="approved">✓ Approve &amp; write</button>
      <button class="btn reject" name="decision" value="rejected">Reject</button>
      <input class="reason" name="reason" placeholder="Reason (optional, saved to history)">
    </form>
  </div>
  {% else %}<div class="empty"><h2>All caught up</h2><p>No pending proposals. Re-runs won't re-propose decided items.</p></div>{% endfor %}
{% endif %}
</main></body></html>
"""


LABELS = {"chow": "Change of ownership", "reparent": "Re-parent", "duplicate": "Duplicate",
          "new_location": "New location", "not_on_website": "Not on website", "update": "Data fix"}
EXPLAIN = {
    "chow": "Has revenue AND outstanding AR, so the old account is preserved and linked to a new account via chow_current_account.",
    "reparent": "Website lists this as Bellhaven but the CRM parent is wrong. No billing hold, so the existing account moves.",
    "duplicate": "Another CRM account is the same facility. This copy is marked Inactive and pointed at the survivor.",
    "new_location": "Listed on the Bellhaven website with no CRM account at that address. A new account will be created.",
    "not_on_website": "Under Bellhaven in the CRM but no longer on the website. Flagged for follow-up.",
    "update": "Matched by address. Name or address in the CRM is outdated.",
}


@app.route("/")
def index():
    props = load(PROPOSALS, [])
    decided = load(DECISIONS, {})
    actionable = [p for p in props if p["actions"] and p["key"] not in decided]
    type_counts = {}
    for p in actionable:
        type_counts[p["type"]] = type_counts.get(p["type"], 0) + 1
    cur = request.args.get("type") or ""
    shown = [p for p in actionable if p["type"] == cur] if cur else actionable
    return render_template_string(
        TEMPLATE, pending=shown, pending_total=len(actionable), decided=decided, type_counts=type_counts, cur=cur,
        approved=sum(1 for d in decided.values() if d["decision"] == "approved"),
        rejected=sum(1 for d in decided.values() if d["decision"] == "rejected"),
        confident=sum(1 for p in props if not p["actions"]), labels=LABELS, explain=EXPLAIN,
        show=request.args.get("show"), msg=request.args.get("msg"))


@app.route("/decide", methods=["POST"])
def decide():
    key, decision = request.form["key"], request.form["decision"]
    with lock:
        props = {p["key"]: p for p in load(PROPOSALS, [])}
        decided = load(DECISIONS, {})
        p = props.get(key)
        if not p or key in decided:
            return redirect(url_for("index", msg="Already decided"))
        rec = {"type": p["type"], "title": p["title"], "decision": decision,
               "reason": request.form.get("reason", ""), "at": dt.datetime.now().isoformat(timespec="seconds"),
               "actions": p["actions"]}
        if decision == "approved":
            try:
                rec["log"] = execute(p["actions"])
            except Exception as e:  # don't record a decision if the write failed
                return redirect(url_for("index", msg=f"ERROR applying {p['title']}: {e}"))
        decided[key] = rec
        save(DECISIONS, decided)
    return redirect(url_for("index", type=request.form.get("type") or None, msg=f"{decision.upper()}: {p['title']}" + (f" — {'; '.join(rec.get('log', []))}" if rec.get("log") else "")))


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 5050)), debug=False)

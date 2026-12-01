"""Local review app. Nothing is written to the CRM until a reviewer clicks Approve.

Run:  CRM_TOKEN=... python app.py   →  http://localhost:5000
"""
import datetime as dt
import json
import os
import threading

from flask import Flask, redirect, render_template_string, request, url_for

import crm
import verify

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


def previously_created(key):
    """Accounts an earlier, since-undone approval of this proposal created (and Undo deactivated)."""
    ids = []
    for u in load("data/undo_log.json", []):
        if u.get("key") == key:
            o = u.get("original") or {}
            ids = o.get("created") or [l.split()[1] for l in o.get("log", []) if l.startswith("created ")] or ids
    return list(ids)


def execute(actions, reuse=None):
    """Run a proposal's actions in order. `$new` is replaced with the id of the account created earlier.
    If this proposal was approved before and undone, reactivate that account instead of creating a second copy."""
    refs, log, created, reuse = {}, [], [], list(reuse or [])
    for a in actions:
        fields = {k: (refs.get(v[1:], v) if isinstance(v, str) and v.startswith("$") else v)
                  for k, v in a["fields"].items()}
        if a["op"] == "create" and reuse:
            new_id = reuse.pop(0)
            crm.patch(new_id, fields)  # fields include status Active + a fresh note
            refs[a["ref"]] = new_id
            created.append(new_id)
            log.append(f"reactivated {new_id} (created by an earlier, undone approval)")
        elif a["op"] == "create":
            res = crm.create(fields)
            new_id = res.get("account_id") or (res.get("data") or {}).get("account_id")
            if not new_id:
                raise RuntimeError(f"create returned no account_id: {res}")
            refs[a["ref"]] = new_id
            created.append(new_id)
            log.append(f"created {new_id}")
        elif a["op"] == "patch":
            crm.patch(a["account_id"], fields)
            log.append(f"patched {a['account_id']}: {', '.join(fields)}")
    return log, created


def snapshot_before(actions):
    """Current CRM values of every field a proposal will PATCH, so the change can be undone later."""
    before = {}
    for a in actions:
        if a["op"] == "patch":
            acc = crm.get_account(a["account_id"])
            acc = acc.get("data", acc) if isinstance(acc.get("data"), dict) else acc
            before.setdefault(a["account_id"], {}).update({f: acc.get(f, "") for f in a["fields"]})
    return before


def before_values(rec):
    """Old values to restore on undo. Older decisions fall back to the CRM snapshot taken before any writes."""
    if rec.get("before"):
        return rec["before"]
    snap = {a["account_id"]: a for a in load("data/crm_snapshot.json", [])}
    out = {}
    for a in rec["actions"]:
        if a["op"] == "patch":
            if a["account_id"] not in snap:
                raise RuntimeError(f"no saved 'before' values for {a['account_id']}")
            out.setdefault(a["account_id"], {}).update({f: snap[a["account_id"]].get(f, "") for f in a["fields"]})
    return out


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
.stat .back{display:inline-block;margin-top:8px;font-size:12.5px;font-weight:600;padding:5px 12px;border-radius:999px;background:var(--yellow);color:var(--burgundy)}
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
.t-confident_match{background:#dff2e7;color:#17583a}.t-not_on_website{background:#f0e9d9;color:#5a3b1c}.t-update{background:#e8eef9;color:#1e3a6e}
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
.done{border-radius:18px;padding:26px 28px;margin-bottom:16px;background:#dff2e7;border:1px solid #b9dcc6;color:#174d33}
.done.todo{background:#fff7b8;border-color:#ece27a;color:#5b4a00}
.done h2{font-family:Lora,serif;font-size:28px;margin:0 0 6px}
.done .nums{display:flex;gap:28px;flex-wrap:wrap;margin-top:14px}.done .nums b{display:block;font-family:Lora,serif;font-size:26px}
.done .nums small{font-size:12.5px;opacity:.8}
.checks{list-style:none;padding:0;margin:0;font:13px ui-monospace,Menlo,monospace}.checks li{padding:4px 0;border-bottom:1px solid var(--line)}
.hist{display:flex;gap:12px;align-items:center;justify-content:space-between}
.pill-ok{background:#dff2e7;color:#17583a}.pill-no{background:#fbe1e7;color:#8a1730}
@media(max-width:760px){.stats{grid-template-columns:1fr 1fr}.grid{grid-template-columns:1fr}.hero h1{font-size:26px}}
</style></head><body>
<div class="top"><div class="top-in">
  <div class="brand">Bellhaven<span>CRM Review</span></div>
  <nav class="tabs"><a href="{{url_for('index')}}" class="{{'on' if show not in ('decided','check')}}">Review queue</a><a href="{{url_for('index', show='decided')}}" class="{{'on' if show=='decided'}}">History</a><a href="{{url_for('index', show='check')}}" class="{{'on' if show=='check'}}">Final check</a></nav>
</div></div>
<div class="hero"><div class="hero-in">
  <h1>{{ 'Final CRM check' if show=='check' else 'Decision history' if show=='decided' else 'Confident matches' if show=='confident' else 'Proposed ownership changes' }}</h1>
  <p>Each card compares the Bellhaven website to your CRM. Nothing is written until you approve it.</p>
</div></div>
<div class="stats">
  <a class="stat" style="text-decoration:none" href="{{url_for('index')}}"><b>{{pending_total}}</b><small>Awaiting review →</small>{% if show in ('decided','confident','check') %}<span class="back">← Back to review list</span>{% endif %}</a>
  <a class="stat" style="text-decoration:none" href="{{url_for('index', show='decided', f='approved')}}"><b>{{approved}}</b><small>Approved &amp; written →</small></a>
  <a class="stat" style="text-decoration:none" href="{{url_for('index', show='decided', f='rejected')}}"><b>{{rejected}}</b><small>Rejected →</small></a>
  <a class="stat" style="text-decoration:none" href="{{url_for('index', show='confident')}}"><b>{{confident}}</b><small>Confident matches (no change) →</small></a>
</div>
<main>
{% if msg %}<div class="flash {{'err' if 'ERROR' in msg}}">{{msg}}</div>{% endif %}
{% if show == 'check' %}
  {% if vr.error %}<div class="flash err">Could not run the check: {{vr.error}}</div>
  {% else %}
  {% set complete = not vr.failures and not vr.undecided %}
  <div class="done {{'' if complete else 'todo'}}">
    <h2>{{ 'Review complete ✓' if complete else 'Not complete yet' }}</h2>
    <p style="margin:0">{{ 'The live CRM matches the Bellhaven website and follows the billing SOP.' if complete else 'The live CRM still has items to fix. See the list below.' }}</p>
    <div class="nums">
      <div><b>{{vr.correct}}/{{vr.total}}</b><small>website locations correct</small></div>
      <div><b>{{vr.bellhaven_active}}</b><small>active Bellhaven accounts</small></div>
      <div><b>{{vr.undecided}}</b><small>undecided</small></div>
      <div><b>{{vr.rejected}}</b><small>rejected</small></div>
      <div><b>{{vr.failures|length}}</b><small>SOP / data problems</small></div>
      <div><b>{{vr.records}}</b><small>CRM records (nothing deleted)</small></div>
    </div>
  </div>
  {% if vr.problems %}<div class="card"><h3>To fix</h3><ul class="checks">{% for l in vr.problems %}<li>{{l}}</li>{% endfor %}</ul></div>{% endif %}
  <div class="card"><h3>Checks passed ({{vr.ok|length}})</h3><p class="why">Billing SOP on every parent change, change-of-ownership links, and duplicate pointers, read from the live CRM.</p>
    <details><summary>Show all</summary><ul class="checks">{% for l in vr.ok %}<li>{{l}}</li>{% endfor %}</ul></details></div>
  {% endif %}
{% elif show == 'decided' %}
  <div class="chips">
    <a class="chip {{'on' if not hf}}" href="{{url_for('index', show='decided')}}">All<i>{{decided|length}}</i></a>
    <a class="chip {{'on' if hf=='approved'}}" href="{{url_for('index', show='decided', f='approved')}}">Approved &amp; written<i>{{approved}}</i></a>
    <a class="chip {{'on' if hf=='rejected'}}" href="{{url_for('index', show='decided', f='rejected')}}">Rejected<i>{{rejected}}</i></a>
  </div>
  {% set ns = namespace(n=0) %}
  {% for k, d in decided.items()|reverse if not hf or d.decision == hf %}{% set ns.n = ns.n + 1 %}
  <div class="card"><div class="hist">
    <div><span class="tag t-{{d.type}}">{{labels.get(d.type, d.type)}}</span><h3>{{d.title}}</h3>
    {% if d.reason %}<p class="why">Reason: {{d.reason}}</p>{% endif %}</div>
    <div style="text-align:right"><span class="tag {{'pill-ok' if d.decision=='approved' else 'pill-no'}}">{{d.decision}}</span><div class="id" style="margin-top:6px">{{d.at.replace('T',' ')}}</div></div>
  </div>
  {% if d.decision == 'approved' %}
  <div class="box" style="margin-top:12px"><h4>What was written to the CRM</h4><table>
    <tr><th>Call</th><th>Fields</th></tr>
    {% for a in d.actions %}<tr><td>{{ 'POST new account' if a.op=='create' else 'PATCH ' ~ a.account_id }}</td><td>{% for f, v in a.fields.items() if f != 'note' %}<b>{{f}}</b>: {% if d.before and a.account_id in d.before %}<span style="color:#9b3a4c;text-decoration:line-through">{{d.before[a.account_id].get(f) or '—'}}</span> → {% endif %}<span style="color:#1f7a4d">{{v}}</span>{% if not loop.last %}<br>{% endif %}{% endfor %}</td></tr>{% endfor %}
  </table></div>{% endif %}
  {% if d.log %}<details><summary>API log</summary><pre>{{d.log|join('\n')}}</pre></details>{% endif %}
  <form class="act" method="post" action="{{url_for('undo')}}" onsubmit="return confirm('{{ 'Revert this change in the CRM and put it back in the queue?' if d.decision=='approved' else 'Put this back in the queue?' }}')">
    <input type="hidden" name="key" value="{{k}}">
    <button class="btn reject">↺ {{ 'Undo & reopen' if d.decision=='approved' else 'Reopen' }}</button>
    {% if d.decision=='approved' %}<span class="why">Restores the old values in the CRM{% if d.actions|selectattr('op','equalto','create')|list %}; the created account is marked Inactive (no delete in the API){% endif %}.</span>{% endif %}
  </form>
  </div>
  {% endfor %}
  {% if ns.n == 0 %}<div class="empty"><h2>Nothing here yet</h2><p>Approve or reject items in the review queue.</p></div>{% endif %}
{% else %}
  {% if show == 'confident' %}<div class="flash">These website locations already match a correct CRM account under Bellhaven, so there's nothing to approve. Shown here so you can spot-check the evidence.</div>{% else %}
  <div class="chips">
    <a class="chip {{'on' if not cur}}" href="{{url_for('index')}}">All<i>{{pending_total}}</i></a>
    {% for t, n in type_counts.items() %}<a class="chip {{'on' if cur==t}}" href="{{url_for('index', type=t)}}">{{labels.get(t,t)}}<i>{{n}}</i></a>{% endfor %}
  </div>{% endif %}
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
    {% if show != 'confident' %}<details><summary>Exact API calls on approve</summary><pre>{% for a in p.actions %}{{ 'POST /accounts' if a.op=='create' else 'PATCH /accounts/' ~ a.account_id }}  {{a.fields|tojson}}
{% endfor %}</pre></details>
    <form class="act" method="post" action="{{url_for('decide')}}">
      <input type="hidden" name="key" value="{{p.key}}"><input type="hidden" name="type" value="{{cur or ''}}">
      <button class="btn approve" name="decision" value="approved">✓ Approve &amp; write</button>
      <button class="btn reject" name="decision" value="rejected">Reject</button>
      <input class="reason" name="reason" placeholder="Reason (optional, saved to history)">
    </form>{% endif %}
  </div>
  {% else %}<div class="empty"><h2>All caught up</h2><p>No pending proposals. Re-runs won't re-propose decided items.</p>{% if show != 'confident' %}<p style="margin-top:18px"><a class="btn approve" style="text-decoration:none;display:inline-block" href="{{url_for('index', show='check')}}">Run final CRM check →</a></p>{% endif %}</div>{% endfor %}
{% endif %}
</main>
<script>
// One click per decision: lock the card's buttons while the CRM write runs, so a slow API can't cause double submits.
document.querySelectorAll('form[action$="/decide"]').forEach(f => f.addEventListener('submit', e => {
  const b = e.submitter; if (f.dataset.busy) { e.preventDefault(); return; }
  f.dataset.busy = 1;
  if (b) { const h = document.createElement('input'); h.type = 'hidden'; h.name = b.name; h.value = b.value; f.appendChild(h);
           b.textContent = b.value === 'approved' ? 'Writing to CRM…' : 'Saving…'; }
  f.querySelectorAll('button').forEach(x => x.disabled = true);
}));
</script></body></html>
"""


LABELS = {"chow": "Change of ownership", "reparent": "Re-parent", "duplicate": "Duplicate",
          "new_location": "New location", "not_on_website": "Not on website", "update": "Data fix",
          "confident_match": "Confident match"}
EXPLAIN = {
    "confident_match": "Same address, name, care type and Bellhaven parent as the website. Nothing to change.",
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
    vr = {}
    if request.args.get("show") == "check":
        try:
            vr = verify.run()
        except Exception as e:
            vr = {"error": str(e)}
    if request.args.get("show") == "confident":
        shown = [p for p in props if not p["actions"]]
    return render_template_string(
        TEMPLATE, pending=shown, pending_total=len(actionable), decided=decided, type_counts=type_counts, cur=cur,
        approved=sum(1 for d in decided.values() if d["decision"] == "approved"),
        rejected=sum(1 for d in decided.values() if d["decision"] == "rejected"),
        confident=sum(1 for p in props if not p["actions"]), labels=LABELS, explain=EXPLAIN, vr=vr,
        show=request.args.get("show"), msg=request.args.get("msg"), hf=request.args.get("f", ""))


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
               "actions": p["actions"], "proposal": p}
        if decision == "approved":
            try:
                rec["before"] = snapshot_before(p["actions"])
                rec["log"], rec["created"] = execute(p["actions"], reuse=previously_created(key))
            except Exception as e:  # don't record a decision if the write failed
                return redirect(url_for("index", msg=f"ERROR applying {p['title']}: {e}"))
        decided[key] = rec
        save(DECISIONS, decided)
    return redirect(url_for("index", type=request.form.get("type") or None, msg=f"{decision.upper()}: {p['title']}" + (f" — {'; '.join(rec.get('log', []))}" if rec.get("log") else "")))


@app.route("/undo", methods=["POST"])
def undo():
    """Reopen a decision. For approved items, first revert the CRM: restore old field values and,
    since the API has no delete, mark any account the approval created as Inactive."""
    key = request.form["key"]
    with lock:
        decided = load(DECISIONS, {})
        rec = decided.get(key)
        if not rec:
            return redirect(url_for("index", show="decided", msg="Nothing to undo"))
        log = []
        if rec["decision"] == "approved":
            try:
                for aid, fields in before_values(rec).items():
                    crm.patch(aid, fields)
                    log.append(f"restored {aid}: {', '.join(fields)}")
                created = rec.get("created") or [l.split()[1] for l in rec.get("log", []) if l.startswith("created ")]
                for cid in created:
                    crm.patch(cid, {"status": "Inactive", "note": f"{dt.date.today()}: approval reverted in review app; account created in error, do not use."})
                    log.append(f"deactivated created account {cid}")
            except Exception as e:
                return redirect(url_for("index", show="decided", msg=f"ERROR undoing {rec['title']}: {e}"))
        props = load(PROPOSALS, [])
        if not any(p["key"] == key for p in props):
            props.append(rec.get("proposal") or {"key": key, "type": rec["type"], "title": rec["title"],
                                                 "evidence": ["Reopened from history."], "actions": rec["actions"]})
            save(PROPOSALS, props)
        audit = load("data/undo_log.json", [])
        audit.append({"key": key, "undone_at": dt.datetime.now().isoformat(timespec="seconds"), "original": rec, "revert_log": log})
        save("data/undo_log.json", audit)
        del decided[key]
        save(DECISIONS, decided)
    return redirect(url_for("index", msg=f"REOPENED: {rec['title']}" + (f" — {'; '.join(log)}" if log else "") + ". It is back in the queue."))


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 5050)), debug=False)

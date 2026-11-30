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


TEMPLATE = """
<!doctype html><html><head><meta charset="utf-8"><title>Bellhaven CRM Review</title>
<style>
body{font-family:-apple-system,system-ui,sans-serif;margin:0;background:#f5f5f2;color:#222}
header{background:#2E5D50;color:#fff;padding:14px 24px;display:flex;gap:24px;align-items:baseline}
header a{color:#fff} main{max-width:1100px;margin:0 auto;padding:20px}
.card{background:#fff;border:1px solid #ddd;border-radius:6px;padding:14px 18px;margin:12px 0}
.type{font-size:11px;font-weight:700;text-transform:uppercase;padding:2px 8px;border-radius:3px;background:#eee}
.chow{background:#fde2c8}.reparent{background:#dbe8ff}.duplicate{background:#f3d9f7}.new_location{background:#d7f5dc}
.not_on_website{background:#ffe0e0}.update{background:#fff3c4}.confident_match{background:#e6e6e6}
ul{margin:6px 0;padding-left:20px;font-size:14px} li{margin:2px 0}
table{border-collapse:collapse;font-size:13px;margin:6px 0} td,th{border:1px solid #ddd;padding:3px 8px;text-align:left}
td.old{color:#a33;text-decoration:line-through} td.new{color:#185;font-weight:600}
pre{background:#f7f7f7;padding:8px;font-size:12px;white-space:pre-wrap}
button{font-size:14px;padding:6px 16px;border-radius:4px;border:0;cursor:pointer;margin-right:6px}
.ok{background:#2E7D32;color:#fff}.no{background:#C62828;color:#fff}
.filters a{margin-right:12px} .flash{background:#e8f5e9;border:1px solid #9c9;padding:10px;border-radius:4px}
.err{background:#fdecea;border-color:#e99}
details summary{cursor:pointer;color:#555;font-size:13px}
</style></head><body>
<header><b>Bellhaven CRM Review</b>
<span>{{pending|length}} pending · {{decided|length}} decided · {{confident}} confident matches (no change)</span>
<a href="{{url_for('index', show='decided')}}">History</a><a href="{{url_for('index')}}">Queue</a></header>
<main>
{% if msg %}<div class="flash {{'err' if 'ERROR' in msg}}">{{msg}}</div>{% endif %}
{% if show == 'decided' %}
  <h2>Decision history</h2>
  {% for k, d in decided.items() %}
  <div class="card"><span class="type {{d.type}}">{{d.type}}</span> <b>{{d.title}}</b> — <b>{{d.decision}}</b> {{d.at}}
  {% if d.reason %}<br><i>Reason: {{d.reason}}</i>{% endif %}{% if d.log %}<pre>{{d.log|join('\n')}}</pre>{% endif %}</div>
  {% endfor %}
{% else %}
  <div class="filters">Filter: <a href="{{url_for('index')}}">all</a>
  {% for t in types %}<a href="{{url_for('index', type=t)}}">{{t}}</a>{% endfor %}</div>
  {% for p in pending %}
  <div class="card" id="{{p.key}}">
    <span class="type {{p.type}}">{{p.type.replace('_',' ')}}</span> <b>{{p.title}}</b>
    {% if p.account %}<span style="color:#888;font-size:12px"> · {{p.account.account_id}}
      {% if crm_browser %}· <a href="{{crm_browser}}" target="_blank">open CRM</a>{% endif %}</span>{% endif %}
    <ul>{% for e in p.evidence %}<li>{{e}}</li>{% endfor %}</ul>
    {% if p.changes %}<table><tr><th>Field</th><th>Current CRM</th><th>Proposed</th></tr>
      {% for f, v in p.changes.items() %}<tr><td>{{f}}</td><td class="old">{{v[0] or '∅'}}</td><td class="new">{{v[1]}}</td></tr>{% endfor %}</table>{% endif %}
    {% if p.account %}<details><summary>Current CRM record</summary><pre>{{p.account|tojson(indent=2)}}</pre></details>{% endif %}
    <details {% if p.type in ('chow','duplicate','new_location','not_on_website') %}open{% endif %}><summary>API calls on approve</summary><pre>{% for a in p.actions %}{{a.op.upper()}} {{a.account_id or '/accounts'}} {{a.fields|tojson}}
{% endfor %}</pre></details>
    <form method="post" action="{{url_for('decide')}}" style="margin-top:8px">
      <input type="hidden" name="key" value="{{p.key}}">
      <button class="ok" name="decision" value="approved">Approve</button>
      <button class="no" name="decision" value="rejected">Reject</button>
      <input name="reason" placeholder="reason (optional)" size="40">
    </form>
  </div>
  {% else %}<p>Queue is empty. 🎉</p>{% endfor %}
{% endif %}
</main></body></html>
"""


@app.route("/")
def index():
    props = load(PROPOSALS, [])
    decided = load(DECISIONS, {})
    actionable = [p for p in props if p["actions"] and p["key"] not in decided]
    types = sorted({p["type"] for p in actionable})
    if request.args.get("type"):
        actionable = [p for p in actionable if p["type"] == request.args["type"]]
    return render_template_string(TEMPLATE, pending=actionable, decided=decided, types=types,
                                  confident=sum(1 for p in props if not p["actions"]),
                                  show=request.args.get("show"), msg=request.args.get("msg"),
                                  crm_browser=CRM_BROWSER)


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
    return redirect(url_for("index", msg=f"{decision.upper()}: {p['title']}" + (f" — {'; '.join(rec.get('log', []))}" if rec.get("log") else "")))


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 5050)), debug=False)

"""Audit the LIVE CRM end state.

1. Billing SOP: no account with revenue AND outstanding AR had its parent changed; every CHOW'd account
   is otherwise untouched and points at an active account at the same address under a different parent.
2. Duplicates point at an existing account and are Inactive.
3. Completeness: re-running the matcher against the live CRM finds nothing left to fix
   (anything still flagged is either undecided or was deliberately rejected).

Run:  CRM_TOKEN=... python verify.py
"""
import json
import os

import crm
import match

SNAPSHOT = "data/crm_snapshot.json"  # CRM as it was before any writes


def run():
    """Return a dict with ok/problems lines and summary counts (used by the app and the CLI)."""
    problems, ok = [], []

    def check(cond, good, bad):
        (ok if cond else problems).append(good if cond else bad)

    before = {a["account_id"]: a for a in json.load(open(SNAPSHOT))}
    live = crm.all_accounts()
    by_id = {a["account_id"]: a for a in live}
    decisions = json.load(open("data/decisions.json")) if os.path.exists("data/decisions.json") else {}

    # --- 1. SOP on parent changes ---
    for a in live:
        b = before.get(a["account_id"])
        if b and b["parent_id"] != a["parent_id"]:
            blocked = b["lifetime_revenue"] > 0 and b["outstanding_ar"] > 0
            check(not blocked,
                  f"SOP ok   re-parent {a['name']}: rev ${b['lifetime_revenue']:,.0f}, AR ${b['outstanding_ar']:,.0f}",
                  f"SOP FAIL {a['name']} was re-parented but has revenue AND AR (should be CHOW)")

    # --- 1b. CHOW accounts preserved + linked correctly ---
    for a in live:
        if not a.get("chow_current_account"):
            continue
        b = before.get(a["account_id"], {})
        changed = [k for k in b if k not in ("chow_current_account", "updated_at") and b[k] != a.get(k)]
        check(not changed, f"CHOW ok   {a['name']}: old account otherwise untouched",
              f"CHOW FAIL {a['name']}: old account fields changed {changed} (must be left exactly as is)")
        tgt = by_id.get(a["chow_current_account"])
        check(bool(tgt), f"CHOW ok   {a['name']} → {tgt['name'] if tgt else '?'} ({tgt['parent_name'] if tgt else ''})",
              f"CHOW FAIL {a['name']}: chow_current_account {a['chow_current_account']} does not exist")
        if tgt:
            same_addr = match.address_match({"address": a["billing_street"], "zip": a["billing_zip"],
                                             "city": a["billing_city"], "state": a["billing_state"]}, tgt)[0]
            check(same_addr and tgt["parent_id"] != a["parent_id"] and tgt["status"] == "Active",
                  f"CHOW ok   new account is Active, same address, different parent",
                  f"CHOW FAIL {a['name']}: new account address/parent/status looks wrong")

    # --- 2. Duplicates ---
    for a in live:
        if a.get("duplicate_of_account"):
            tgt = by_id.get(a["duplicate_of_account"])
            check(bool(tgt) and a["status"] == "Inactive" and not (tgt or {}).get("duplicate_of_account"),
                  f"DUP ok   {a['name']} → {tgt['name'] if tgt else '?'}",
                  f"DUP FAIL {a['name']}: target missing/chained or status not Inactive")

    # --- 3. Completeness: what would the matcher still propose? ---
    locations = json.load(open("data/locations.json"))
    built = match.build(locations, live, with_contacts=False)  # contacts are evidence only; skip the extra API calls
    remaining = [p for p in built if p["type"] != "confident_match"]
    rejected = {k for k, d in decisions.items() if d["decision"] == "rejected"}
    undecided = [p for p in remaining if p["key"] not in decisions]
    for p in remaining:
        if p["key"] in rejected:
            ok.append(f"NOTE     still differs but you rejected it: {p['title']}")
    for p in undecided:
        problems.append(f"TODO     not yet decided: {p['title']}")
    confident = sum(1 for p in built if p["type"] == "confident_match")
    bh_active = sum(1 for a in live if a["parent_id"] == crm.BELLHAVEN_PARENT and a["status"] == "Active"
                    and not a.get("chow_current_account") and not a.get("duplicate_of_account"))
    return {"ok": ok, "problems": problems, "failures": [p for p in problems if not p.startswith("TODO")], "correct": confident, "total": len(locations),
            "undecided": len(undecided), "rejected": len(rejected), "records": len(live),
            "bellhaven_active": bh_active}


def main():
    r = run()
    print("\n".join(r["ok"]))
    print("\n" + ("\n".join(r["problems"]) if r["problems"] else "No problems found."))
    print(f"\nSummary: {r['correct']}/{r['total']} website locations correct in CRM · "
          f"{r['undecided']} undecided · {r['rejected']} rejected · {len(r['problems'])} problems")


if __name__ == "__main__":
    main()

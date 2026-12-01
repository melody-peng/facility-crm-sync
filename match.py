"""Match scraped Bellhaven locations to CRM accounts and emit review proposals.

Output: data/proposals.json. Proposals whose key already appears in
data/decisions.json (approved or rejected) are never re-proposed, and because
approved changes are reflected in the live CRM, a re-run naturally finds no diff.
"""
import datetime as dt
import json
import os
import re

from rapidfuzz import fuzz

import crm
from crm import BELLHAVEN_PARENT

TODAY = dt.date.today().isoformat()
DECISIONS = "data/decisions.json"

ABBR = {
    "rd": "road", "st": "street", "ave": "avenue", "av": "avenue", "dr": "drive", "blvd": "boulevard",
    "ln": "lane", "pk": "pike", "pke": "pike", "ct": "court", "pl": "place", "hwy": "highway",
    "n": "north", "s": "south", "e": "east", "w": "west", "nw": "northwest", "ne": "northeast",
    "sw": "southwest", "se": "southeast",
}
CARE_MAP = {
    "assisted living": "Assisted Living",
    "memory support": "Memory Care",
    "short-term rehabilitation & nursing": "Skilled Nursing",
    "independent living": "Independent Living",
}


def norm_street(s):
    toks = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split()
    return " ".join(ABBR.get(t, t) for t in toks)


def norm_name(s):
    s = (s or "").lower().replace("&", " and ")
    s = re.sub(r"\brehab\b", "rehabilitation", s)
    s = re.sub(r"\bcentre\b", "center", s)
    s = re.sub(r"\bhealth care\b", "healthcare", s)
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())


def street_number(s):
    m = re.match(r"\s*(\d+)\b", s or "")
    return m.group(1) if m else None


def is_po_box(s):
    return bool(re.match(r"\s*p\.?\s*o\.?\s*box", s or "", re.I))


def address_match(loc, acc):
    """Return (matched: bool, reason) comparing website address to CRM billing address."""
    if is_po_box(acc["billing_street"]):
        return False, "CRM address is a PO Box"
    n1, n2 = street_number(loc["address"]), street_number(acc["billing_street"])
    if not n1 or n1 != n2:
        return False, ""
    sim = fuzz.token_sort_ratio(norm_street(loc["address"]), norm_street(acc["billing_street"]))
    same_zip = loc["zip"] == acc["billing_zip"]
    same_city = loc["city"].lower() == (acc["billing_city"] or "").lower() and loc["state"] == acc["billing_state"]
    if sim >= 85 and (same_zip or same_city):
        return True, f"street match ({sim:.0f}%), {'zip' if same_zip else 'city/state'} match"
    return False, ""


def candidates(loc, accounts):
    out = []
    for a in accounts:
        if a["parent_id"] == "" and a["name"].endswith("(Parent Account)"):
            continue
        ok, why = address_match(loc, a)
        name_sim = fuzz.token_sort_ratio(norm_name(loc["name"]), norm_name(a["name"]))
        same_city = loc["city"].lower() == (a["billing_city"] or "").lower() and loc["state"] == a["billing_state"]
        if ok:
            out.append((a, f"Address: {why}; name similarity {name_sim:.0f}%"))
        elif name_sim >= 90 and same_city:
            out.append((a, f"Name similarity {name_sim:.0f}% in same city ({why or 'address differs'})"))
    return out


def resolve(acc, by_id):
    """Follow duplicate_of / chow pointers to the current account of record."""
    seen = set()
    while acc and acc["account_id"] not in seen:
        seen.add(acc["account_id"])
        nxt = acc.get("duplicate_of_account") or acc.get("chow_current_account")
        if not nxt or nxt not in by_id:
            return acc
        acc = by_id[nxt]
    return acc


def survivor_rank(loc, a):
    return (
        a["parent_id"] == BELLHAVEN_PARENT,
        a["lifetime_revenue"] > 0,
        a["status"] == "Active",
        fuzz.ratio(loc["address"].lower(), (a["billing_street"] or "").lower())
        + fuzz.ratio(loc["name"].lower(), a["name"].lower()),
    )


def acct_summary(a):
    return {k: a.get(k) for k in ("account_id", "name", "parent_name", "billing_street", "billing_city",
                                  "billing_state", "billing_zip", "care_type", "status", "lifetime_revenue",
                                  "outstanding_ar", "chow_current_account", "duplicate_of_account", "note")}


def website_fields(loc):
    care = [CARE_MAP.get(c.lower(), c) for c in loc["care_offerings"]]
    return {
        "name": loc["name"], "billing_street": loc["address"], "billing_city": loc["city"],
        "billing_state": loc["state"], "billing_zip": loc["zip"], "care_type": care[0] if care else "",
        "phone": loc.get("phone", ""),
    }


def field_diffs(loc, a):
    w = website_fields(loc)
    diffs = {}
    if norm_name(a["name"]) != norm_name(w["name"]) or a["name"] != w["name"]:
        diffs["name"] = w["name"]
    addr_differs = (is_po_box(a["billing_street"]) or norm_street(a["billing_street"]) != norm_street(w["billing_street"])
                    or a["billing_zip"] != w["billing_zip"] or (a["billing_city"] or "").lower() != w["billing_city"].lower()
                    or a["billing_state"] != w["billing_state"])
    if addr_differs:
        for k in ("billing_street", "billing_city", "billing_state", "billing_zip"):
            if a[k] != w[k]:
                diffs[k] = w[k]
    care_set = {CARE_MAP.get(c.lower(), c) for c in loc["care_offerings"]}
    if care_set and a["care_type"] not in care_set:
        diffs["care_type"] = w["care_type"]
    return diffs


def build(locations, accounts, with_contacts=True):
    by_id = {a["account_id"]: a for a in accounts}
    parents = {a["account_id"]: a["name"] for a in accounts if a["name"].endswith("(Parent Account)")}
    proposals, matched_ids = [], set()

    for loc in locations:
        site_ev = (f"Website: {loc['name']} — {loc['address']}, {loc['city']}, {loc['state']} {loc['zip']} "
                   f"— {', '.join(loc['care_offerings'])} ({loc['url']})")
        cands = candidates(loc, accounts)
        # collapse accounts that already point elsewhere (previously decided duplicates / CHOWs)
        resolved = {}
        for a, why in cands:
            matched_ids.add(a["account_id"])
            r = resolve(a, by_id)
            matched_ids.add(r["account_id"])
            resolved.setdefault(r["account_id"], (r, why))
        live = [(a, w) for a, w in resolved.values() if not a.get("duplicate_of_account")]

        if not live:
            core = lambda n: " ".join(t for t in norm_name(n).split() if t not in ("bellhaven", "of", "at", "the"))
            near = [a for a in accounts if core(loc["name"]) and core(a["name"]) and not a["name"].endswith("(Parent Account)")
                    and fuzz.token_set_ratio(core(loc["name"]), core(a["name"])) >= 90]
            ev = [site_ev, "No CRM account found at this address (street number + street + zip/city)."]
            for a in near:
                ev.append(f"Not matched — similar name but different location: {a['name']} @ {a['billing_street']}, "
                          f"{a['billing_city']}, {a['billing_state']} (parent: {a['parent_name'] or 'none'})")
            proposals.append({
                "key": f"new:{loc['slug']}", "type": "new_location", "title": f"Create account: {loc['name']}",
                "location": loc, "evidence": ev,
                "actions": [{"op": "create", "ref": "new", "fields": {**website_fields(loc), "parent_id": BELLHAVEN_PARENT,
                             "status": "Active", "note": f"Created {TODAY} from Bellhaven website ({loc['url']})."}}],
            })
            continue

        live.sort(key=lambda t: survivor_rank(loc, t[0]), reverse=True)
        surv, surv_why = live[0]
        ev = [site_ev, f"Matched CRM account {surv['name']} ({surv['account_id']}): {surv_why}"]
        cs = crm.contacts(surv["account_id"]) if with_contacts else []
        if cs:
            ev.append("Contacts: " + "; ".join(f"{c['name']} <{c['email']}>" for c in cs))

        # duplicates
        for loser, why in live[1:]:
            proposals.append({
                "key": f"dup:{loser['account_id']}", "type": "duplicate",
                "title": f"Mark duplicate: {loser['name']} → {surv['name']}",
                "location": loc, "account": acct_summary(loser), "survivor": acct_summary(surv),
                "evidence": [site_ev, f"Same facility as surviving account {surv['name']} ({surv['account_id']}, parent: {surv['parent_name'] or 'none'}). {why}",
                             f"Loser parent: {loser['parent_name'] or 'none'}." + (" About page: Bellhaven acquired Harborview (2025) and Cedar Trail communities (2026) — pre-acquisition records are stale." if loser["parent_id"] != BELLHAVEN_PARENT else " Both under Bellhaven — straight duplicate record."),
                             f"Survivor chosen by: Bellhaven parent > has billing history > Active > closest name/address."],
                "actions": [{"op": "patch", "account_id": loser["account_id"], "fields": {
                    "duplicate_of_account": surv["account_id"], "status": "Inactive",
                    "note": (loser["note"] + " | " if loser["note"] else "") +
                            f"{TODAY}: duplicate of {surv['account_id']} ({loc['name']}, {loc['address']}). Parent left unchanged to preserve history."}}],
            })

        diffs = field_diffs(loc, surv)
        if surv["parent_id"] != BELLHAVEN_PARENT:
            old_parent = surv["parent_name"] or "no parent"
            rev, ar = surv["lifetime_revenue"], surv["outstanding_ar"]
            if rev > 0 and ar > 0:
                new_fields = {**website_fields(loc), "parent_id": BELLHAVEN_PARENT, "status": "Active",
                              "note": f"{TODAY}: CHOW from {old_parent}. Prior account {surv['account_id']} preserved for billing."}
                proposals.append({
                    "key": f"chow:{surv['account_id']}", "type": "chow",
                    "title": f"CHOW: {surv['name']} ({old_parent} → Bellhaven)",
                    "location": loc, "account": acct_summary(surv),
                    "evidence": ev + [f"Current parent: {old_parent}. Website lists it as a Bellhaven community.",
                                      f"SOP: lifetime_revenue ${rev:,.0f} > 0 AND outstanding_ar ${ar:,.0f} > 0 → do NOT re-parent. "
                                      "Create new account under Bellhaven and set chow_current_account on old account."],
                    "actions": [{"op": "create", "ref": "new", "fields": new_fields},
                                {"op": "patch", "account_id": surv["account_id"], "fields": {"chow_current_account": "$new"}}],
                })
                continue
            diffs["parent_id"] = BELLHAVEN_PARENT
            ev.append(f"Current parent: {old_parent}. SOP check: revenue ${rev:,.0f}, AR ${ar:,.0f} → "
                      "not both > 0, so re-parent existing account directly.")

        if diffs:
            note_bits = []
            if "parent_id" in diffs:
                note_bits.append(f"re-parented from {surv['parent_name'] or 'no parent'} to Bellhaven")
            if "name" in diffs:
                note_bits.append(f"renamed from '{surv['name']}'")
            if any(k.startswith("billing_") for k in diffs):
                note_bits.append(f"address was '{surv['billing_street']}, {surv['billing_city']} {surv['billing_zip']}'")
            diffs["note"] = (surv["note"] + " | " if surv["note"] else "") + f"{TODAY}: " + "; ".join(note_bits or ["synced from website"])
            ptype = "reparent" if "parent_id" in diffs else "update"
            proposals.append({
                "key": f"fix:{surv['account_id']}", "type": ptype,
                "title": f"{'Re-parent' if ptype == 'reparent' else 'Fix'}: {surv['name']}",
                "location": loc, "account": acct_summary(surv), "evidence": ev,
                "changes": {k: [surv.get(k, ""), v] for k, v in diffs.items() if k != "note"},
                "actions": [{"op": "patch", "account_id": surv["account_id"], "fields": diffs}],
            })
        else:
            proposals.append({"key": f"ok:{surv['account_id']}", "type": "confident_match",
                              "title": f"Confident match: {surv['name']}", "location": loc,
                              "account": acct_summary(surv), "evidence": ev, "actions": []})

    # Bellhaven-parented accounts that are no longer on the website
    for a in accounts:
        if a["parent_id"] != BELLHAVEN_PARENT or a["account_id"] in matched_ids:
            continue
        if a.get("duplicate_of_account") or a.get("chow_current_account") or a["status"] == "Inactive":
            continue
        ev = [f"CRM: {a['name']} @ {a['billing_street']}, {a['billing_city']}, {a['billing_state']} {a['billing_zip']} is under Bellhaven",
              "No matching community on the Bellhaven website (directory, homepage, or direct slug)."]
        others = [o for o in accounts if o["account_id"] != a["account_id"] and address_match(
            {"address": a["billing_street"], "zip": a["billing_zip"], "city": a["billing_city"], "state": a["billing_state"]}, o)[0]]
        cs = crm.contacts(a["account_id"]) if with_contacts else []
        if cs:
            ev.append("Contacts: " + "; ".join(f"{c['name']} <{c['email']}>" for c in cs))
        if others:
            new = others[0]
            ev.append(f"Another account exists at the same address: {new['name']} ({new['account_id']}) under "
                      f"{new['parent_name'] or 'no parent'} → facility appears to have changed ownership.")
            rev, ar = a["lifetime_revenue"], a["outstanding_ar"]
            if rev > 0 and ar > 0:
                ev.append(f"SOP: revenue ${rev:,.0f} and AR ${ar:,.0f} both > 0 → leave old account as-is, point "
                          f"chow_current_account at the existing new-owner account (no need to create a second one).")
                actions = [{"op": "patch", "account_id": a["account_id"], "fields": {"chow_current_account": new["account_id"]}}]
                ptype, title = "chow", f"CHOW: {a['name']} → {new['name']} ({new['parent_name']})"
            else:
                ev.append(f"SOP: revenue ${rev:,.0f}, AR ${ar:,.0f} → no billing hold; mark old record as duplicate of the new-owner account.")
                actions = [{"op": "patch", "account_id": a["account_id"], "fields": {
                    "duplicate_of_account": new["account_id"], "status": "Inactive",
                    "note": f"{TODAY}: no longer on Bellhaven site; facility now {new['name']} ({new['account_id']})."}}]
                ptype, title = "duplicate", f"Sold: {a['name']} → {new['name']}"
        else:
            ev.append("No other CRM account at this address and no evidence of a new owner → flag for human follow-up "
                      "rather than guess a parent or deactivate.")
            actions = [{"op": "patch", "account_id": a["account_id"], "fields": {
                "status": "Needs Review",
                "note": (a["note"] + " | " if a["note"] else "") + f"{TODAY}: not listed on Bellhaven website; possibly sold or closed — verify ownership."}}]
            ptype, title = "not_on_website", f"Not on website: {a['name']}"
        proposals.append({"key": f"gone:{a['account_id']}", "type": ptype, "title": title,
                          "account": acct_summary(a), "evidence": ev, "actions": actions})
    return proposals


def main():
    with open("data/locations.json") as f:
        locations = json.load(f)
    accounts = crm.all_accounts()
    decisions = json.load(open(DECISIONS)) if os.path.exists(DECISIONS) else {}
    props = build(locations, accounts)
    pending = [p for p in props if p["key"] not in decisions]
    for p in pending:
        p["generated"] = TODAY
    with open("data/proposals.json", "w") as f:
        json.dump(pending, f, indent=2)
    counts = {}
    for p in pending:
        counts[p["type"]] = counts.get(p["type"], 0) + 1
    print(f"{len(pending)} proposals ({len(props) - len(pending)} already decided): {counts}")


if __name__ == "__main__":
    main()

import os

import requests

BASE = os.environ.get("CRM_BASE", "https://analyst-assessment-production.up.railway.app/api/v1")
TOKEN = os.environ.get("CRM_TOKEN", "")
BELLHAVEN_PARENT = "0015QAPLGS3FVYEEEM"


def _h():
    if not TOKEN:
        raise SystemExit("Set CRM_TOKEN env var")
    return {"Authorization": f"Bearer {TOKEN}"}


def all_accounts():
    out, page = [], 1
    while True:
        r = requests.get(f"{BASE}/accounts", headers=_h(), params={"page": page, "page_size": 100}, timeout=30)
        r.raise_for_status()
        data = r.json()["data"]
        out += data
        if len(data) < 100:
            return out
        page += 1


def get_account(aid):
    r = requests.get(f"{BASE}/accounts/{aid}", headers=_h(), timeout=30)
    r.raise_for_status()
    return r.json()


def contacts(aid):
    r = requests.get(f"{BASE}/contacts", headers=_h(), params={"account_id": aid}, timeout=30)
    r.raise_for_status()
    return r.json()["data"]


def patch(aid, fields):
    r = requests.patch(f"{BASE}/accounts/{aid}", headers=_h(), json=fields, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"PATCH {aid} failed {r.status_code}: {r.text}")
    return r.json()


def create(fields):
    r = requests.post(f"{BASE}/accounts", headers=_h(), json=fields, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"POST failed {r.status_code}: {r.text}")
    return r.json()

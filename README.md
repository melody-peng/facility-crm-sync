# Bellhaven → CRM Ownership Sync

## How to run
```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
export CRM_TOKEN=<token>
.venv/bin/python run_pipeline.py      # scrape + match → data/proposals.json
.venv/bin/python app.py               # review UI at http://localhost:5050
.venv/bin/python verify.py            # audit the LIVE CRM: billing SOP + nothing left undecided
```
`scrape.py` pulls the website, `match.py` builds proposals, `app.py` is the review UI (the only code that writes to the CRM), `crm.py` is the API client, and `.github/workflows/daily-sync.yml` / `cron.txt` hold the schedule.

## Matching approach
1. **Scrape everything, not just the directory.** The directory lists 34 communities, but the homepage says 35. *Bellhaven Meadows of Findlay* (a new acquisition) is linked only from the homepage notice, so the scraper unions the paginated directory with community links on `/` and `/about`, then reads every detail page (address, zip, care offerings, phone).
2. **The address is the identity key, not the name.** Names drift constantly after acquisitions (Sunny Acres → Bellhaven Willow Creek, Riverbend Manor → Bellhaven of Chagrin Falls). An account matches when the **street number is equal**, the **normalized street** (Rd→road, NW→northwest, Pk→pike, …) fuzzy-matches at ≥85%, and the **zip or the city/state** matches. That tolerates zip typos (Portsmouth 45626 vs 45662).
3. **Name fallback.** If the CRM address is unusable (a PO Box, as at Ashtabula), a ≥90% normalized-name match in the same city counts as a match.
4. **Decoys are surfaced, not matched.** Same-name accounts at different addresses (Amberly Manor in Colorado Springs; Union Square Senior Living on a different New Albany street) appear as "not matched" evidence on the new-location proposal so the reviewer can see why.
5. **Survivor selection when several accounts share an address:** Bellhaven parent → has billing history → Active → closest name and address. The About page says Bellhaven acquired Harborview (2025) and Cedar Trail communities (2026), which explains the stale Harborview and Cedar Trail records at Bellhaven addresses.

### Classifications and what each one writes
| Class | CRM write on approval |
|---|---|
| Confident match | none (shown as a count only) |
| Update (rename, address, zip, care type) | PATCH changed fields + an audit `note` with the old values |
| Re-parent (rev = 0 or AR = 0) | PATCH `parent_id` → Bellhaven (+ rename if needed) |
| **CHOW** (rev > 0 **and** AR > 0) | POST a new account under Bellhaven from website data, then PATCH only `chow_current_account` on the old account. Old account otherwise untouched (Marietta, Tiffin). |
| Duplicate | loser: `duplicate_of_account` = survivor, `status` = Inactive, note. **Parent left as-is** so billing history isn't moved. |
| New location | POST under Bellhaven (Batavia, Carlisle PA, Amberly Manor Hudson, Union Square) |
| Not on website, new owner found at the same address | Sandusky: revenue $130k and AR $5.2k, so it falls under the SOP. A Millstone account already exists at that address, so I set `chow_current_account` to it instead of creating a second duplicate account. |
| Not on website, no evidence | `status` = Needs Review + note (Alliance, Coldwater). I didn't guess a new parent or deactivate without evidence. |

## Daily runs and re-run safety
- `data/decisions.json` is an append-only ledger of approved and rejected proposal keys (`fix:<id>`, `dup:<id>`, `chow:<id>`, `new:<slug>`, `gone:<id>`). Decided keys are never re-proposed.
- Approved changes are in the live CRM, so a re-run computes no diff for them. `duplicate_of_account` and `chow_current_account` pointers are followed to the current record, so the stale record isn't re-matched.
- The GitHub Actions cron (11:00 UTC daily) runs scrape and match only. Writes happen only through the review app after a human approves.

## How I used AI tools
<!-- edit in your own words -->
I used Claude Code as a pair programmer. It explored the site and API with curl, drafted the scraper, matcher and Flask app, and dumped all 121 CRM accounts so I could spot the data traps (duplicates, renamed facilities, PO Box, zip typo, decoy names). I made the judgment calls myself: address-first matching, the survivor rule, the Sandusky CHOW interpretation, and Needs Review for accounts with no evidence. I also reviewed every proposal in the app before approving it.

## What I'd build next
- A real database (SQLite/Postgres) for decisions and proposals instead of JSON files, plus reviewer identity and an audit log.
- Geocoding and USPS address standardization instead of regex normalization; phone and administrator as secondary match signals.
- Confidence scores with auto-approval for trivial fixes (e.g. zip typos) and human review for parent changes or CHOWs.
- Ownership-signal sources beyond the operator website: state licensing and CMS CHOW filings, press releases, and contact email domains.
- Alerts (Slack) when a high-revenue account changes owner, and a diff report of "what changed today".
- Support for many operators, not just Bellhaven, with per-operator scraper configs.

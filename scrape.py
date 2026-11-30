"""Scrape every Bellhaven community from the public website.

Walks the paginated /communities directory AND any community links found on the
homepage / about page (new acquisitions are sometimes announced there before they
appear in the directory). Visits each detail page for full address + care offerings.
"""
import json
import re
import sys
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

SITE = "https://analyst-assessment-production.up.railway.app"
OUT = "data/locations.json"


def get(url):
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def community_links(soup):
    links = set()
    for a in soup.select('a[href^="/communities/"]'):
        links.add(a["href"].split("?")[0].rstrip("/"))
    return links


def discover():
    slugs = set()
    page_url = f"{SITE}/communities"
    seen_pages = set()
    while page_url and page_url not in seen_pages:
        seen_pages.add(page_url)
        soup = get(page_url)
        slugs |= community_links(soup)
        nxt = next((a for a in soup.select(".pager a") if "Next" in a.get_text()), None)
        page_url = urljoin(SITE, nxt["href"]) if nxt else None
    for extra in ("/", "/about"):
        try:
            slugs |= community_links(get(SITE + extra))
        except requests.HTTPError:
            pass
    return sorted(slugs)


def parse_detail(path):
    soup = get(SITE + path)
    wrap = soup.select_one(".wrap")
    rec = {"slug": path.rsplit("/", 1)[-1], "url": SITE + path,
           "name": wrap.select_one("h1").get_text(strip=True)}
    fields = {}
    for dt in wrap.select("dl.detail dt"):
        fields[dt.get_text(strip=True).lower()] = dt.find_next_sibling("dd")
    addr = fields.get("address")
    lines = [s.strip() for s in addr.get_text("\n").split("\n") if s.strip()] if addr else []
    rec["address"] = lines[0] if lines else ""
    m = re.match(r"(.+),\s*([A-Z]{2})\s+(\d{5})", lines[-1]) if len(lines) > 1 else None
    rec["city"], rec["state"], rec["zip"] = (m.group(1), m.group(2), m.group(3)) if m else ("", "", "")
    care = fields.get("care offerings")
    rec["care_offerings"] = [b.get_text(strip=True) for b in care.select(".badge")] if care else []
    for k in ("phone", "administrator"):
        rec[k] = fields[k].get_text(strip=True) if k in fields else ""
    # capture any extra notices on the page (e.g. "formerly known as", "closed")
    rec["page_notes"] = " ".join(p.get_text(" ", strip=True) for p in wrap.select(".notice, p")
                                 if "Back to all" not in p.get_text())
    return rec


def main():
    slugs = discover()
    locs = [parse_detail(s) for s in slugs]
    import os
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(locs, f, indent=2)
    print(f"Scraped {len(locs)} locations -> {OUT}", file=sys.stderr)
    return locs


if __name__ == "__main__":
    main()

"""Scrape every Bellhaven community from the website.

Discovery is deliberately broader than the directory: we follow the directory's own Next links
until they stop (never assume a page count), and we also collect any /communities/<slug> link
found on the home and about pages, because the home page announces a community that the
directory does not list. Each location records where it was found.
"""
import re
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from . import config

SEED_PAGES = ["/", "/about"]
DIRECTORY = "/communities"
DETAIL_RE = re.compile(r"^/communities/[a-z0-9-]+/?$")


def _get(session, path):
    """Fetch one website page and parse it. Raises on HTTP errors."""
    r = session.get(urljoin(config.SITE_URL, path), timeout=config.HTTP_TIMEOUT)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def _detail_links(soup):
    """Yield every location detail-page path linked from a page."""
    for a in soup.find_all("a", href=True):
        path = urlparse(a["href"]).path
        if DETAIL_RE.match(path):
            yield path.rstrip("/")


def discover(session):
    """Return ({slug_path: set(found_on)}, directory_cards, stated_counts)."""
    found, cards, stated = {}, {}, {}
    page_path, seen_pages = DIRECTORY, set()
    while page_path and page_path not in seen_pages:
        seen_pages.add(page_path)
        soup = _get(session, page_path)
        m = re.search(r"(\d+)\s+communities listed", soup.get_text(" "))
        if m:
            stated["directory"] = int(m.group(1))
        for card in soup.select(".card"):
            a = card.find("a", href=True)
            if not a:
                continue
            path = urlparse(a["href"]).path.rstrip("/")
            cards[path] = {
                "name": a.get_text(" ", strip=True),
                "city_state": (card.select_one(".city") or soup.new_tag("x")).get_text(" ", strip=True),
                "badges": [b.get_text(" ", strip=True) for b in card.select(".badge")],
            }
            found.setdefault(path, set()).add(f"directory {page_path}")
        nxt = next((a["href"] for a in soup.find_all("a", href=True)
                    if "next" in a.get_text(" ", strip=True).lower()), None)
        page_path = (urlparse(nxt).path + ("?" + urlparse(nxt).query if urlparse(nxt).query else "")) if nxt else None
    for seed in SEED_PAGES:
        soup = _get(session, seed)
        m = re.search(r"serve\s+(\d+)\s+communities", soup.get_text(" "))
        if m:
            stated["home"] = int(m.group(1))
        for path in _detail_links(soup):
            found.setdefault(path, set()).add(f"page {seed}")
    return found, cards, stated


def _dd(dl, label):
    """Value cell (<dd>) for a label (<dt>) in a definition list, or None."""
    for dt in dl.find_all("dt"):
        if dt.get_text(" ", strip=True).lower() == label.lower():
            return dt.find_next_sibling("dd")
    return None


def parse_detail(session, path):
    """Read one location page into a dict: name, address, care offerings, administrator, phone, notices."""
    soup = _get(session, path)
    dl = soup.select_one("dl.detail") or soup
    name = soup.find("h1").get_text(" ", strip=True)
    addr_dd = _dd(dl, "Address")
    lines = [s.strip() for s in addr_dd.get_text("\n").split("\n") if s.strip()] if addr_dd else []
    street = lines[0] if lines else ""
    city = state = zip_ = ""
    if len(lines) > 1:
        m = re.match(r"^(.*?),\s*([A-Z]{2})\s+(\d{5})(?:-\d{4})?$", lines[-1])
        if m:
            city, state, zip_ = m.groups()
    care_dd = _dd(dl, "Care Offerings")
    care = [b.get_text(" ", strip=True) for b in care_dd.select(".badge")] if care_dd else []
    if care_dd and not care:
        care = [c.strip() for c in care_dd.get_text(",").split(",") if c.strip()]
    admin = _dd(dl, "Administrator")
    phone = _dd(dl, "Phone")
    notices = [n.get_text(" ", strip=True) for n in soup.select(".notice")]
    return {
        "slug": path.rsplit("/", 1)[-1],
        "url": urljoin(config.SITE_URL, path),
        "name": name,
        "street": street,
        "city": city,
        "state": state,
        "zip": zip_,
        "care_offerings": care,
        "administrator": admin.get_text(" ", strip=True) if admin else "",
        "phone": phone.get_text(" ", strip=True) if phone else "",
        "notices": notices,
        "address_lines": lines,
    }


def scrape():
    """Return {"locations": [...], "stated_counts": {...}, "warnings": [...]}."""
    session = requests.Session()
    found, cards, stated = discover(session)
    locations, warnings = [], []
    for path in sorted(found):
        loc = parse_detail(session, path)
        loc["found_on"] = sorted(found[path])
        loc["in_directory"] = path in cards
        card = cards.get(path)
        if card and card["name"] != loc["name"]:
            warnings.append(f"{path}: directory name '{card['name']}' != page name '{loc['name']}'")
        if not (loc["street"] and loc["city"] and loc["state"] and loc["zip"]):
            warnings.append(f"{path}: incomplete address {loc['address_lines']}")
        locations.append(loc)
    if stated.get("directory") and len(cards) != stated["directory"]:
        warnings.append(f"directory says {stated['directory']} listed, cards found {len(cards)}")
    if stated.get("home") and len(locations) != stated["home"]:
        warnings.append(f"home page says {stated['home']} communities, scraped {len(locations)}")
    return {"locations": locations, "stated_counts": stated, "warnings": warnings}


if __name__ == "__main__":
    import json
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    out = scrape()
    print(json.dumps(out, indent=1))

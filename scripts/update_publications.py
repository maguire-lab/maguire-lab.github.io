#!/usr/bin/env python3
"""Regenerate _data/publist.yml from the lab's Google Scholar profile.

Scholar is the source of truth for *which* papers appear and for citation
counts. Scholar truncates titles and author lists, though, so each entry is
matched against OpenAlex to recover the full author list, venue, year and DOI.

Manual curation in the existing _data/publist.yml is preserved on every run:
the `highlight` flag and any hand-written `description` are carried across by
DOI (falling back to a normalised title match).

Usage:
    python3 scripts/update_publications.py            # rewrite _data/publist.yml
    python3 scripts/update_publications.py --dry-run  # print, don't write

Scholar has no API and will rate-limit or captcha an address that scrapes it
repeatedly. Run this occasionally (a few times a year), not on a cron.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import unicodedata
import urllib.parse
from pathlib import Path

import requests
import yaml

REPO = Path(__file__).resolve().parent.parent
PUBLIST = REPO / "_data" / "publist.yml"
TEAM_FILES = [REPO / "_data" / "team_members.yml", REPO / "_data" / "alumni.yml"]
# OpenAlex throttles bursts, so successful lookups are cached between runs.
CACHE = Path(__file__).resolve().parent / ".openalex_cache.json"

SCHOLAR_USER = "rHFCtWwAAAAJ"
SCHOLAR_URL = "https://scholar.google.ca/citations"
OPENALEX_URL = "https://api.openalex.org/works"
# https://api.openalex.org/authors?search=Finlay%20Maguire
OPENALEX_AUTHOR = "A5051594885"
CROSSREF_URL = "https://api.crossref.org/works"
MAILTO = "finlay.maguire@dal.ca"

# Crossref and OpenAlex both give priority to requests that identify themselves.
POLITE_AGENT = f"maguire-lab-website/1.0 (https://maguire-lab.github.io; mailto:{MAILTO})"

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

ROW_RE = re.compile(r'<tr class="gsc_a_tr">(.*?)</tr>', re.S)
TITLE_RE = re.compile(r'class="gsc_a_at"[^>]*>(.*?)</a>', re.S)
CITE_ID_RE = re.compile(r"citation_for_view=([^&\"]+)")
GRAY_RE = re.compile(r'<div class="gs_gray">(.*?)</div>', re.S)
CITES_RE = re.compile(r'class="gsc_a_ac[^"]*"[^>]*>(\d*)</a>', re.S)
YEAR_RE = re.compile(r'class="gsc_a_h[^"]*"[^>]*>(\d{4})</span>', re.S)
TAG_RE = re.compile(r"<[^>]+>")


def strip_tags(fragment: str) -> str:
    return html.unescape(TAG_RE.sub("", fragment)).strip()


def normalise(title: str) -> str:
    """Fold a title down to a comparable key."""
    text = unicodedata.normalize("NFKD", title.lower())
    text = text.replace("…", "").replace("...", "")
    return re.sub(r"[^a-z0-9]+", "", text)


def fetch_scholar(session: requests.Session) -> list[dict]:
    """Page through the Scholar profile, newest first."""
    entries: list[dict] = []
    start = 0
    while True:
        params = {
            "user": SCHOLAR_USER,
            "hl": "en",
            "cstart": start,
            "pagesize": 100,
            "sortby": "pubdate",
        }
        response = session.get(SCHOLAR_URL, params=params, timeout=30)
        response.raise_for_status()
        body = response.text
        if "captcha" in body.lower() or "unusual traffic" in body.lower():
            raise RuntimeError(
                "Google Scholar served a captcha. Wait a few hours, or update "
                "_data/publist.yml by hand this time."
            )

        rows = ROW_RE.findall(body)
        if not rows:
            break

        for row in rows:
            title_match = TITLE_RE.search(row)
            if not title_match:
                continue
            gray = GRAY_RE.findall(row)
            cites = CITES_RE.search(row)
            year = YEAR_RE.search(row)
            cite_id = CITE_ID_RE.search(row)
            entries.append(
                {
                    "title": strip_tags(title_match.group(1)),
                    "scholar_authors": strip_tags(gray[0]) if gray else "",
                    "scholar_venue": strip_tags(gray[1]) if len(gray) > 1 else "",
                    "citations": int(cites.group(1)) if cites and cites.group(1) else 0,
                    "year": int(year.group(1)) if year else None,
                    "scholar_id": cite_id.group(1) if cite_id else None,
                }
            )

        print(f"  scholar: {len(entries)} entries so far", file=sys.stderr)
        if len(rows) < 100:
            break
        start += 100
        time.sleep(2)

    return entries


def load_cache() -> list | None:
    if CACHE.exists():
        try:
            return json.loads(CACHE.read_text())
        except json.JSONDecodeError:
            return None
    return None


def fetch_openalex_works(session: requests.Session, refresh: bool = False) -> list:
    """Every work OpenAlex attributes to the author, in one cursor-paged sweep.

    Querying per-title got this script rate-limited hard; the author's entire
    corpus comes back in one or two requests instead, and is cached on disk.
    """
    if not refresh:
        cached = load_cache()
        if cached is not None:
            print(f"  openalex: {len(cached)} works from cache", file=sys.stderr)
            return cached

    works: list = []
    cursor = "*"
    while cursor:
        params = {
            "filter": f"author.id:{OPENALEX_AUTHOR}",
            "per-page": 200,
            "cursor": cursor,
            "mailto": MAILTO,
            "select": "id,doi,title,publication_year,authorships,primary_location",
        }
        for attempt in range(6):
            response = session.get(OPENALEX_URL, params=params, timeout=60)
            if response.status_code == 429:
                wait = 5 * (attempt + 1)
                print(f"  openalex throttled, waiting {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            response.raise_for_status()
            break
        else:
            raise RuntimeError("OpenAlex kept returning 429; try again later.")

        payload = response.json()
        works.extend(payload["results"])
        cursor = payload["meta"].get("next_cursor")
        if not payload["results"]:
            break
        time.sleep(1)

    print(f"  openalex: {len(works)} works fetched", file=sys.stderr)
    CACHE.write_text(json.dumps(works))
    return works


def index_works(works: list) -> dict[str, dict]:
    """Normalised title -> work, for local matching against Scholar."""
    return {normalise(w.get("title") or ""): w for w in works if w.get("title")}


def match_work(entry: dict, index: dict[str, dict]) -> dict | None:
    """Find the OpenAlex work for a Scholar row, locally."""
    key = normalise(entry["title"])
    if key in index:
        return index[key]

    # Scholar truncates long titles with an ellipsis, so fall back to a
    # prefix match once the exact lookup misses.
    if len(key) >= 30:
        for found, work in index.items():
            if found.startswith(key[:40]) or key.startswith(found[:40]):
                return work
    return None


def crossref_lookup(session: requests.Session, entry: dict) -> dict | None:
    """Fallback enrichment when OpenAlex is unavailable.

    Crossref's relevance ranking is loose, so candidates are only accepted if
    the returned title actually matches the one Scholar gave us.
    """
    try:
        response = session.get(
            CROSSREF_URL,
            params={
                "query.bibliographic": entry["title"],
                "rows": 5,
                "select": "DOI,title,author,container-title,issued",
            },
            headers={"User-Agent": POLITE_AGENT},
            timeout=30,
        )
        if response.status_code != 200:
            return None
        items = response.json()["message"]["items"]
    except (requests.RequestException, json.JSONDecodeError, KeyError):
        return None

    key = normalise(entry["title"])
    for item in items:
        found = normalise((item.get("title") or [""])[0])
        if found and (found.startswith(key[:40]) or key.startswith(found[:40])):
            return item
    return None


def crossref_to_work(item: dict) -> dict:
    """Reshape a Crossref record into the subset of OpenAlex's shape we use."""
    names = []
    for author in item.get("author") or []:
        given, family = author.get("given"), author.get("family")
        if family:
            names.append(f"{given} {family}".strip() if given else family)
    issued = (item.get("issued") or {}).get("date-parts") or [[None]]
    return {
        "title": (item.get("title") or [""])[0],
        "doi": item.get("DOI"),
        "publication_year": issued[0][0],
        "authorships": [{"author": {"display_name": n}} for n in names],
        "primary_location": {
            "source": {"display_name": (item.get("container-title") or [""])[0]}
        },
    }


def format_authors(work: dict, fallback: str, members: set[str]) -> str:
    """Full author list, as 'A. Author, B. Author'."""
    authorships = work.get("authorships") or []
    if not authorships:
        return fallback

    names = []
    for authorship in authorships:
        name = (authorship.get("author") or {}).get("display_name")
        if name:
            names.append(html.unescape(name))
    if not names:
        return fallback

    # Very long consortium author lists are unreadable on the page, but
    # truncating blindly can cut the lab member the entry exists to show.
    if len(names) > 15:
        head = names[:12]
        tail_members = [n for n in names[12:] if n in members]
        shown = head + tail_members
        return ", ".join(shown) + f", and {len(names) - len(shown)} others"
    return ", ".join(names)


# Scholar lower-cases these inconsistently.
PREPRINT_SERVERS = {
    "biorxiv": "bioRxiv",
    "medrxiv": "medRxiv",
    "arxiv": "arXiv",
    "chemrxiv": "ChemRxiv",
    "osf preprints": "OSF Preprints",
    "research square": "Research Square",
}

VENUE_TAIL_RE = re.compile(
    r"""
    \s*,\s*\d{4}$          # trailing ', 2025'
    | \s+\d+\s*\(\d+\)     # ' 48 (D1)'
    | \s*,\s*[\d.]+\s*$    # ', 2026.02. 10.26345998'
    """,
    re.X,
)


def clean_venue(venue: str) -> str:
    """Strip volume/issue/page/year debris off Scholar's venue string.

    Scholar reports e.g. 'Nucleic acids research 48 (D1), D517-D525, 2019'
    or 'medRxiv, 2026.02. 10.26345998, 2026'; only the journal name is wanted.
    """
    venue = html.unescape(venue or "").strip()
    if not venue:
        return venue
    # Everything after the first comma is volume/page/year metadata.
    head = venue.split(",")[0].strip()
    # Trailing volume/issue, e.g. ' 48 (D1)' or ' 3 (1)'.
    head = re.sub(r"\s+\d+\s*\([\dA-Za-z]+\).*$", "", head)
    head = re.sub(r"\s+\d+$", "", head)
    head = head.strip() or venue
    return PREPRINT_SERVERS.get(head.lower(), head)


def lab_names() -> set[str]:
    """Current and former lab members, for bolding in the author list."""
    names = set()
    for path in TEAM_FILES:
        if not path.exists():
            continue
        for member in yaml.safe_load(path.read_text()) or []:
            name = (member.get("name") or "").strip()
            if name:
                names.add(name)
    return names


def emphasise_lab(authors: str, members: set[str]) -> str:
    """Wrap lab members' names in markdown bold.

    Handles both the full form ('Finlay Maguire') that OpenAlex and Crossref
    return, and the initial form ('F Maguire', 'F. Maguire') that Scholar uses
    when no richer record was found.
    """
    for name in sorted(members, key=len, reverse=True):
        parts = name.split()
        if len(parts) < 2:
            continue
        given, family = parts[0], parts[-1]

        # 'Finlay Maguire', optionally with middle names/initials in between.
        full = rf"{re.escape(given)}(?:\s+[A-Z][\w.'-]*)*\s+{re.escape(family)}"
        # 'F Maguire' / 'F. Maguire' / 'FM Maguire'
        initials = rf"{re.escape(given[0])}[A-Z]*\.?\s+{re.escape(family)}"

        # The trailing (?!\*) keeps already-bolded names from being wrapped
        # twice; a corresponding-author '*' is left outside the bold markers.
        pattern = re.compile(rf"(?<!\*)\b(?:{full}|{initials})\b(?!\*\*)")
        authors = pattern.sub(lambda m: f"**{m.group(0)}**", authors)
    return authors


def load_existing() -> dict[str, dict]:
    """Index the current publist by DOI and by normalised title."""
    if not PUBLIST.exists():
        return {}
    existing = yaml.safe_load(PUBLIST.read_text()) or []
    index = {}
    for record in existing:
        if record.get("doi"):
            index[record["doi"]] = record
        index[normalise(record.get("title", ""))] = record
    return index


def build(dry_run: bool = False, refresh: bool = False) -> None:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    print("Fetching Google Scholar profile...", file=sys.stderr)
    scholar_entries = fetch_scholar(session)
    if not scholar_entries:
        raise RuntimeError("No publications parsed from Scholar; page layout may have changed.")

    existing = load_existing()
    members = lab_names()
    records = []
    matched = 0

    print("Fetching OpenAlex records...", file=sys.stderr)
    try:
        index = index_works(fetch_openalex_works(session, refresh=refresh))
    except (RuntimeError, requests.RequestException) as exc:
        # Not fatal: Crossref can fill the same fields, one title at a time.
        print(f"  ! OpenAlex unavailable ({exc}); falling back to Crossref", file=sys.stderr)
        index = {}

    from_crossref = 0
    print(f"Enriching {len(scholar_entries)} entries...", file=sys.stderr)
    for entry in scholar_entries:
        work = match_work(entry, index)
        if work is None:
            item = crossref_lookup(session, entry)
            if item:
                work = crossref_to_work(item)
                from_crossref += 1
                time.sleep(0.2)
        if work:
            matched += 1

        doi = None
        title = entry["title"]
        authors = entry["scholar_authors"]
        venue = entry["scholar_venue"]
        year = entry["year"]

        if work:
            title = html.unescape(work.get("title") or "") or title
            authors = format_authors(work, authors, members)
            year = work.get("publication_year") or year
            location = work.get("primary_location") or {}
            source = location.get("source") or {}
            venue = html.unescape(source.get("display_name") or "") or clean_venue(venue)
            raw_doi = work.get("doi")
            if raw_doi:
                doi = raw_doi.replace("https://doi.org/", "")

        else:
            venue = clean_venue(venue)

        record = {
            "title": title,
            "authors": emphasise_lab(authors, members),
            "venue": venue,
            "year": year,
            "citations": entry["citations"],
            "highlight": False,
        }
        if doi:
            record["doi"] = doi
            record["url"] = f"https://doi.org/{doi}"
        elif entry["scholar_id"]:
            record["url"] = (
                f"{SCHOLAR_URL}?view_op=view_citation&hl=en"
                f"&user={SCHOLAR_USER}&citation_for_view={urllib.parse.quote(entry['scholar_id'])}"
            )

        # Carry across anything curated by hand.
        prior = existing.get(doi) or existing.get(normalise(title)) or {}
        record["highlight"] = bool(prior.get("highlight", False))
        if prior.get("description"):
            record["description"] = prior["description"]

        # If OpenAlex was unreachable this run, keep whatever it resolved last
        # time rather than regressing to Scholar's truncated metadata.
        if not work and prior:
            for field in ("authors", "venue", "doi", "url"):
                if prior.get(field):
                    record[field] = prior[field]
            record["year"] = prior.get("year", record["year"])

        records.append(record)

    records.sort(key=lambda r: (r["year"] or 0, r["citations"]), reverse=True)

    header = (
        "# Generated by scripts/update_publications.py -- do not edit by hand.\n"
        "# The `highlight` flag and any `description` you add ARE preserved\n"
        "# across regeneration, so those two fields are safe to edit here.\n"
    )
    output = header + yaml.safe_dump(
        records, allow_unicode=True, sort_keys=False, width=1000, default_flow_style=False
    )

    print(
        f"{len(records)} publications, {matched} enriched ({from_crossref} via Crossref)",
        file=sys.stderr,
    )
    if dry_run:
        print(output)
    else:
        PUBLIST.write_text(output)
        print(f"Wrote {PUBLIST.relative_to(REPO)}", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print instead of writing")
    parser.add_argument(
        "--refresh", action="store_true", help="re-fetch OpenAlex instead of using the cache"
    )
    args = parser.parse_args()
    build(dry_run=args.dry_run, refresh=args.refresh)

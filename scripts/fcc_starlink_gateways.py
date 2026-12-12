#!/usr/bin/env python3
"""
Build a set of Starlink (SpaceX Services, Inc.) gateway locations from FCC public notices.

docs.fcc.gov notice text (and the PDF, when that is all that is posted) lists file
numbers, call signs, and site coordinates for Satellite Communications Services
filings. This script scans those notices, keeps SpaceX fixed gateway sites, and
drops blanket user terminals, in-motion terminals, and the 0,0 placeholder
coordinates FCC puts on blanket licenses.

fcc.report is an optional third-party mirror of the filing pages. It is behind
Cloudflare and usually blocks this kind of client, so the notice scan is the
default. Pass --crawl to try the mirror anyway.

Outputs (under --out):
  filings.csv       - one row per (notice entry, site)
  locations.csv     - one row per ground station, latest status wins, plus
                      first_filed / first_sta / first_granted (earliest dates across
                      every license at that pad), useful as bounds on build timing
  locations.geojson - same stations, for use with satellite tracks

Usage:
  python fcc_starlink_gateways.py --out data/fcc
  python fcc_starlink_gateways.py --out data/fcc --doc-from 400000

Changes 2026-11-29 (restored from the claude.ai chat and extended):
  * first_sta: earliest Special Temporary Authority filing for the call sign. SpaceX
    usually files an STA when a pad is ready, or nearly ready, to transmit, so it is
    the best public "operational by" date (no construction certificates are public).
  * Notice entries with no coordinates (most STAs) now still count toward a call
    sign's dates; before, they were dropped before the dates were collected.
"""

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup

try:
    import pdfplumber
except ImportError:  # PDF parsing is optional
    pdfplumber = None

FCC_REPORT = "https://fcc.report/IBFS/{}"

# Known SpaceX Services gateway filings, used to start the crawl.
DEFAULT_SEEDS = [
    "SES-LIC-20190816-01062",  # Conrad, MT
    "SES-LIC-20190816-01063",  # Loring, ME
    "SES-LIC-20190906-01170",  # Greenville, PA
    "SES-LIC-20190906-01171",  # Merrillan, WI
    "SES-LIC-20200428-00458",  # Los Angeles, CA
    "SES-LIC-20201023-01214",  # McGregor, TX (Ku-band)
    "SES-AMD-20210409-00641",  # Beekmantown, NY
    "SES-AMD-20210615-00961",  # Robbins, CA
    "SES-AMD-20210615-00963",  # Dumas, TX
    "SES-LIC-20251119-00818",  # "xAI ATL" gateway, Atlanta, GA
    "SES-STA-20260827-02406",  # Bastrop, TX
]

# FCC Space Bureau public notices that mention SpaceX gateway filings.
DEFAULT_NOTICES = [
    "https://docs.fcc.gov/public/attachments/DOC-359858A1.pdf",
    "https://docs.fcc.gov/public/attachments/DOC-365797A1.pdf",
    "https://docs.fcc.gov/public/attachments/DOC-378824A1.pdf",
    "https://docs.fcc.gov/public/attachments/DOC-399667A1.pdf",
    "https://docs.fcc.gov/public/attachments/DOC-416963A2.txt",
    "https://docs.fcc.gov/public/attachments/DOC-423076A1.pdf",
    "https://docs.fcc.gov/public/attachments/DOC-424267A1.pdf",
]

# No leading \b: older notices glue the call sign on, e.g. "E190648SES-LIC-20190816-01062"
FILE_NO_RE = re.compile(r"(?<![A-Za-z-])SES-[A-Z]{2,5}-(?:INTR\d{4}|\d{8})-\d{5}(?!\d)")
CALL_SIGN_RE = re.compile(r"(?<![A-Za-z0-9])E\d{6}(?!\d)|(?<=\d)E\d{6}(?=SES)|^E\d{6}(?=SES)")

# Degrees-minutes-seconds with optional hemisphere, tolerant of stray spaces
# e.g. 35° 48' 29.7 N   |   45 ° 34 ' 3.72 " N   |   30° 9' 31.4"
DMS_RE = re.compile(
    r"(\d{1,3})\s*°\s*(\d{1,2})\s*'\s*(\d{1,2}(?:\.\d+)?)\s*\"?\s*([NSEW])?"
)


# ----------------------------------------------------------------------------
# Parsing helpers (no network)
# ----------------------------------------------------------------------------

def normalize(text):
    """Normalize unicode quotes/degree variants so the DMS regex works."""
    return (text.replace("′", "'").replace("’", "'").replace("‘", "'")
                .replace("″", '"').replace("”", '"').replace("“", '"')
                .replace("º", "°").replace("\xa0", " ").replace("\r", ""))


def valid_coord(lat, lon):
    """Reject null-island placeholders FCC uses on blanket licenses."""
    if lat is None or lon is None:
        return False
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return False
    if abs(lat) < 0.01 and abs(lon) < 0.01:
        return False
    return True


def dms_to_dd(d, m, s, hemi):
    dd = float(d) + float(m) / 60 + float(s) / 3600
    return -dd if hemi in ("S", "W") else dd


def parse_coord_pair(text):
    """Find the first lat/lon pair in text. Returns (lat, lon, hemisphere_assumed) or None.

    If hemispheres are missing (Schedule B often omits them), assumes N/W, which is
    correct for the contiguous US but not for e.g. Guam or American Samoa, so the
    result is flagged.
    """
    matches = DMS_RE.findall(normalize(text))
    if len(matches) < 2:
        return None
    (d1, m1, s1, h1), (d2, m2, s2, h2) = matches[0], matches[1]
    assumed = not (h1 and h2)
    h1 = h1 or "N"
    h2 = h2 or "W"
    if h1 in "EW" and h2 in "NS":  # listed lon-first
        (d1, m1, s1, h1), (d2, m2, s2, h2) = (d2, m2, s2, h2), (d1, m1, s1, h1)
    lat, lon = dms_to_dd(d1, m1, s1, h1), dms_to_dd(d2, m2, s2, h2)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return round(lat, 6), round(lon, 6), assumed


def classify(description, site_id, station_class="", location=""):
    t = f"{description} {site_id} {station_class} {location}".lower()
    if any(k in t for k in ("user terminal", "blanket", "esim", "in motion", "aircraft", "vessel")):
        return "user_terminals"
    if "cgw" in t or "community gateway" in t:
        return "community_gateway"
    # Notices often truncate "Gateway" to "Gatewa", "Gatewy", or "Gtwy".
    if any(k in t for k in ("gateway", "gatew", "gtwy")) or re.search(r"gw\b|\bgate\b", t):
        return "gateway"
    return "other"


# Padded bounding boxes (south, north, west, east) used to drop notice typos
# such as Conrad, MT printed at 42 N instead of 48 N.
STATE_BOX = {
    "AL": (30.1, 35.1, -88.6, -84.4), "AK": (51.0, 71.6, -170.0, -129.0),
    "AZ": (31.2, 37.1, -114.9, -108.9), "AR": (32.9, 36.6, -94.7, -89.5),
    "CA": (32.4, 42.1, -124.6, -114.0), "CO": (36.9, 41.1, -109.2, -102.0),
    "CT": (40.9, 42.1, -73.8, -71.7), "DE": (38.4, 39.9, -75.8, -74.8),
    "FL": (24.4, 31.1, -87.7, -79.9), "GA": (30.3, 35.1, -85.7, -80.7),
    "HI": (18.7, 22.3, -160.4, -154.7), "ID": (41.9, 49.1, -117.3, -111.0),
    "IL": (36.9, 42.6, -91.6, -87.4), "IN": (37.7, 41.8, -88.1, -84.7),
    "IA": (40.3, 43.6, -96.7, -90.1), "KS": (36.9, 40.1, -102.1, -94.5),
    "KY": (36.4, 39.2, -89.6, -81.9), "LA": (28.8, 33.1, -94.1, -88.7),
    "ME": (42.9, 47.5, -71.1, -66.8), "MD": (37.8, 39.8, -79.5, -75.0),
    "MA": (41.2, 42.9, -73.6, -69.8), "MI": (41.6, 48.3, -90.5, -82.3),
    "MN": (43.4, 49.4, -97.3, -89.4), "MS": (30.1, 35.0, -91.7, -88.1),
    "MO": (35.9, 40.7, -95.8, -89.0), "MT": (44.2, 49.1, -116.1, -104.0),
    "NE": (39.9, 43.1, -104.1, -95.2), "NV": (34.9, 42.1, -120.1, -114.0),
    "NH": (42.6, 45.4, -72.6, -70.5), "NJ": (38.8, 41.4, -75.6, -73.8),
    "NM": (31.2, 37.1, -109.2, -102.9), "NY": (40.4, 45.1, -79.8, -71.8),
    "NC": (33.7, 36.6, -84.4, -75.4), "ND": (45.8, 49.1, -104.1, -96.5),
    "OH": (38.3, 42.0, -84.9, -80.5), "OK": (33.6, 37.1, -103.1, -94.4),
    "OR": (41.9, 46.4, -124.7, -116.4), "PA": (39.6, 42.3, -80.6, -74.6),
    "RI": (41.2, 42.1, -71.9, -71.1), "SC": (32.0, 35.2, -83.4, -78.5),
    "SD": (42.4, 46.0, -104.1, -96.4), "TN": (34.9, 36.7, -90.4, -81.6),
    "TX": (25.7, 36.6, -106.7, -93.4), "UT": (36.9, 42.1, -114.1, -109.0),
    "VT": (42.6, 45.1, -73.5, -71.4), "VA": (36.5, 39.5, -83.7, -75.2),
    "WA": (45.5, 49.1, -124.8, -116.9), "WV": (37.1, 40.7, -82.7, -77.7),
    "WI": (42.4, 47.1, -92.9, -86.7), "WY": (40.9, 45.1, -111.1, -104.0),
    "PR": (17.8, 18.6, -67.3, -65.2), "VI": (17.6, 18.5, -65.1, -64.5),
    "GU": (13.2, 13.7, 144.6, 145.0), "AS": (-14.5, -14.1, -170.9, -169.4),
    "MP": (14.0, 15.3, 145.1, 146.1), "DC": (38.7, 39.0, -77.2, -76.9),
}


def state_code(location):
    if not location:
        return None
    for tok in reversed(re.findall(r"\b([A-Z]{2})\b", location)):
        if tok in STATE_BOX:
            return tok
    return None


def coords_plausible(lat, lon, location):
    """False when the point falls outside the state named in the location."""
    st = state_code(location)
    if st is None:
        return True
    south, north, west, east = STATE_BOX[st]
    if st == "AK" and lon > 170:
        return south <= lat <= north
    return south <= lat <= north and west <= lon <= east


def display_name(site_id, location):
    if site_id and not re.fullmatch(r"\d+", str(site_id).strip()):
        return " ".join(str(site_id).split())
    m = re.search(r"\(([^)]+)\)", location or "")
    if m and m.group(1).strip():
        return m.group(1).strip()
    return site_id or ""


def location_from_description(description):
    m = re.search(r"located in ([A-Z][\w .'-]+?,\s*[A-Z]{2})\b", description or "")
    return m.group(1).strip() if m else ""


def parse_old_layout_sites(text):
    """fcc.report older layout: 'Site: X' ... 'Coordinates: 35° 48' 29.7 N, 102° 1' 54.7 W'."""
    sites = []
    for block in re.split(r"Ground Station Site Info", text)[1:]:
        site = re.search(r"Site(?: ID)?:\s*(.+)", block)
        coords = re.search(r"Coordinates:\s*(.+)", block)
        if coords:
            pair = parse_coord_pair(coords.group(1))
            if pair:
                sites.append({"site_id": site.group(1).strip() if site else "",
                              "lat": pair[0], "lon": pair[1],
                              "hemisphere_assumed": pair[2], "coord_source": "fcc.report page"})
    return sites


def parse_schedule_b_sites(text):
    """Form 312 Schedule B: 'E1: Site Identifier: ...', 'E11: Latitude: ...', 'E12: Longitude: ...'."""
    text = normalize(text)
    sites = []
    for block in re.split(r"(?=E1:\s*Site Identifier)", text):
        lat = re.search(r"E11:\s*Latitude:\s*([^\n]+)", block)
        lon = re.search(r"E12:\s*Longitude:\s*([^\n]+)", block)
        if not (lat and lon):
            continue
        pair = parse_coord_pair(lat.group(1) + " " + lon.group(1))
        if not pair:
            continue
        site = re.search(r"E1:\s*Site Identifier:\s*(.+?)(?:\s+E5:|\n)", block)
        city = re.search(r"E10:\s*Area of Operation:\s*(.+)", block)
        sites.append({"site_id": site.group(1).strip() if site else "",
                      "location": city.group(1).strip() if city else "",
                      "lat": pair[0], "lon": pair[1],
                      "hemisphere_assumed": pair[2], "coord_source": "Schedule B PDF"})
    return sites


MONTHS = {name: i for i, name in enumerate(
    ["January", "February", "March", "April", "May", "June",
     "July", "August", "September", "October", "November", "December"], start=1)}


def notice_meta(text):
    """Report number, notice kind, and release date from the preamble."""
    head = text[:2500]
    report = re.search(r"Report No\.\s*(SES-\d+)", head)
    if re.search(r"Actions Taken", head):
        kind = "actions_taken"
    elif re.search(r"Accepted for Filing", head, re.I):
        kind = "accepted"
    else:
        kind = "other"
    dm = re.search(
        r"(January|February|March|April|May|June|July|August|September|"
        r"October|November|December)\s+(\d{1,2}),\s+(\d{4})", head)
    notice_date = ""
    if dm:
        notice_date = f"{dm.group(3)}-{MONTHS[dm.group(1)]:02d}-{int(dm.group(2)):02d}"
    return (report.group(1) if report else ""), kind, notice_date


def entry_action(chunk, notice_kind):
    """License status for one filing entry inside a public notice."""
    head = chunk[:900].lower()
    if "surrender of authorization" in head or re.search(r"\b(cancelled|canceled|dismissed)\b", head):
        return "surrendered"
    if "special temporary authority" in head:
        return "sta"
    if "grant of authority" in head:
        return "granted"
    if notice_kind == "accepted":
        return "pending"
    return "other"


def parse_public_notice(text):
    """Split a public notice into per-filing chunks; keep SpaceX ones.

    Returns list of dicts: file_number, call_sign, description, sites[]
    """
    text = normalize(text)
    report, notice_kind, notice_date = notice_meta(text)
    out = []
    positions = [(m.start(), m.group()) for m in FILE_NO_RE.finditer(text)]
    for i, (start, fno) in enumerate(positions):
        end = positions[i + 1][0] if i + 1 < len(positions) else len(text)
        chunk = text[start:end]
        low = chunk.lower()
        if "spacex" not in low and "starlink" not in low:
            continue
        # newer notices put the call sign after the file number, older ones glue it on before
        before = re.search(r"E\d{6}$", text[max(0, start - 7):start])
        inline = re.match(r"SES-\S+\s+(?:E\s+)?(E\d{6})\b", chunk)
        cs = inline or CALL_SIGN_RE.search(chunk[:80]) or before
        desc = (re.search(r"(SpaceX Serv\w* (?:seeks|requests|was granted)[^\n]*(?:\n[^\n]+)?)", chunk)
                or re.search(r"(SpaceX Services[^\n]*)", chunk))
        station_class = re.search(r"Class of Station:\s*([^\n]+)", chunk)
        station_class = station_class.group(1).strip() if station_class else ""
        date_filed = re.search(r"Date [Ff]iled:\s*(\d{4}-\d{2}-\d{2})", chunk)
        date_action = re.search(r"Date of Action:\s*(\d{4}-\d{2}-\d{2})", chunk)
        action = entry_action(chunk, notice_kind)
        sites = []
        # Newer notices: SITE ID: ... LOCATION: ... dd ° mm ' ss " N LAT. ... W LONG.
        for sm in re.finditer(r"SITE ID:\s*(.+?)\s+LOCATION:\s*(.+?)(?=SITE ID:|$)", chunk, re.S):
            pair = parse_coord_pair(sm.group(2))
            if not pair or not valid_coord(pair[0], pair[1]):
                continue
            loc = re.split(r"\d{1,3}\s*°", sm.group(2))[0]
            loc = " ".join(loc.split()).strip(" ,")
            sites.append({"site_id": " ".join(sm.group(1).split()), "location": loc,
                          "lat": pair[0], "lon": pair[1],
                          "hemisphere_assumed": pair[2], "coord_source": "public notice"})
        out.append({
            "file_number": fno,
            "call_sign": (cs.group(1) if cs and cs.lastindex else cs.group()) if cs else "",
            "description": " ".join(desc.group(1).split()) if desc else "",
            "station_class": station_class,
            "action": action,
            "notice_kind": notice_kind,
            "notice_report": report,
            "notice_date": notice_date,
            "date_filed": date_filed.group(1) if date_filed else "",
            "grant_date": date_action.group(1) if date_action else "",
            "sites": sites,
        })
    return out


def parse_filing_page(html, file_no):
    """Parse an fcc.report filing page. Returns (meta, sites, pdf_links, related_file_numbers)."""
    soup = BeautifulSoup(html, "html.parser")
    text = normalize(soup.get_text("\n"))

    def field(*labels):
        for label in labels:
            m = re.search(rf"{label}\s*\n?\s*\|?\s*([^\n|]+)", text)
            if m and m.group(1).strip():
                return m.group(1).strip()
        return ""

    applicant = "SpaceX Services, Inc." if "SpaceX Services" in text else field("Applicant Name")
    # Prefer the long-form description sentence when present
    long_desc = re.search(r"(SpaceX Serv\w* (?:seeks|requests)[^\n]{20,})", text)
    meta = {
        "file_number": file_no,
        "applicant": applicant,
        "call_sign": (CALL_SIGN_RE.search(text) or [""])[0] if CALL_SIGN_RE.search(text) else "",
        "description": long_desc.group(1).strip() if long_desc else field("Description"),
        "status": field("Status"),
        "date_filed": field("Date Filed", "Date filed"),
        "grant_date": field("Date Granted", "Grant Date", "Grant date"),
        "url": FCC_REPORT.format(file_no),
    }

    sites = parse_old_layout_sites(text)

    pdf_links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        label = a.get_text(" ", strip=True).lower()
        if ".pdf" not in href.lower() or "rad" in label and "haz" in label:
            continue
        if href.startswith("/"):
            href = "https://fcc.report" + href
        priority = 0 if any(k in label for k in ("312", "schedule", "form", "coord", "narr")) else 1
        pdf_links.append((priority, href))
    pdf_links = [h for _, h in sorted(set(pdf_links))]

    related = sorted(set(FILE_NO_RE.findall(text)) - {file_no})
    return meta, sites, pdf_links, related


# ----------------------------------------------------------------------------
# Network
# ----------------------------------------------------------------------------

class Fetcher:
    def __init__(self, cache_dir, delay, contact):
        self.cache_dir = cache_dir
        self.delay = delay
        self.last = 0.0
        self.blocked = False
        self.session = requests.Session()
        self.session.headers["User-Agent"] = (
            f"Mozilla/5.0 (research scraper; contact: {contact})" if contact
            else "Mozilla/5.0 (academic research scraper)")
        os.makedirs(cache_dir, exist_ok=True)

    def get(self, url, binary=False):
        key = hashlib.sha1(url.encode()).hexdigest()
        path = os.path.join(self.cache_dir, key + (".bin" if binary else ".txt"))
        if os.path.exists(path):
            with open(path, "rb" if binary else "r", encoding=None if binary else "utf-8") as f:
                return f.read()
        for attempt in range(3):
            wait = self.delay - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            try:
                r = self.session.get(url, timeout=30)
            except requests.RequestException as e:
                print(f"  ! {url}: {e}", file=sys.stderr)
                time.sleep(2 ** attempt * 5)
                continue
            if r.status_code == 200:
                data = r.content if binary else r.text
                with open(path, "wb" if binary else "w", encoding=None if binary else "utf-8") as f:
                    f.write(data)
                return data
            if r.status_code == 403:
                self.blocked = True
                print(f"  ! 403 from {url} (blocked)", file=sys.stderr)
                return None
            if r.status_code in (429, 503):
                print(f"  ! {r.status_code} from {url} (rate limit); backing off",
                      file=sys.stderr)
                time.sleep(2 ** attempt * 15)
                continue
            print(f"  ! {r.status_code} from {url}", file=sys.stderr)
            return None
        return None


def pdf_to_text(data):
    if pdfplumber is None or not data:
        return ""
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join(p.extract_text() or "" for p in pdf.pages)
    except Exception as e:  # malformed or scanned PDFs
        print(f"  ! PDF parse failed: {e}", file=sys.stderr)
        return ""


def load_lines(path):
    with open(path) as f:
        return [l.strip() for l in f if l.strip() and not l.startswith("#")]


# ----------------------------------------------------------------------------
# Public-notice scan (docs.fcc.gov/public/attachments/DOC-<id>A1.txt)
# ----------------------------------------------------------------------------

DOC_ATTACH = "https://docs.fcc.gov/public/attachments/DOC-{}{}"
_TLS = threading.local()


def http():
    sess = getattr(_TLS, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers["User-Agent"] = "Mozilla/5.0 (academic research scraper)"
        _TLS.session = sess
    return sess


def decode_bytes(data):
    """FCC notice text is UTF-8, or UTF-16 LE for some older releases."""
    if not data:
        return ""
    if data.startswith(b"\xff\xfe") or (len(data) > 4 and data[1] == 0 and data[3] == 0):
        if len(data) % 2:
            data = data[:-1]
        return data.decode("utf-16-le", errors="replace")
    if data.startswith(b"\xfe\xff"):
        if len(data) % 2:
            data = data[:-1]
        return data.decode("utf-16-be", errors="replace")
    return data.decode("utf-8", errors="replace")


def invalid_body(data):
    head = data[:400].lower()
    return (b"page not found" in head or b"is invalid" in head
            or b"403 forbidden" in head or b"access denied" in head)


def is_ses_notice(text):
    head = text[:2500].lower()
    return "satellite communications services" in head or "report no. ses-" in head


def probe_doc(doc_id):
    """Return (doc_id, suffix, 'ses'|'other'|'miss'|'error', url).

    Some reports are posted as A2.txt with no A1.txt, and some DOC numbers have
    a non-SES A1 plus an SES A2. Check both before giving up.
    """
    last_error = False
    saw_other = None
    for suffix in ("A1.txt", "A2.txt"):
        url = DOC_ATTACH.format(doc_id, suffix)
        try:
            r = http().get(url, timeout=30, headers={"Range": "bytes=0-2200"})
        except requests.RequestException:
            last_error = True
            continue
        if r.status_code >= 400 or invalid_body(r.content):
            continue
        if is_ses_notice(decode_bytes(r.content)):
            return doc_id, suffix, "ses", url
        saw_other = (suffix, url)
    if saw_other:
        return doc_id, saw_other[0], "other", saw_other[1]
    if last_error:
        return doc_id, "", "error", ""
    return doc_id, "", "miss", ""


def latest_doc_id(start=423000, miss_limit=500, workers=16):
    """Highest DOC id that currently has an A1 or A2 text attachment.

    Ids are sparse (many numbers have no text file), so this walks forward
    until miss_limit ids in a row have nothing, rather than binary-searching.
    """
    last = start
    n = start
    while n < last + miss_limit:
        window = list(range(n, n + 250))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            statuses = list(pool.map(probe_doc, window))
        for doc_id, _suf, status, _url in statuses:
            if status in ("ses", "other"):
                last = max(last, doc_id)
        n += 250
    return last


def load_probe_log(path):
    done = {}
    if not os.path.exists(path):
        return done
    with open(path) as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3 and parts[2] != "error":
                done[int(parts[0])] = parts
    return done


def scan_notices(doc_from, doc_to, out_dir, workers):
    """Find SES public-notice txt URLs. Resumes from out_dir/.scan-log.tsv."""
    log_path = os.path.join(out_dir, ".scan-log.tsv")
    done = load_probe_log(log_path)
    pending = [i for i in range(doc_from, doc_to + 1) if i not in done]
    print(f"[scan] DOC-{doc_from}..DOC-{doc_to}  ({len(pending)} to probe, {len(done)} already logged)")
    ses_urls = []
    for parts in done.values():
        if parts[2] == "ses" and len(parts) >= 4:
            ses_urls.append(parts[3])

    if pending:
        logf = open(log_path, "a")
        finished = 0
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for start in range(0, len(pending), 2000):
                    futs = [pool.submit(probe_doc, i) for i in pending[start:start + 2000]]
                    for fut in as_completed(futs):
                        doc_id, suffix, status, url = fut.result()
                        logf.write(f"{doc_id}\t{suffix}\t{status}\t{url}\n")
                        if status == "ses":
                            ses_urls.append(url)
                        finished += 1
                        if finished % 1000 == 0:
                            logf.flush()
                            print(f"[scan] {finished}/{len(pending)}  ses notices so far {len(ses_urls)}")
        finally:
            logf.close()
    # Retry ids that failed the network, once, on this thread.
    retry = []
    done = load_probe_log(log_path)
    for i in range(doc_from, doc_to + 1):
        if i not in done:
            retry.append(i)
    if retry:
        print(f"[scan] retrying {len(retry)} failed probes")
        with open(log_path, "a") as logf:
            for i in retry:
                doc_id, suffix, status, url = probe_doc(i)
                if status == "error":
                    continue
                logf.write(f"{doc_id}\t{suffix}\t{status}\t{url}\n")
                if status == "ses":
                    ses_urls.append(url)
    print(f"[scan] {len(ses_urls)} Satellite Communications Services notices")
    return ses_urls


def download_text(url, cache_dir):
    os.makedirs(cache_dir, exist_ok=True)
    name = url.rsplit("/", 1)[-1]
    path = os.path.join(cache_dir, name)
    if os.path.exists(path) and os.path.getsize(path) > 200:
        with open(path, "rb") as f:
            data = f.read()
    else:
        try:
            r = http().get(url, timeout=60)
        except requests.RequestException as e:
            print(f"  ! {url}: {e}", file=sys.stderr)
            return ""
        if r.status_code != 200 or invalid_body(r.content):
            print(f"  ! {r.status_code} from {url}", file=sys.stderr)
            return ""
        data = r.content
        with open(path, "wb") as f:
            f.write(data)
    if name.lower().endswith(".pdf"):
        return pdf_to_text(data)
    return decode_bytes(data)


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------

FIELDS = ["file_number", "call_sign", "kind", "location", "site_id", "lat", "lon",
          "hemisphere_assumed", "coord_source", "status", "date_filed", "grant_date",
          "notice_date", "notice_report", "description", "url"]

LOC_FIELDS = ["site_id", "location", "lat", "lon", "call_sign", "file_number", "kind",
              "status", "as_of", "first_filed", "first_sta", "first_granted",
              "date_filed", "grant_date", "description", "url"]


def rows_from_entry(entry, url):
    base = {
        "file_number": entry["file_number"],
        "call_sign": entry["call_sign"],
        "description": entry["description"],
        "status": entry.get("action", ""),
        "date_filed": entry.get("date_filed", ""),
        "grant_date": entry.get("grant_date", ""),
        "notice_date": entry.get("notice_date", ""),
        "notice_report": entry.get("notice_report", ""),
        "url": url,
    }
    station_class = entry.get("station_class", "")
    sites = entry["sites"]
    if not sites:
        return [{
            **base,
            "kind": classify(entry["description"], "", station_class),
            "location": location_from_description(entry["description"]),
        }]
    rows = []
    for s in sites:
        loc = s.get("location") or location_from_description(entry["description"])
        rows.append({
            **base,
            **s,
            "kind": classify(entry["description"], s.get("site_id", ""), station_class, loc),
            "location": loc,
        })
    return rows


def event_date(row):
    return row.get("grant_date") or row.get("notice_date") or row.get("date_filed") or ""


def _min_date(values):
    vals = [v for v in values if v]
    return min(vals) if vals else ""


def filed_date(ev):
    """When this filing was submitted. Most notice entries omit 'Date Filed', but the file
    number carries the submission date (SES-LIC-20190405-00453 -> 2019-04-05), which beats
    the notice's publication date (a median ~1 month later, sometimes years)."""
    if ev.get("date_filed"):
        return ev["date_filed"]
    m = re.search(r"-(\d{4})(\d{2})(\d{2})-\d{5}$", ev.get("file_number") or "")
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ev.get("notice_date") or ""


def first_dates(events):
    """Earliest filing, STA and grant dates across one license's events.

    first_filed / first_sta use filed_date() (Date Filed, else the date in the file number,
    else the notice date);
    first_granted falls back to the notice date of an Actions Taken entry when it
    omits 'Date of Action'. Surrendered entries are ignored. For build timing,
    first_filed is a rough lower bound (sites are rarely built before filing),
    first_sta is roughly when the pad was ready to transmit, and first_granted is
    when construction could legally carry RF; none is a construction date, so
    treat them as bounds to check against imagery.
    """
    filed = _min_date(filed_date(ev)
                      for ev in events if ev.get("status") in ("pending", "granted", "sta"))
    sta = _min_date(filed_date(ev) for ev in events if ev.get("status") == "sta")
    granted = _min_date(ev.get("grant_date") or ev.get("notice_date")
                        for ev in events if ev.get("status") == "granted")
    return filed, sta, granted


def haversine_m(lat1, lon1, lat2, lon2):
    from math import asin, cos, radians, sin, sqrt
    r = 6371000.0
    p1, p2 = radians(lat1), radians(lat2)
    dphi = radians(lat2 - lat1)
    dlmb = radians(lon2 - lon1)
    a = sin(dphi / 2) ** 2 + cos(p1) * cos(p2) * sin(dlmb / 2) ** 2
    return 2 * r * asin(sqrt(a))


def _apply_action(state, action):
    if action == "surrendered":
        return "surrendered"
    if action == "granted":
        return "granted"
    if action == "pending" and state != "granted":
        return "pending"
    if action == "sta" and state not in ("granted", "pending"):
        return "sta"
    if state is None and action == "other":
        return "other"
    return state


def collapse_locations(rows):
    """One row per ground station.

    Each call sign is resolved on its own, so surrendering an old license does
    not erase a newer license at the same pad. A later notice that places the
    site outside the state named in the address is ignored (FCC typos such as
    42 N for Conrad, MT). Surviving licenses within 200 m are one station.
    first_filed / first_sta / first_granted are the earliest dates across every
    surviving license in the cluster, so a pad that was re-licensed keeps its
    original date. Entries without coordinates (most STAs) still count toward
    their call sign's status and dates; they just can't place the station.
    """
    groups = defaultdict(list)
    for row in rows:
        if row.get("kind") == "user_terminals":
            continue
        key = row.get("call_sign") or row.get("file_number") or ""
        if not isinstance(key, str) or not key.strip():
            key = row.get("file_number") or ""
        groups[key].append(row)

    active = []
    for events in groups.values():
        events.sort(key=event_date)
        state = None
        coord_row = None
        for ev in events:
            action = ev.get("status") or "other"
            state = _apply_action(state, action)
            if action == "surrendered":
                continue
            if not valid_coord(ev.get("lat"), ev.get("lon")):
                continue
            if not coords_plausible(ev["lat"], ev["lon"], ev.get("location") or ""):
                continue
            coord_row = ev
        if state not in ("granted", "pending", "sta") or coord_row is None:
            continue
        loc = dict(coord_row)
        loc["status"] = state
        loc["as_of"] = event_date(coord_row)
        loc["first_filed"], loc["first_sta"], loc["first_granted"] = first_dates(events)
        loc["site_id"] = display_name(loc.get("site_id"), loc.get("location"))
        loc["kind"] = classify(loc.get("description"), loc.get("site_id"), "", loc.get("location"))
        active.append(loc)

    parent = list(range(len(active)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(active)):
        for j in range(i + 1, len(active)):
            if haversine_m(active[i]["lat"], active[i]["lon"],
                           active[j]["lat"], active[j]["lon"]) <= 200:
                parent[find(j)] = find(i)

    clusters = defaultdict(list)
    for i, loc in enumerate(active):
        clusters[find(i)].append(loc)

    rank = {"granted": 2, "pending": 1, "sta": 0}
    locations = []
    for members in clusters.values():
        members.sort(key=lambda r: (rank.get(r["status"], -1), r.get("as_of") or ""))
        chosen = dict(members[-1])
        chosen["status"] = max(members, key=lambda r: rank.get(r["status"], -1))["status"]
        chosen["first_filed"] = _min_date(m.get("first_filed") for m in members)
        chosen["first_sta"] = _min_date(m.get("first_sta") for m in members)
        chosen["first_granted"] = _min_date(m.get("first_granted") for m in members)
        signs = []
        for m in members:
            cs = m.get("call_sign") or ""
            if cs and cs not in signs:
                signs.append(cs)
        chosen["call_sign"] = ";".join(signs)
        if any(m.get("kind") == "gateway" for m in members):
            named = [m for m in members if m.get("kind") == "gateway" and m.get("site_id")]
            if named:
                chosen["site_id"] = named[-1]["site_id"]
            chosen["kind"] = "gateway"
        elif any(m.get("kind") == "community_gateway" for m in members):
            chosen["kind"] = "community_gateway"
        locations.append(chosen)
    locations.sort(key=lambda r: (r.get("location") or "", r.get("site_id") or ""))
    return locations


def write_geojson(path, locations):
    features = []
    for loc in locations:
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [loc["lon"], loc["lat"]]},
            "properties": {
                "site_id": loc.get("site_id") or "",
                "location": loc.get("location") or "",
                "call_sign": loc.get("call_sign") or "",
                "file_number": loc.get("file_number") or "",
                "kind": loc.get("kind") or "",
                "status": loc.get("status") or "",
                "as_of": loc.get("as_of") or "",
                "first_filed": loc.get("first_filed") or "",
                "first_sta": loc.get("first_sta") or "",
                "first_granted": loc.get("first_granted") or "",
            },
        })
    with open(path, "w") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f)
    return len(features)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", help="text file of extra SES-... file numbers, one per line")
    ap.add_argument("--notices", help="text file of extra docs.fcc.gov public notice URLs")
    ap.add_argument("--out", default="data/fcc", help="output directory")
    ap.add_argument("--doc-from", type=int, default=359000,
                    help="first FCC DOC number to scan (Starlink gateways start ~2019)")
    ap.add_argument("--doc-to", type=int, default=0,
                    help="last DOC number to scan; 0 finds the latest posted attachment")
    ap.add_argument("--workers", type=int, default=16, help="concurrent notice probes")
    ap.add_argument("--no-scan", action="store_true",
                    help="skip the DOC-number scan; only use built-in and --notices URLs")
    ap.add_argument("--max-pages", type=int, default=50, help="cap on fcc.report pages if --crawl")
    ap.add_argument("--max-pdfs", type=int, default=2, help="PDFs to try per filing lacking coords")
    ap.add_argument("--delay", type=float, default=3.0, help="seconds between fcc.report requests")
    ap.add_argument("--contact", default="", help="email to put in User-Agent (polite)")
    ap.add_argument("--crawl", action="store_true",
                    help="also crawl fcc.report (Cloudflare usually blocks this)")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    cache_dir = os.path.join(args.out, ".cache")
    os.makedirs(cache_dir, exist_ok=True)
    rows = []

    notice_urls = []
    if not args.no_scan:
        doc_to = args.doc_to or latest_doc_id(workers=args.workers)
        print(f"[scan] latest attachment is DOC-{doc_to}")
        notice_urls.extend(scan_notices(args.doc_from, doc_to, args.out, args.workers))
    else:
        notice_urls.extend(DEFAULT_NOTICES)
    if args.notices:
        notice_urls.extend(load_lines(args.notices))
    # De-dupe, keep order.
    notice_urls = list(dict.fromkeys(notice_urls))

    print(f"[notice] downloading {len(notice_urls)} notices")
    texts = {}
    with ThreadPoolExecutor(max_workers=min(8, args.workers)) as pool:
        futs = {pool.submit(download_text, url, cache_dir): url for url in notice_urls}
        done = 0
        for fut in as_completed(futs):
            url = futs[fut]
            texts[url] = fut.result() or ""
            done += 1
            if done % 50 == 0 or done == len(notice_urls):
                print(f"[notice] {done}/{len(notice_urls)}")

    seeds = list(DEFAULT_SEEDS) + (load_lines(args.seeds) if args.seeds else [])
    for url in notice_urls:
        for entry in parse_public_notice(texts.get(url) or ""):
            seeds.append(entry["file_number"])
            rows.extend(rows_from_entry(entry, url))

    if args.crawl:
        fetch = Fetcher(cache_dir, args.delay, args.contact)
        queue, seen = deque(dict.fromkeys(seeds)), set()
        while queue and len(seen) < args.max_pages:
            if fetch.blocked:
                print("fcc.report blocked the crawl; using public notices only.", file=sys.stderr)
                break
            fno = queue.popleft()
            if fno in seen:
                continue
            seen.add(fno)
            print(f"[{len(seen)}/{args.max_pages}] {fno}  (queue {len(queue)})")
            html = fetch.get(FCC_REPORT.format(fno))
            if not html or "Just a moment" in html:
                if html and "Just a moment" in html:
                    print("fcc.report returned a Cloudflare challenge; stopping.", file=sys.stderr)
                continue
            meta, sites, pdfs, related = parse_filing_page(html, fno)
            if "SpaceX" not in meta["applicant"]:
                continue
            queue.extend(r for r in related if r not in seen)
            if not sites:
                for pdf_url in pdfs[: args.max_pdfs]:
                    sites = parse_schedule_b_sites(pdf_to_text(fetch.get(pdf_url, binary=True)))
                    if sites:
                        break
            loc = location_from_description(meta["description"])
            for s in sites or [{}]:
                row = {**meta, **s,
                       "kind": classify(meta["description"], s.get("site_id", "")),
                       "location": s.get("location") or loc}
                if s.get("lat") is not None and not valid_coord(s.get("lat"), s.get("lon")):
                    row["lat"] = row["lon"] = None
                rows.append(row)

    filings_path = os.path.join(args.out, "filings.csv")
    with open(filings_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    locations = collapse_locations(rows)
    loc_path = os.path.join(args.out, "locations.csv")
    with open(loc_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOC_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(locations)
    geo_n = write_geojson(os.path.join(args.out, "locations.geojson"), locations)

    by_status = defaultdict(int)
    for loc in locations:
        by_status[loc["status"]] += 1
    summary = ", ".join(f"{n} {k}" for k, n in sorted(by_status.items()))
    n_sta = sum(1 for loc in locations if loc.get("first_sta"))
    print(f"\n{len(rows)} filing rows, {len(locations)} ground stations ({summary}); "
          f"{n_sta} with an STA date")
    print(f"  {filings_path}")
    print(f"  {loc_path}")
    print(f"  {os.path.join(args.out, 'locations.geojson')} ({geo_n} points)")


if __name__ == "__main__":
    main()

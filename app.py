"""
Google -> Instagram Profile Scraper with Streamlit UI.

Searches Google for Instagram profiles matching a query
(e.g. "site:instagram.com + fitness trainer in St. Louis, MO"),
normalizes Reels/post URLs to their parent profile URL, and
displays the discovered profiles in a Streamlit interface.

Run with:
    streamlit run app.py

Note on terms of service:
- This script queries Google search result pages and reads public
  Instagram profile pages. Both Google and Instagram restrict
  automated access in their ToS. Use responsibly, respect
  rate limits, and prefer official APIs for production use.
"""

from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field
from typing import Iterable
from urllib.parse import parse_qs, unquote, urlparse

import requests
import streamlit as st
from bs4 import BeautifulSoup

# -------------------- Configuration --------------------

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_5) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
]

REQUEST_TIMEOUT = 15
MIN_DELAY = 1.5
MAX_DELAY = 3.5

# Instagram reserved paths that are NOT usernames.
RESERVED_PATHS = {
    "p", "reel", "reels", "tv", "stories", "explore", "accounts",
    "directory", "about", "developer", "legal", "press", "api",
    "privacy", "safety", "web", "session", "challenge", "ads",
    "blog", "help", "fragment", "graphql", "_n", "_u",
}

USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")


# -------------------- Data model --------------------

@dataclass
class InstagramProfile:
    username: str
    profile_url: str
    bio: str = ""
    full_name: str = ""
    follower_count: str = ""
    following_count: str = ""
    posts_count: str = ""
    email: str = ""
    phone: str = ""
    website: str = ""
    external_url: str = ""  # legacy alias retained for compatibility
    is_verified: bool = False
    is_private: bool = False
    source_urls: list[str] = field(default_factory=list)
    niches: list[str] = field(default_factory=list)
    country: str = ""
    state: str = ""
    city: str = ""
    error: str = ""


# -------------------- HTTP helpers --------------------

def _headers() -> dict[str, str]:
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;"
            "q=0.9,image/webp,*/*;q=0.8"
        ),
    }


def _polite_sleep() -> None:
    time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))


# -------------------- Search backends --------------------

class SearchBlocked(RuntimeError):
    """Raised when a search backend returns a CAPTCHA / rate-limit page."""


def _dedup_preserve(urls: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


# Module-level default — overridden from the UI via run_search(..., max_pages=).
DEFAULT_MAX_PAGES = 5


def _ddg_extract_urls(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[str] = []
    # Result anchors live inside .result__body — restrict to that container
    # so we don't pick up header / footer / sidebar links.
    for result in soup.select("div.result, div.web-result"):
        for a in result.select("a[href]"):
            href = a.get("href", "")
            if href.startswith("//duckduckgo.com/l/") or "/l/?uddg=" in href:
                target = parse_qs(urlparse(href).query).get("uddg", [None])[0]
                if target:
                    out.append(unquote(target))
                    break  # one URL per result block
            elif href.startswith("http"):
                out.append(href)
                break
    return out


def duckduckgo_search_urls(
    query: str, num: int = 30, max_pages: int = DEFAULT_MAX_PAGES
) -> list[str]:
    """
    Scrape DuckDuckGo's HTML endpoint with pagination.
    DDG returns ~30 results per page; offset bumps by 30 (`s` param).
    """
    collected: list[str] = []
    offset = 0
    page = 0

    while page < max_pages:
        data = {"q": query}
        if offset > 0:
            data["s"] = str(offset)
            data["dc"] = str(offset)
        resp = requests.post(
            "https://html.duckduckgo.com/html/",
            data=data,
            headers={**_headers(), "Referer": "https://html.duckduckgo.com/"},
            timeout=REQUEST_TIMEOUT,
        )
        if resp.status_code == 403:
            # DDG rate-limited us; stop with what we have.
            break
        resp.raise_for_status()
        page_urls = _ddg_extract_urls(resp.text)
        if not page_urls:
            break  # end of index
        before = len(_dedup_preserve(collected))
        collected.extend(page_urls)
        if len(_dedup_preserve(collected)) == before:
            break  # page returned only duplicates → exhausted
        offset += len(page_urls)
        page += 1
        time.sleep(random.uniform(1.5, 3.0))

    return _dedup_preserve(collected)


_ATTACHED_DRIVER = None


def _get_attached_driver(debug_address: str = "127.0.0.1:9222"):
    """Attach Selenium to a Chrome already running with --remote-debugging-port."""
    global _ATTACHED_DRIVER
    if _ATTACHED_DRIVER is not None:
        try:
            _ = _ATTACHED_DRIVER.current_url  # liveness check
            return _ATTACHED_DRIVER
        except Exception:
            _ATTACHED_DRIVER = None

    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
    except ImportError as exc:
        raise SearchBlocked(
            "selenium not installed. Run: py -m pip install selenium"
        ) from exc

    opts = Options()
    opts.add_experimental_option("debuggerAddress", debug_address)
    try:
        _ATTACHED_DRIVER = webdriver.Chrome(options=opts)
    except Exception as exc:
        raise SearchBlocked(
            f"Could not attach to Chrome at {debug_address}. Make sure you "
            "launched Chrome with --remote-debugging-port=9222 (see the "
            "instructions in the sidebar). Error: " + str(exc)
        ) from exc
    return _ATTACHED_DRIVER


def _notify_captcha() -> None:
    """Audible beep + Windows toast when a CAPTCHA needs the user's attention."""
    # 1) Audible beep — repeated rising tones so it's hard to miss.
    try:
        import winsound
        for freq in (880, 1100, 1320):
            winsound.Beep(freq, 250)
    except Exception:
        # winsound is Windows-only; fall back silently elsewhere.
        try:
            print("\a", end="", flush=True)
        except Exception:
            pass

    # 2) Windows toast via PowerShell (no extra dependency).
    try:
        import subprocess
        ps_cmd = (
            "[Windows.UI.Notifications.ToastNotificationManager, "
            "Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
            "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument; "
            "$xml.LoadXml('<toast><visual><binding template=\"ToastText02\">"
            "<text id=\"1\">InstaScraper</text>"
            "<text id=\"2\">CAPTCHA — please solve it in the Chrome window.</text>"
            "</binding></visual></toast>'); "
            "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
            "[Windows.UI.Notifications.ToastNotificationManager]::"
            "CreateToastNotifier('InstaScraper').Show($toast);"
        )
        subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
    except Exception:
        pass


def attached_chrome_search_urls(
    query: str,
    num: int = 30,
    debug_address: str = "127.0.0.1:9222",
    max_pages: int = DEFAULT_MAX_PAGES,
    captcha_cb=None,
) -> list[str]:
    """Drive the user's already-open, already-logged-in Chrome (paginated)."""
    from urllib.parse import quote_plus
    from selenium.webdriver.common.by import By

    driver = _get_attached_driver(debug_address)

    collected: list[str] = []
    per_page = 10
    start = 0

    for page_idx in range(max_pages):
        url = (
            f"https://www.google.com/search?q={quote_plus(query)}"
            f"&num={per_page}&start={start}&hl=en"
        )
        driver.get(url)
        time.sleep(random.uniform(2.0, 4.0))

        current = driver.current_url or ""
        page_html = driver.page_source or ""

        # CAPTCHA wall: wait up to 3 minutes for manual solve, then retry.
        if "/sorry/" in current or "unusual traffic" in page_html.lower():
            # Bring Chrome to the foreground so the user sees the CAPTCHA.
            try:
                driver.switch_to.window(driver.current_window_handle)
                driver.execute_script("window.focus();")
            except Exception:
                pass
            # Audible + toast notification.
            _notify_captcha()
            # Caller-supplied callback (e.g. Streamlit toast/banner).
            if captcha_cb:
                try:
                    captcha_cb()
                except Exception:
                    pass

            deadline = time.time() + 180
            last_beep = time.time()
            while time.time() < deadline:
                time.sleep(2)
                current = driver.current_url or ""
                if "/sorry/" not in current:
                    page_html = driver.page_source or ""
                    break
                # Re-beep every 30s so the user notices if they walked away.
                if time.time() - last_beep > 30:
                    _notify_captcha()
                    last_beep = time.time()
            else:
                raise SearchBlocked(
                    "CAPTCHA not solved within 3 minutes. Solve it in the "
                    "Chrome window and re-run."
                )

        page_urls: list[str] = []
        for a in driver.find_elements(By.CSS_SELECTOR, "a"):
            href = a.get_attribute("href") or ""
            if "instagram.com" in href:
                page_urls.append(href)
            elif href.startswith("https://www.google.com/url?"):
                target = parse_qs(urlparse(href).query).get("q", [None])[0]
                if target and "instagram.com" in target:
                    page_urls.append(unquote(target))

        if not page_urls:
            break
        before = len(_dedup_preserve(collected))
        collected.extend(page_urls)
        if len(_dedup_preserve(collected)) == before:
            break  # nothing new on this page
        start += per_page

    return _dedup_preserve(collected)


def run_search(
    backend: str,
    query: str,
    num: int,
    api_key: str = "",
    max_pages: int = DEFAULT_MAX_PAGES,
    captcha_cb=None,
) -> list[str]:
    if backend == "DuckDuckGo":
        return duckduckgo_search_urls(query, num, max_pages=max_pages)
    if backend == "Google (my Chrome)":
        return attached_chrome_search_urls(
            query, num,
            debug_address=api_key or "127.0.0.1:9222",
            max_pages=max_pages,
            captcha_cb=captcha_cb,
        )
    raise ValueError(f"Unknown backend: {backend}")


# -------------------- URL normalization --------------------

def normalize_to_profile(url: str) -> tuple[str | None, str]:
    """
    Reduce any instagram.com URL to (username, profile_url).
    Returns (None, "") if no profile can be inferred.

    Handles:
      - instagram.com/<user>            -> profile
      - instagram.com/<user>/           -> profile
      - instagram.com/<user>/?hl=en     -> profile
      - instagram.com/p/<code>/         -> not a profile (needs fetch)
      - instagram.com/reel/<code>/      -> not a profile (needs fetch)
      - instagram.com/reels/<code>/     -> not a profile (needs fetch)
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        return None, ""

    if "instagram.com" not in parsed.netloc:
        return None, ""

    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        return None, ""

    first = parts[0].lower()
    if first in {"p", "reel", "reels", "tv"}:
        # Post/Reel — caller must resolve to a profile.
        return None, ""

    if first in RESERVED_PATHS:
        return None, ""

    if not USERNAME_RE.match(parts[0]):
        return None, ""

    username = parts[0]
    return username, f"https://www.instagram.com/{username}/"


def resolve_post_to_profile(post_url: str) -> str | None:
    """Fetch a Reel/post page and try to recover the owner username."""
    try:
        resp = requests.get(
            post_url, headers=_headers(), timeout=REQUEST_TIMEOUT
        )
        if resp.status_code != 200:
            return None
    except requests.RequestException:
        return None

    # Try og:url, then canonical, then any embedded "owner":{"username":"…"}.
    soup = BeautifulSoup(resp.text, "html.parser")

    for selector, attr in [
        (('meta', {"property": "og:url"}), "content"),
        (('link', {"rel": "canonical"}), "href"),
    ]:
        tag = soup.find(*selector)
        if tag and tag.get(attr):
            username, _ = normalize_to_profile(tag[attr])
            if username:
                return username

    m = re.search(r'"owner":\s*\{[^}]*"username":"([A-Za-z0-9._]+)"', resp.text)
    if m:
        return m.group(1)

    m = re.search(r'"username":"([A-Za-z0-9._]+)"', resp.text)
    if m:
        return m.group(1)

    return None


# -------------------- Niche classification --------------------

NICHE_KEYWORDS: dict[str, list[str]] = {
    "Fitness": [
        "fitness", "trainer", "coach", "gym", "crossfit", "bodybuild",
        "yoga", "pilates", "athlete", "workout", "personal trainer", "pt ",
    ],
    "Fashion": [
        "fashion", "stylist", "model", "boutique", "ootd", "streetwear",
        "designer", "apparel", "clothing",
    ],
    "Beauty": [
        "makeup", "mua", "beauty", "lash", "brow", "nail", "skincare",
        "esthetician", "cosmetolog", "hair stylist", "hairstylist", "salon",
        "barber",
    ],
    "Food": [
        "chef", "restaurant", "foodie", "bakery", "baker", "cafe", "coffee",
        "catering", "bartender", "mixologist", "kitchen", "eats",
    ],
    "Travel": [
        "travel", "wanderlust", "explorer", "nomad", "tourism", "adventure",
        "backpack",
    ],
    "Technology": [
        "developer", "engineer", "software", "saas", "ai ", "tech", "startup",
        "founder", "cto", "cybersecurity", "data scientist",
    ],
    "Business": [
        "ceo", "entrepreneur", "consultant", "marketing", "agency", "realtor",
        "real estate", "broker", "investor", "sales", "coach", "founder",
        "owner",
    ],
    "Education": [
        "teacher", "tutor", "educator", "professor", "coach", "school",
        "learn", "course", "mentor",
    ],
    "Lifestyle": [
        "lifestyle", "mom", "dad", "family", "blogger", "influencer", "daily",
        "vlog",
    ],
    "Health": [
        "nutrition", "dietitian", "wellness", "therapist", "doctor", "dr.",
        "clinic", "chiropract", "physio", "mental health", "holistic",
    ],
    "Art": [
        "artist", "painter", "illustrator", "tattoo", "sketch", "gallery",
        "sculpt",
    ],
    "Photography": [
        "photographer", "photography", "photo", "videographer", "cinemato",
        "filmmaker",
    ],
    "Music": [
        "musician", "dj", "producer", "rapper", "singer", "guitarist",
        "drummer", "band ", "vocalist",
    ],
    "Automotive": [
        "auto", "car ", "motorcycle", "biker", "detailing", "dealership",
    ],
    "Pets": [
        "dog", "cat", "puppy", "pet ", "vet", "groomer", "trainer dog",
    ],
}


def classify_niches(text: str) -> list[str]:
    """Tag a bio/full-name with one or more niches via keyword match."""
    if not text:
        return []
    blob = f" {text.lower()} "
    matched: list[str] = []
    for niche, keywords in NICHE_KEYWORDS.items():
        if any(k in blob for k in keywords):
            matched.append(niche)
    return matched or ["Uncategorized"]


# -------------------- Geographic parsing --------------------

# Compact reference table — extend as needed.
US_STATES: dict[str, str] = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska",
    "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "DC": "District of Columbia",
}
US_STATE_NAMES = {v.lower(): v for v in US_STATES.values()}

# Major cities per US state (top ~5 by population). Extend as needed.
US_CITIES: dict[str, list[str]] = {
    "Alabama": ["Birmingham", "Montgomery", "Huntsville", "Mobile", "Tuscaloosa"],
    "Alaska": ["Anchorage", "Fairbanks", "Juneau", "Sitka", "Ketchikan"],
    "Arizona": ["Phoenix", "Tucson", "Mesa", "Chandler", "Scottsdale"],
    "Arkansas": ["Little Rock", "Fort Smith", "Fayetteville", "Springdale", "Jonesboro"],
    "California": ["Los Angeles", "San Diego", "San Jose", "San Francisco", "Sacramento", "Fresno", "Long Beach", "Oakland"],
    "Colorado": ["Denver", "Colorado Springs", "Aurora", "Fort Collins", "Lakewood", "Boulder"],
    "Connecticut": ["Bridgeport", "New Haven", "Stamford", "Hartford", "Waterbury"],
    "Delaware": ["Wilmington", "Dover", "Newark", "Middletown", "Smyrna"],
    "Florida": ["Jacksonville", "Miami", "Tampa", "Orlando", "St. Petersburg", "Hialeah", "Tallahassee", "Fort Lauderdale"],
    "Georgia": ["Atlanta", "Augusta", "Columbus", "Macon", "Savannah", "Athens"],
    "Hawaii": ["Honolulu", "Hilo", "Kailua", "Kaneohe", "Waipahu"],
    "Idaho": ["Boise", "Meridian", "Nampa", "Idaho Falls", "Pocatello"],
    "Illinois": ["Chicago", "Aurora", "Naperville", "Joliet", "Rockford", "Springfield"],
    "Indiana": ["Indianapolis", "Fort Wayne", "Evansville", "South Bend", "Carmel"],
    "Iowa": ["Des Moines", "Cedar Rapids", "Davenport", "Sioux City", "Iowa City"],
    "Kansas": ["Wichita", "Overland Park", "Kansas City", "Olathe", "Topeka"],
    "Kentucky": ["Louisville", "Lexington", "Bowling Green", "Owensboro", "Covington"],
    "Louisiana": ["New Orleans", "Baton Rouge", "Shreveport", "Lafayette", "Lake Charles"],
    "Maine": ["Portland", "Lewiston", "Bangor", "South Portland", "Auburn"],
    "Maryland": ["Baltimore", "Frederick", "Rockville", "Gaithersburg", "Bowie", "Annapolis"],
    "Massachusetts": ["Boston", "Worcester", "Springfield", "Cambridge", "Lowell"],
    "Michigan": ["Detroit", "Grand Rapids", "Warren", "Sterling Heights", "Ann Arbor", "Lansing"],
    "Minnesota": ["Minneapolis", "St. Paul", "Rochester", "Duluth", "Bloomington"],
    "Mississippi": ["Jackson", "Gulfport", "Southaven", "Hattiesburg", "Biloxi"],
    "Missouri": ["Kansas City", "St. Louis", "Springfield", "Columbia", "Independence"],
    "Montana": ["Billings", "Missoula", "Great Falls", "Bozeman", "Helena"],
    "Nebraska": ["Omaha", "Lincoln", "Bellevue", "Grand Island", "Kearney"],
    "Nevada": ["Las Vegas", "Henderson", "Reno", "North Las Vegas", "Sparks"],
    "New Hampshire": ["Manchester", "Nashua", "Concord", "Derry", "Dover"],
    "New Jersey": ["Newark", "Jersey City", "Paterson", "Elizabeth", "Edison", "Trenton"],
    "New Mexico": ["Albuquerque", "Las Cruces", "Rio Rancho", "Santa Fe", "Roswell"],
    "New York": ["New York", "Buffalo", "Rochester", "Yonkers", "Syracuse", "Albany"],
    "North Carolina": ["Charlotte", "Raleigh", "Greensboro", "Durham", "Winston-Salem", "Asheville"],
    "North Dakota": ["Fargo", "Bismarck", "Grand Forks", "Minot", "West Fargo"],
    "Ohio": ["Columbus", "Cleveland", "Cincinnati", "Toledo", "Akron", "Dayton"],
    "Oklahoma": ["Oklahoma City", "Tulsa", "Norman", "Broken Arrow", "Edmond"],
    "Oregon": ["Portland", "Eugene", "Salem", "Gresham", "Hillsboro", "Bend"],
    "Pennsylvania": ["Philadelphia", "Pittsburgh", "Allentown", "Erie", "Reading", "Harrisburg"],
    "Rhode Island": ["Providence", "Warwick", "Cranston", "Pawtucket", "East Providence"],
    "South Carolina": ["Charleston", "Columbia", "North Charleston", "Mount Pleasant", "Greenville"],
    "South Dakota": ["Sioux Falls", "Rapid City", "Aberdeen", "Brookings", "Watertown"],
    "Tennessee": ["Nashville", "Memphis", "Knoxville", "Chattanooga", "Clarksville"],
    "Texas": ["Houston", "San Antonio", "Dallas", "Austin", "Fort Worth", "El Paso", "Arlington", "Plano"],
    "Utah": ["Salt Lake City", "West Valley City", "Provo", "West Jordan", "Orem"],
    "Vermont": ["Burlington", "South Burlington", "Rutland", "Essex Junction", "Montpelier"],
    "Virginia": ["Virginia Beach", "Norfolk", "Chesapeake", "Richmond", "Arlington", "Alexandria"],
    "Washington": ["Seattle", "Spokane", "Tacoma", "Vancouver", "Bellevue", "Olympia"],
    "West Virginia": ["Charleston", "Huntington", "Morgantown", "Parkersburg", "Wheeling"],
    "Wisconsin": ["Milwaukee", "Madison", "Green Bay", "Kenosha", "Racine"],
    "Wyoming": ["Cheyenne", "Casper", "Laramie", "Gillette", "Rock Springs"],
    "District of Columbia": ["Washington"],
}

COUNTRY_KEYWORDS: dict[str, list[str]] = {
    "United States": ["usa", "u.s.a", "united states", "🇺🇸"],
    "United Kingdom": ["uk", "united kingdom", "england", "london", "🇬🇧"],
    "Canada": ["canada", "toronto", "vancouver", "montreal", "🇨🇦"],
    "Australia": ["australia", "sydney", "melbourne", "🇦🇺"],
    "India": ["india", "mumbai", "delhi", "bengaluru", "bangalore", "🇮🇳"],
    "Germany": ["germany", "berlin", "munich", "🇩🇪"],
    "France": ["france", "paris", "🇫🇷"],
    "Brazil": ["brazil", "brasil", "🇧🇷"],
    "Mexico": ["mexico", "méxico", "cdmx", "🇲🇽"],
    "UAE": ["dubai", "abu dhabi", "uae", "🇦🇪"],
}

# "City, ST" — the canonical US bio pattern.
CITY_STATE_RE = re.compile(
    r"([A-Z][A-Za-z.\-' ]{1,40}),\s*([A-Z]{2})(?![A-Za-z])"
)
# "City, State Name"
CITY_STATE_NAME_RE = re.compile(
    r"([A-Z][A-Za-z.\-' ]{1,40}),\s*([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)"
)


def parse_location(text: str) -> tuple[str, str, str]:
    """Best-effort (country, state, city) extraction from free-text bio."""
    if not text:
        return "", "", ""

    country = state = city = ""

    # Try US-style "City, ST"
    m = CITY_STATE_RE.search(text)
    if m:
        candidate_city = m.group(1).strip()
        candidate_state = m.group(2).upper()
        if candidate_state in US_STATES:
            country = "United States"
            state = US_STATES[candidate_state]
            city = candidate_city

    # Try US-style "City, Full State Name"
    if not state:
        for m in CITY_STATE_NAME_RE.finditer(text):
            candidate_state = m.group(2).strip().lower()
            if candidate_state in US_STATE_NAMES:
                country = "United States"
                state = US_STATE_NAMES[candidate_state]
                city = m.group(1).strip()
                break

    # Country fallback from keywords / flags
    if not country:
        low = text.lower()
        for c, keys in COUNTRY_KEYWORDS.items():
            if any(k in low for k in keys):
                country = c
                break

    return country or "Unknown", state or "Unknown", city or "Unknown"


# -------------------- Follower extraction --------------------

FOLLOWERS_RE = re.compile(
    r"([\d,.]+\s*[KMB]?)\s+Followers", re.IGNORECASE
)


def extract_follower_count(og_description: str) -> str:
    """Pull follower count out of Instagram's og:description string."""
    if not og_description:
        return ""
    m = FOLLOWERS_RE.search(og_description)
    return m.group(1).strip() if m else ""


# -------------------- Profile enrichment --------------------

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# Phone: tolerates +country, parens, spaces, dots, dashes. 7-15 digits total.
PHONE_RE = re.compile(
    r"(?:(?<!\d)(?:\+?\d{1,3}[\s.\-]?)?"
    r"(?:\(\d{1,4}\)[\s.\-]?|\d{1,4}[\s.\-]?)"
    r"\d{1,4}[\s.\-]?\d{2,4}[\s.\-]?\d{2,4})(?!\d)"
)

# URL in bio: catches http(s)://... and bare domains like example.com / linktr.ee/x
URL_RE = re.compile(
    r"\b((?:https?://|www\.)[^\s,;]+|"
    r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+"
    r"(?:com|net|org|io|co|app|me|link|bio|store|shop|live|tv|tech|design|"
    r"agency|studio|club|ai|so|xyz|info|biz|us|uk|ca|au|de|fr|ee|ly|gg|to|"
    r"page|site|online|space|fit|fitness|coach|salon|studio|art|photography)"
    r"(?:/[^\s,;]*)?)",
    re.IGNORECASE,
)


def extract_contact_info(text: str) -> tuple[str, str, str]:
    """Return (email, phone, website) extracted from a bio / free-text blob."""
    if not text:
        return "", "", ""

    email = ""
    m = EMAIL_RE.search(text)
    if m:
        email = m.group(0)

    phone = ""
    for m in PHONE_RE.finditer(text):
        candidate = m.group(0).strip()
        # Require at least 7 digits so we don't catch "100K" / dates / years.
        digits = sum(ch.isdigit() for ch in candidate)
        if 7 <= digits <= 15:
            phone = candidate
            break

    website = ""
    for m in URL_RE.finditer(text):
        candidate = m.group(0).rstrip(".,;:)]")
        # Skip the email's own domain.
        if email and email.split("@", 1)[1].lower() in candidate.lower():
            continue
        # Keep the URL exactly as it appeared in the bio (linktr.ee/x stays
        # as linktr.ee/x; https://example.com stays as https://example.com).
        website = candidate
        break

    return email, phone, website


# (Chrome-based deep enrichment removed)


def fetch_profile_meta(username: str) -> tuple[str, str, str]:
    """Return (full_name, bio, error) for a public Instagram profile."""
    url = f"https://www.instagram.com/{username}/"
    try:
        resp = requests.get(url, headers=_headers(), timeout=REQUEST_TIMEOUT)
    except requests.RequestException as exc:
        return "", "", f"network error: {exc}"

    if resp.status_code == 404:
        return "", "", "profile not found"
    if resp.status_code != 200:
        return "", "", f"http {resp.status_code}"

    soup = BeautifulSoup(resp.text, "html.parser")
    desc_tag = soup.find("meta", {"property": "og:description"})
    title_tag = soup.find("meta", {"property": "og:title"})

    bio = desc_tag["content"] if desc_tag and desc_tag.get("content") else ""
    full_name = ""
    if title_tag and title_tag.get("content"):
        # og:title looks like:  "Full Name (@username) • Instagram photos and videos"
        m = re.match(r"^(.*?)\s*\(@", title_tag["content"])
        if m:
            full_name = m.group(1).strip()

    return full_name, bio, ""


# -------------------- Orchestration --------------------

def collect_profiles(
    queries: list[dict],
    num_results: int,
    enrich: bool,
    backend: str = "DuckDuckGo",
    api_key: str = "",
    search_delay: tuple[float, float] = (MIN_DELAY, MAX_DELAY),
    max_pages: int = DEFAULT_MAX_PAGES,
    progress_cb=None,
    captcha_cb=None,
) -> list[InstagramProfile]:
    """
    Run the full pipeline.

    `queries` is a list of dicts:
        {"query": str, "country": str, "state": str, "city": str}
    Each profile inherits the (country, state, city) of the query that
    found it — so we trust what the user searched for instead of guessing
    from the bio.
    """
    lo, hi = search_delay

    # Map each URL to the geography of the FIRST query that found it.
    url_origin: dict[str, dict[str, str]] = {}
    ordered_urls: list[str] = []

    for idx, q in enumerate(queries):
        q_str = q["query"]
        try:
            page_urls = run_search(
                backend, q_str, num_results,
                api_key=api_key,
                max_pages=max_pages,
                captcha_cb=captcha_cb,
            )
        except SearchBlocked:
            raise
        for u in page_urls:
            if u not in url_origin:
                url_origin[u] = {
                    "country": q.get("country", ""),
                    "state": q.get("state", ""),
                    "city": q.get("city", ""),
                }
                ordered_urls.append(u)
        if idx < len(queries) - 1:
            time.sleep(random.uniform(lo, hi))

    ig_urls = [u for u in ordered_urls if "instagram.com" in urlparse(u).netloc]

    profiles: dict[str, InstagramProfile] = {}

    total = len(ig_urls)
    for idx, url in enumerate(ig_urls, start=1):
        if progress_cb:
            progress_cb(idx, total, url)

        username, profile_url = normalize_to_profile(url)

        if username is None:
            # Possibly a post/reel — try to resolve to its owner.
            parsed = urlparse(url)
            parts = [p for p in parsed.path.split("/") if p]
            if parts and parts[0].lower() in {"p", "reel", "reels", "tv"}:
                resolved = resolve_post_to_profile(url)
                _polite_sleep()
                if resolved:
                    username = resolved
                    profile_url = f"https://www.instagram.com/{username}/"

        if not username:
            continue

        if username in profiles:
            profiles[username].source_urls.append(url)
            continue

        origin = url_origin.get(url, {})
        profile = InstagramProfile(
            username=username,
            profile_url=profile_url,
            source_urls=[url],
            country=origin.get("country", ""),
            state=origin.get("state", ""),
            city=origin.get("city", ""),
        )

        if enrich:
            full_name, bio, err = fetch_profile_meta(username)
            profile.full_name = full_name
            profile.bio = bio
            profile.follower_count = extract_follower_count(bio)
            profile.error = err
            _polite_sleep()

        # Contact extraction from bio + full name.
        contact_text = f"{profile.full_name} {profile.bio}"
        email, phone, website = extract_contact_info(contact_text)
        profile.email = email
        profile.phone = phone
        profile.website = website
        if not profile.external_url and website:
            profile.external_url = website  # back-compat

        # Niche classification still uses bio text.
        profile.niches = classify_niches(contact_text)

        # Geography fallback: if the query didn't have one (rare), parse bio.
        if not profile.country:
            c, s, ct = parse_location(contact_text)
            profile.country, profile.state, profile.city = c, s, ct
        if not profile.country:
            profile.country = "Unknown"
        if not profile.state:
            profile.state = "Unknown"
        if not profile.city:
            profile.city = "Unknown"

        profiles[username] = profile

    return list(profiles.values())


# -------------------- Streamlit UI --------------------

def _profile_row(p: InstagramProfile) -> dict:
    return {
        "Username": p.username,
        "Full name": p.full_name,
        "Profile URL": p.profile_url,
        "Followers": p.follower_count,
        "Following": p.following_count,
        "Posts": p.posts_count,
        "Email": p.email,
        "Phone": p.phone,
        "Website": p.website or p.external_url,
        "Verified": "✓" if p.is_verified else "",
        "Private": "🔒" if p.is_private else "",
        "Niches": ", ".join(p.niches),
        "Country": p.country,
        "State": p.state,
        "City": p.city,
        "Bio": p.bio,
        "Sources": len(p.source_urls),
        "Error": p.error,
    }


def render_results(profiles: Iterable[InstagramProfile]) -> None:
    profiles = list(profiles)

    # Belt-and-suspenders dedup in case the caller passes a merged list.
    seen: set[str] = set()
    unique: list[InstagramProfile] = []
    for p in profiles:
        key = p.username.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(p)

    uncategorized = sum(
        1 for p in unique if p.niches == ["Uncategorized"] or not p.niches
    )
    st.subheader(
        f"{len(unique)} unique profile(s) "
        f"({uncategorized} uncategorized kept)"
    )

    if not unique:
        st.info(
            "No Instagram profiles were extracted. "
            "Google may have served a CAPTCHA, or the query returned no IG "
            "results. Try again in a moment or refine the query."
        )
        return

    # ---- Filters (niche + website presence) ----
    st.markdown("### Filter results")
    fcol1, fcol2 = st.columns([2, 1])
    with fcol1:
        all_niches = sorted({n for p in unique for n in p.niches})
        selected_niches = st.multiselect(
            "Niches", options=all_niches, default=all_niches
        )
    with fcol2:
        website_filter = st.selectbox(
            "Website in bio",
            options=[
                "All profiles",
                "Only WITHOUT website (web-design leads)",
                "Only WITH website",
            ],
            index=0,
            help=(
                "Pick 'Only WITHOUT website' to surface businesses that "
                "haven't put a site link in their bio — prime targets if "
                "you're pitching web design."
            ),
        )

    filtered = [
        p for p in unique
        if any(n in selected_niches for n in p.niches)
    ]
    if website_filter == "Only WITHOUT website (web-design leads)":
        filtered = [p for p in filtered if not (p.website or p.external_url)]
    elif website_filter == "Only WITH website":
        filtered = [p for p in filtered if (p.website or p.external_url)]

    st.markdown(f"**Showing {len(filtered)} of {len(unique)} profiles**")

    # ---- Table view ----
    st.dataframe(
        [_profile_row(p) for p in filtered],
        use_container_width=True,
    )

    # ---- Hierarchical drill-down ----
    st.markdown("### Drill-down: Country › State › City › Niches")
    for st_name in sorted({p.state for p in filtered}):
        st_profiles = [p for p in filtered if p.state == st_name]
        with st.expander(
            f"{st_name}  ({len(st_profiles)} profiles)"
        ):
            for city_name in sorted({p.city for p in st_profiles}):
                city_profiles = [p for p in st_profiles if p.city == city_name]
                city_niches = sorted({
                    n for p in city_profiles for n in p.niches
                })
                st.markdown(
                    f"**{city_name}** — {len(city_profiles)} profile(s) · "
                    f"niches: {', '.join(city_niches)}"
                )
                for p in city_profiles:
                    tag_line = "  ".join(f"`{n}`" for n in p.niches)
                    follower_line = (
                        f" · 👥 {p.follower_count}" if p.follower_count else ""
                    )
                    st.markdown(
                        f"- [@{p.username}]({p.profile_url})"
                        f"{follower_line} — {tag_line}"
                    )
                    if p.full_name:
                        st.caption(p.full_name)
                    if p.bio:
                        st.caption(p.bio)
                st.divider()

    # ---- Download ----
    import csv
    import io
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(_profile_row(unique[0])))
    writer.writeheader()
    for p in unique:
        writer.writerow(_profile_row(p))
    st.download_button(
        "Download deduplicated CSV (all profiles)",
        data=buf.getvalue(),
        file_name="instagram_profiles.csv",
        mime="text/csv",
    )


def main() -> None:
    st.set_page_config(
        page_title="Google → Instagram Profile Scraper",
        page_icon="🔎",
        layout="wide",
    )
    st.title("Google → Instagram Profile Scraper")
    st.caption(
        "Search Google for Instagram profiles, normalize Reels/post links "
        "to their parent profile, and review the results."
    )

    with st.sidebar:
        st.header("Settings")
        backend = st.selectbox(
            "Search backend",
            options=[
                "Google (my Chrome)",
                "DuckDuckGo",
            ],
            index=0,
            help=(
                "Google (my Chrome) = use YOUR logged-in Chrome session — "
                "solve CAPTCHAs manually once, then it just works. "
                "DuckDuckGo = free, no setup, fewer results."
            ),
        )
        api_key = ""
        if backend == "Google (my Chrome)":
            api_key = st.text_input(
                "Chrome debug address",
                value="127.0.0.1:9222",
                help="Leave as-is unless you changed the debug port.",
            )
            if st.button("🚀 Launch my Chrome (debug mode)"):
                import subprocess
                import shutil
                chrome_paths = [
                    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                    shutil.which("chrome") or "",
                ]
                chrome_exe = next((p for p in chrome_paths if p and __import__("os").path.exists(p)), "")
                if not chrome_exe:
                    st.error("Could not find chrome.exe. Launch manually (see below).")
                else:
                    profile_dir = __import__("os").path.expanduser(
                        r"~\chrome-scrape-profile"
                    )
                    try:
                        subprocess.Popen([
                            chrome_exe,
                            "--remote-debugging-port=9222",
                            f"--user-data-dir={profile_dir}",
                            "https://www.google.com",
                        ])
                        st.success(
                            "Chrome launched. Log in to Google in the new "
                            "window, do a manual search to warm up the "
                            "session, then come back and click Search."
                        )
                    except Exception as exc:
                        st.error(f"Launch failed: {exc}")
            st.caption(
                "Or run this in PowerShell manually:\n\n"
                '`& "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" '
                '--remote-debugging-port=9222 '
                '--user-data-dir="$HOME\\chrome-scrape-profile"`'
            )
        scrape_all = st.checkbox(
            "Auto — scrape all available pages",
            value=False,
            help=(
                "Paginate until the search engine returns no new results "
                "(safety cap: 30 pages). Note: Google's product itself "
                "usually exhausts at 10 pages for niche queries — you "
                "won't actually get 80+ pages of results."
            ),
        )
        if scrape_all:
            max_pages = 30
            st.caption("⚠️ Auto mode: will paginate until exhaustion or 30 pages.")
        else:
            max_pages = st.slider(
                "Pages to fetch per query",
                min_value=1,
                max_value=30,
                value=5,
                help=(
                    "Each page ≈ 10 results on Google/Chrome, ~30 on DDG. "
                    "Higher = more profiles, slower, higher CAPTCHA risk. "
                    "Note: Google itself usually exhausts at ~10 pages for "
                    "niche queries, so values above 10 may not yield more."
                ),
            )
        num_results = max_pages * 30  # soft cap; pages drive the actual fetch
        is_google = backend.startswith("Google")
        default_delay = (8, 20) if is_google else (2, 5)
        search_delay = st.slider(
            "Delay between search queries (seconds)",
            min_value=0,
            max_value=60,
            value=default_delay,
            help=(
                "A random pause within this range is taken between queries. "
                "Higher = less likely to trigger Google's CAPTCHA / 429. "
                "Recommended for Chrome: 8–20s. For DuckDuckGo: 2–5s."
            ),
        )
        enrich = st.checkbox(
            "Fetch bio / full name from each profile",
            value=True,
            help="Adds an extra request per profile. Disable for faster runs.",
        )
        st.markdown("---")
        st.markdown(
            "**Tip:** Use `site:instagram.com <criteria>` to "
            "scope results to Instagram only."
        )

    st.markdown("### Build search query")

    countries = ["United States"] + [
        c for c in COUNTRY_KEYWORDS if c != "United States"
    ]
    country = st.selectbox("Country", options=countries, index=0)

    if country == "United States":
        state_options = list(US_STATES.values())
        selected_states = st.multiselect(
            "State(s)",
            options=state_options,
            default=[],
        )
    else:
        states_raw = st.text_input(
            "State(s) / region(s) — comma-separated",
            value="",
            help="Leave blank to search at the country level.",
        )
        selected_states = [s.strip() for s in states_raw.split(",") if s.strip()]

    city_options: list[str] = []
    if country == "United States":
        seen_cities: set[str] = set()
        source_states = selected_states or list(US_CITIES.keys())
        for s in source_states:
            for c in US_CITIES.get(s, []):
                if c not in seen_cities:
                    seen_cities.add(c)
                    city_options.append(c)

    city_help = (
        "Cities are filtered by the states you selected above."
        if selected_states
        else "Select a state above to narrow the city list."
    )
    preset_cities = st.multiselect(
        "City(ies)",
        options=city_options,
        default=[],
        help=city_help,
        disabled=(country != "United States"),
    )

    custom_cities_raw = st.text_area(
        "Add custom city(ies) — one per line",
        value="",
        height=80,
        placeholder="e.g. Chesterfield\nCape Girardeau",
        help="Use this for cities not in the dropdown, or for non-US queries.",
    )
    custom_cities = [
        c.strip() for c in custom_cities_raw.splitlines() if c.strip()
    ]
    selected_cities = _dedup_preserve(preset_cities + custom_cities)

    niche_options = list(NICHE_KEYWORDS.keys())
    preset_niches = st.multiselect(
        "Preset niche(s)",
        options=niche_options,
        default=[],
        help="One query is built per niche × city × state combination.",
    )
    custom_niches_raw = st.text_input(
        "Add custom niche(s) — comma-separated",
        value="",
        placeholder="e.g. wedding photographer, vegan bakery, jiu jitsu",
        help="Free-text niches are added to the preset selection.",
    )
    custom_niches = [
        n.strip() for n in custom_niches_raw.split(",") if n.strip()
    ]
    selected_niches = _dedup_preserve(preset_niches + custom_niches)

    # Build queries
    def _state_token(name: str) -> str:
        if country == "United States":
            for abbr, full in US_STATES.items():
                if full == name:
                    return abbr
        return name

    query_tasks: list[dict] = []
    state_pairs = [(s, _state_token(s)) for s in selected_states] or [("", "")]
    cities = selected_cities or [""]
    niches = [n.lower() for n in selected_niches] or [""]

    seen_queries: set[str] = set()
    for niche in niches:
        for city in cities:
            for state_full, state_tok in state_pairs:
                location = ", ".join(x for x in [city, state_tok] if x)
                if not location and country != "United States":
                    location = country
                parts = ["site:instagram.com"]
                if niche:
                    parts.append(niche)
                if location:
                    parts.append(f"in {location}")
                q_str = " ".join(parts)
                if q_str in seen_queries:
                    continue
                seen_queries.add(q_str)
                query_tasks.append({
                    "query": q_str,
                    "country": country,
                    "state": state_full or "Unknown",
                    "city": city or "Unknown",
                })

    queries = query_tasks  # alias kept for backwards-compatible UI text

    with st.expander(f"Preview {len(queries)} generated query/queries"):
        for q in queries:
            st.code(q["query"], language="text")

    col_run, col_clear = st.columns([1, 1])
    run = col_run.button(
        f"Run {len(queries)} search(es)",
        type="primary",
        use_container_width=True,
        disabled=not queries,
    )
    if col_clear.button("Clear results", use_container_width=True):
        st.session_state.pop("profiles", None)
        st.rerun()

    if run:
        if not queries:
            st.error("Add at least a niche or location to build a query.")
            return

        progress = st.progress(0.0, text="Searching…")
        status = st.empty()

        def cb(idx: int, total: int, url: str) -> None:
            frac = idx / total if total else 1.0
            progress.progress(min(frac, 1.0), text=f"Processing {idx}/{total}")
            status.caption(f"→ {url}")

        def captcha_alert() -> None:
            try:
                st.toast(
                    "🛑 CAPTCHA detected — solve it in the Chrome window. "
                    "Search resumes automatically.",
                    icon="🛑",
                )
            except Exception:
                pass

        try:
            profiles = collect_profiles(
                queries=queries,
                num_results=num_results,
                enrich=enrich,
                backend=backend,
                api_key=api_key,
                search_delay=(float(search_delay[0]), float(search_delay[1])),
                max_pages=max_pages,
                progress_cb=cb,
                captcha_cb=captcha_alert,
            )
            st.session_state["profiles"] = profiles
        except SearchBlocked as exc:
            st.error(str(exc))
            return
        except requests.HTTPError as exc:
            st.error(f"Search request failed: {exc}")
            return
        except requests.RequestException as exc:
            st.error(f"Network error: {exc}")
            return
        finally:
            progress.empty()
            status.empty()

    if "profiles" in st.session_state:
        render_results(st.session_state["profiles"])


if __name__ == "__main__":
    main()

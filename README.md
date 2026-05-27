# Instagram Scraper

A Streamlit-based desktop tool that searches Google (or DuckDuckGo) for Instagram profiles in a given **niche** and **location**, deduplicates and classifies them, and lets you filter the results — built for lead generation and outreach workflows.

Pick a country → states → cities → niches → it fans those out into Google queries, scrapes the results, extracts profile info (bio, email, phone, website), and presents a filterable table you can export.

---

## Features

- **Cascading query builder** — Country → State(s) → City(ies) → Niche(s). Generates one search per combination.
- **Two search backends:**
  - **Google (my Chrome)** — drives your own logged-in Chrome via a debug port. Solve CAPTCHAs manually once, the script continues automatically.
  - **DuckDuckGo** — free, no setup, fewer results.
- **Pagination** — fetch up to 30 pages per query (or "auto until exhausted").
- **CAPTCHA notifications** — audible beep + Windows toast + in-app banner when you need to solve one. Chrome auto-focuses.
- **Profile enrichment** — bio, full name, follower count, email, phone, website.
- **Niche classification** — 15 built-in niches + free-text custom niches.
- **Geographic filters** — drill down by Country → State → City.
- **Website-presence filter** — surface profiles **without** a website (prime web-design leads) or only those **with**.
- **CSV export** of the full deduplicated list.

---

## Quick start

### Option A — Run the pre-built .exe (Windows)

If you have `dist/InstaScraper/InstaScraper.exe` from a prior build:

1. Double-click `InstaScraper.exe`.
2. A console window opens — leave it open.
3. Your browser opens automatically to `http://localhost:8501`.

No Python installation needed. Chrome is required only if you use the Chrome backend.

### Option B — Run from source

**Requirements**
- Python 3.10+ (3.12 or 3.13 recommended)
- Google Chrome (only if you use the Chrome backend)

**Steps**

```powershell
# 1. Clone or download this folder, then:
cd "path\to\Google-insta-scraper"

# 2. Install dependencies
py -m pip install -r requirements.txt

# 3. Launch
py -m streamlit run app.py
```

Your browser will open to `http://localhost:8501`.

---

## How to use

### 1. Pick a search backend (sidebar)

- **Google (my Chrome)** — recommended. Uses your real Chrome session, so you can solve any CAPTCHA manually and Google trusts your account.
- **DuckDuckGo** — zero setup, no CAPTCHAs, but fewer results per query.

### 2. (If using Chrome backend) Launch debug-enabled Chrome

In the sidebar, click **🚀 Launch my Chrome (debug mode)**. This:

- Auto-detects `chrome.exe`
- Opens a Chrome window using a separate profile at `~\chrome-scrape-profile`
- Enables remote debugging on port 9222

**In that new Chrome window:**

- Log in to your Google account
- Do a manual search like `site:instagram.com fitness` to warm the session
- If a CAPTCHA appears, solve it once

> The separate profile keeps any rate-limit from affecting your main Google account. If you'd rather use your normal profile, launch Chrome manually:
> ```powershell
> & "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222
> ```

### 3. Build your search

In the main pane:

| Field | What to do |
|---|---|
| **Country** | Pick one (US has full state dropdown; other countries use free text) |
| **State(s)** | Multi-select |
| **City(ies)** | Multi-select (auto-populates from your state choices) + free-text "Add custom city" for anything not in the list |
| **Preset niche(s)** | Multi-select from the 15 built-ins (Fitness, Beauty, Food, …) |
| **Add custom niche(s)** | Comma-separated, e.g. `wedding photographer, vegan bakery, jiu jitsu` |

Below, a **Preview** expander shows the generated `site:instagram.com {niche} in {city}, {state}` queries.

### 4. Tune the run (sidebar)

- **Pages to fetch per query** — 1–30 (default 5). Or check **Auto** to paginate until exhaustion.
- **Delay between queries** — random pause (8–20s recommended for Chrome).
- **Fetch bio / full name** — anonymous IG meta request per profile (slower but adds bio data).

### 5. Click Search

- Progress bar shows current query / total.
- If a CAPTCHA appears, you'll get an **audible beep + Windows toast + in-app banner**. Solve it in the Chrome window — the script continues automatically (waits up to 3 minutes).

### 6. Review results

You get:

- **Header**: `42 unique profile(s) (3 uncategorized kept)`
- **Filters**:
  - Niches multi-select
  - Website-in-bio filter: *All / Only WITHOUT website / Only WITH website*
- **Table** with: Username, Full name, Profile URL, Followers, Email, Phone, Website, Niches, Country/State/City, Bio, Sources, Error
- **Drill-down** by State → City showing per-area niche breakdowns
- **Download deduplicated CSV** button

---

## Build the .exe (for distribution)

To package the app as a single Windows executable:

```powershell
# One-time install
py -m pip install pyinstaller

# Build (3-5 minutes)
.\build.bat
```

Output: `dist\InstaScraper\` (~285 MB folder, contains `InstaScraper.exe`).

**To distribute**: right-click `dist\InstaScraper\` → *Send to → Compressed (zipped) folder*. The recipient unzips and double-clicks `InstaScraper.exe` — no Python install required on their machine.

**Common build issues**
- `PermissionError ... access is denied`: the previously built `.exe` is still running. Close its console window, then retry.
- OneDrive locking files: pause OneDrive sync (system tray) before building, or move the project out of `OneDrive\Documents\` entirely.

---

## Project layout

```
Google-insta-scraper/
├─ app.py                  # the Streamlit app (UI + scraping logic)
├─ run.py                  # launcher used by PyInstaller
├─ InstaScraper.spec       # PyInstaller build spec
├─ build.bat               # one-click rebuild
├─ requirements.txt        # Python deps
├─ .gitignore              # excludes dist/, build/, __pycache__/, secrets
└─ README.md               # this file
```

---

## Caveats

- **Google ToS** technically prohibits scraping. At low volume (dozens of queries) using your own Chrome session, you'll be fine. At high volume you risk a temporary Google account flag — use the dedicated `~\chrome-scrape-profile` to isolate.
- **Instagram ToS** also prohibits scraping. The anonymous bio fetcher hits IG lightly; if you see "private profile" or rate-limit errors, slow down or disable enrichment.
- **Google's product limit**: for niche queries you typically get ~10 pages max before Google runs out of unique results. Setting "pages" to 30 doesn't magically reveal hidden results — Google just doesn't index that deep for `site:instagram.com {niche} in {small city}`.
- **CAPTCHAs are inevitable** at higher volumes. The Chrome backend's manual-solve flow is the practical answer.

---

## Tech stack

- [Streamlit](https://streamlit.io) — UI
- [Selenium](https://selenium.dev) — Chrome attach + automation
- [BeautifulSoup](https://www.crummy.com/software/BeautifulSoup/) — HTML parsing
- [requests](https://requests.readthedocs.io) — HTTP for DDG + IG profile meta
- [PyInstaller](https://pyinstaller.org) — `.exe` packaging

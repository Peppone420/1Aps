"""Free, public-page basketball odds collection.

Only parses structured data already present in publicly accessible HTML pages.
No private endpoints, login bypass, CAPTCHA bypass, or paid API is used.
Unknown page layouts are ignored rather than guessed.
"""
import json
import os
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.error import HTTPError
from urllib.robotparser import RobotFileParser

from ..core import http

NBA_TEAMS = {
    "atlanta hawks", "boston celtics", "brooklyn nets", "charlotte hornets",
    "chicago bulls", "cleveland cavaliers", "dallas mavericks", "denver nuggets",
    "detroit pistons", "golden state warriors", "houston rockets", "indiana pacers",
    "la clippers", "los angeles clippers", "los angeles lakers", "memphis grizzlies",
    "miami heat", "milwaukee bucks", "minnesota timberwolves", "new orleans pelicans",
    "new york knicks", "oklahoma city thunder", "orlando magic", "philadelphia 76ers",
    "phoenix suns", "portland trail blazers", "sacramento kings", "san antonio spurs",
    "toronto raptors", "utah jazz", "washington wizards",
}


DEFAULT_PAGES = [
    "https://scanodds.com/en-us/basketball/",
    "https://scanodds.com/en/basketball/",
    "https://www.covers.com/sport/basketball/nba/odds",
    "https://betwatch.io/odds/nba",
    "https://betwatch.io/live-board",
]
USER_AGENT = "APS-public-odds-monitor/1.0 (+https://github.com/Peppone420/1Aps)"
_ROBOTS_CACHE = {}


def _robots_allows(url):
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if origin not in _ROBOTS_CACHE:
        parser = RobotFileParser()
        parser.set_url(origin + "/robots.txt")
        try:
            parser.read()
            _ROBOTS_CACHE[origin] = parser
        except HTTPError as exc:
            # A missing robots.txt means no published crawler exclusions.
            _ROBOTS_CACHE[origin] = True if exc.code == 404 else False
        except Exception:
            # Fail closed on network errors or inaccessible robots policies.
            _ROBOTS_CACHE[origin] = False
    policy = _ROBOTS_CACHE[origin]
    if policy is True:
        return True
    if policy is False:
        return False
    return policy.can_fetch(USER_AGENT, url)



class _ScriptJSON(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_script = False
        self.parts = []
        self.current = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "script":
            attrs = dict(attrs)
            self.in_script = True
            self.current = []
            self.script_type = attrs.get("type", "").lower()

    def handle_data(self, data):
        if self.in_script:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self.in_script:
            self.parts.append((getattr(self, "script_type", ""), "".join(self.current)))
            self.in_script = False
            self.current = []


def _number(value):
    if isinstance(value, (int, float)):
        n = float(value)
    else:
        raw = str(value or "").strip().replace(",", ".")
        if not raw:
            return None
        try:
            n = float(raw)
        except ValueError:
            return None
    if n == 0:
        return None
    # Convert American odds only when the value is unambiguously outside
    # the decimal-odds range. Negative values are always American odds.
    if n < 0:
        return round(1.0 + 100.0 / abs(n), 4)
    if n >= 100:
        return round(1.0 + n / 100.0, 4)
    if 1.01 <= n < 100:
        return round(n, 4)
    return None


def _first(obj, *keys):
    for key in keys:
        value = obj.get(key)
        if value not in (None, ""):
            return value
    return None


def _event_from_dict(obj, source_url, observed_at):
    home = _first(obj, "home_team", "homeTeam", "home", "homeName", "home_team_name")
    away = _first(obj, "away_team", "awayTeam", "away", "awayName", "away_team_name")
    if isinstance(home, dict):
        home = _first(home, "name", "displayName", "shortName")
    if isinstance(away, dict):
        away = _first(away, "name", "displayName", "shortName")
    if not home or not away:
        return None

    raw_books = _first(obj, "bookmakers", "sportsbooks", "books", "bookmakerOdds")
    if not isinstance(raw_books, list):
        raw_books = []
    bookmakers = []
    for index, book in enumerate(raw_books):
        if not isinstance(book, dict):
            continue
        book_name = _first(book, "title", "name", "bookmaker", "key") or f"Fonte {index + 1}"
        raw_markets = _first(book, "markets", "odds", "bettingMarkets")
        if isinstance(raw_markets, dict):
            raw_markets = [dict(value, key=key) if isinstance(value, dict) else {"key": key, "outcomes": value}
                           for key, value in raw_markets.items()]
        if not isinstance(raw_markets, list):
            raw_markets = []
        markets = []
        for market in raw_markets:
            if not isinstance(market, dict):
                continue
            key = str(_first(market, "key", "market", "type", "name") or "h2h").lower()
            raw_outcomes = _first(market, "outcomes", "selections", "prices", "selections")
            if isinstance(raw_outcomes, dict):
                raw_outcomes = [dict(value, name=name) if isinstance(value, dict) else {"name": name, "price": value}
                                for name, value in raw_outcomes.items()]
            if not isinstance(raw_outcomes, list):
                continue
            outcomes = []
            for outcome in raw_outcomes:
                if not isinstance(outcome, dict):
                    continue
                name = _first(outcome, "name", "label", "selection", "team")
                price = _number(_first(outcome, "price", "odds", "decimalOdds", "value"))
                if name and price:
                    item = {"name": str(name), "price": price}
                    point = _first(outcome, "point", "handicap", "line")
                    if point is not None:
                        try:
                            item["point"] = float(point)
                        except (TypeError, ValueError):
                            pass
                    outcomes.append(item)
            if len(outcomes) >= 2:
                markets.append({"key": key, "outcomes": outcomes, "last_update": observed_at})
        if markets:
            bookmakers.append({"title": str(book_name), "markets": markets})
    if not bookmakers:
        return None

    commence = _first(obj, "commence_time", "commenceTime", "startTime", "start_time", "date", "eventDate")
    if isinstance(commence, (int, float)):
        commence = datetime.fromtimestamp(commence / (1000 if commence > 10**12 else 1), timezone.utc).isoformat()
    event_id = str(_first(obj, "id", "eventId", "gameId") or f"{home}-{away}-{commence or observed_at}")
    return {
        "id": event_id,
        "home_team": str(home),
        "away_team": str(away),
        "commence_time": str(commence) if commence else None,
        "bookmakers": bookmakers,
        "source_url": source_url,
        "source_observed_at": observed_at,
    }


def _walk(value, source_url, observed_at, found):
    if isinstance(value, dict):
        event = _event_from_dict(value, source_url, observed_at)
        if event:
            found.append(event)
            return
        for child in value.values():
            _walk(child, source_url, observed_at, found)
    elif isinstance(value, list):
        for child in value:
            _walk(child, source_url, observed_at, found)


class _VisibleText(HTMLParser):
    BLOCKS = {"br", "p", "li", "tr", "td", "div", "section", "article", "h2", "h3"}

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() in self.BLOCKS:
            self.parts.append("\\n")

    def handle_endtag(self, tag):
        if tag.lower() in self.BLOCKS:
            self.parts.append("\\n")

    def handle_data(self, data):
        value = " ".join((data or "").split())
        if value:
            self.parts.append(value)

    def lines(self):
        return [line.strip() for line in re.split(r"\\n+", " ".join(self.parts)) if line.strip()]


def _scanodds_text_events(html, source_url, observed_at):
    """Read ScanOdds' visible two-way market averages; never label them as a single book."""
    parser = _VisibleText()
    parser.feed(html or "")
    lines = parser.lines()
    events = []
    current_league = "basketball_unknown"
    for index, line in enumerate(lines):
        league_heading = re.match(r"^(?:North America|USA|Europe|Czechia|Slovakia|Poland|World):\s*(.+)$", line, re.I)
        if league_heading:
            label = league_heading.group(1).lower()
            if "nba" in label:
                current_league = "basketball_nba"
            elif "ncaa" in label:
                current_league = "basketball_ncaab"
            elif "euroleague" in label:
                current_league = "basketball_euroleague"
            else:
                current_league = "basketball_" + re.sub(r"[^a-z0-9]+", "_", label).strip("_")
        match = re.search(
            r"^(?:(?:\d{1,2}:\d{2}\s*(?:AM|PM))\s+)?"
            r"(?P<home>[A-Za-zÀ-ÿ0-9.'’()&\- ]+?)\s+vs\.?\s+"
            r"(?P<away>[A-Za-zÀ-ÿ0-9.'’()&\- ]+?)$",
            line,
            re.I,
        )
        if not match:
            continue
        home, away = match.group("home").strip(), match.group("away").strip()
        prices = {}
        for candidate in lines[index + 1:index + 12]:
            price_match = re.match(r"^(.+?)(?:\s*:\s*|\s+)([+\-−]?\d+(?:[.,]\d+)?)$", candidate)
            if not price_match:
                continue
            team = " ".join(price_match.group(1).lower().split())
            price = _number(price_match.group(2).replace("−", "-"))
            if price:
                prices[team] = price
            if len(prices) >= 2:
                break
        home_key, away_key = " ".join(home.lower().split()), " ".join(away.lower().split())
        if home_key not in prices or away_key not in prices:
            continue
        status_context = " ".join(lines[max(0, index - 8):index]).lower()
        if any(marker in status_context for marker in ("final", "finished", "ended", "cancelled", "canc.")):
            continue
        is_live = "live" in status_context
        event_id = "scanodds-" + re.sub(r"[^a-z0-9]+", "-", f"{home}-{away}".lower()).strip("-")
        event_league = (
            "basketball_nba" if home_key in NBA_TEAMS and away_key in NBA_TEAMS
            else ("basketball_other" if current_league == "basketball_nba" else current_league)
        )
        events.append({
            "id": event_id,
            "league": event_league,
            "home_team": home,
            "away_team": away,
            "commence_time": observed_at if is_live else None,
            "bookmakers": [{
                "title": "ScanOdds average (multiple sportsbooks; not a single bookmaker)",
                "markets": [{
                    "key": "h2h",
                    "outcomes": [{"name": home, "price": prices[home_key]},
                                 {"name": away, "price": prices[away_key]}],
                    "last_update": observed_at,
                }],
            }],
            "aggregate_odds": True,
            "source_url": source_url,
            "source_observed_at": observed_at,
        })
    return events


def _betwatch_text_events(html, source_url, observed_at):
    """Parse only explicit two-way prices in Betwatch's public, AI-readable HTML."""
    parser = _VisibleText()
    parser.feed(html or "")
    lines = parser.lines()
    events = []
    for index, line in enumerate(lines):
        match = re.search(
            r"^(?P<home>[A-Za-zÀ-ÿ0-9.'’()&/\- ]+?)\s+vs\.?\s+(?P<away>[A-Za-zÀ-ÿ0-9.'’()&/\- ]+?)$",
            line, re.I,
        )
        if not match:
            continue
        home, away = match.group("home").strip(), match.group("away").strip()
        prices = {}
        for candidate in lines[index + 1:index + 35]:
            # Accept a team label followed by an explicit American or decimal price.
            price_match = re.match(r"^(.+?)\s+(\+\d{2,}|-\d{2,}|\d+\.\d{2})$", candidate)
            if not price_match:
                continue
            label = " ".join(price_match.group(1).lower().split())
            price = _number(price_match.group(2))
            if price:
                prices[label] = price
            if len(prices) >= 2:
                break
        hk, ak = " ".join(home.lower().split()), " ".join(away.lower().split())
        if hk not in prices or ak not in prices:
            continue
        context = " ".join(lines[max(0, index - 8):index]).lower()
        if any(x in context for x in ("final", "finished", "cancelled", "postponed")):
            continue
        events.append({
            "id": "betwatch-" + re.sub(r"[^a-z0-9]+", "-", f"{home}-{away}".lower()).strip("-"),
            "home_team": home, "away_team": away, "commence_time": None,
            "bookmakers": [{
                "title": "Betwatch public consensus (multi-bookmaker; not a single bookmaker)",
                "markets": [{"key": "h2h", "outcomes": [
                    {"name": home, "price": prices[hk]}, {"name": away, "price": prices[ak]}
                ], "last_update": observed_at}],
            }],
            "aggregate_odds": True, "source_url": source_url, "source_observed_at": observed_at,
        })
    return events


def parse_public_page(html, source_url, observed_at=None):
    observed_at = observed_at or datetime.now(timezone.utc).isoformat()
    parser = _ScriptJSON()
    parser.feed(html or "")
    found = []
    for script_type, raw in parser.parts:
        raw = raw.strip()
        if not raw or len(raw) > 5_000_000:
            continue
        candidates = [raw]
        # Some sites embed JSON in an assignment rather than a pure JSON script.
        if not raw.startswith(("{", "[")):
            match = re.search(r"(\{.*\}|\[.*\])\s*;?\s*$", raw, re.S)
            if match:
                candidates.append(match.group(1))
        for candidate in candidates:
            try:
                payload = json.loads(candidate)
            except (ValueError, TypeError):
                continue
            _walk(payload, source_url, observed_at, found)
    # ScanOdds publishes visible average prices from several books rather than
    # a bookmaker-by-bookmaker table; keep those explicitly labelled as averages.
    hostname = urlparse(source_url).hostname or ""
    if not found and "scanodds.com" in hostname:
        found.extend(_scanodds_text_events(html, source_url, observed_at))
    if not found and "betwatch.io" in hostname:
        found.extend(_betwatch_text_events(html, source_url, observed_at))
    # De-duplicate the same event embedded in multiple script blocks.
    unique = {}
    for event in found:
        unique[event["id"]] = event
    return list(unique.values())



def parse_odds_api_response(payload, source_url="https://odss-api.com/api/v1/odds", observed_at=None):
    """Normalize ODSS API rows, retaining Bet365 as a named bookmaker (never an aggregate)."""
    observed_at = observed_at or datetime.now(timezone.utc).isoformat()
    events = {}
    for row in payload.get("odds", []) if isinstance(payload, dict) else []:
        if not isinstance(row, dict):
            continue
        home, away = row.get("home_team"), row.get("away_team")
        if not home or not away or row.get("event_type") == "special":
            continue
        event_id = str(row.get("event_id") or "")
        if not event_id:
            continue
        event = events.setdefault(event_id, {
            "id": event_id, "league": "basketball_nba",
            "home_team": str(home), "away_team": str(away),
            "commence_time": row.get("commence_time"), "bookmakers": [],
            "source_url": source_url, "source_observed_at": observed_at,
            "source_state": row.get("state"),
        })
        market_key = str(row.get("market") or "").lower()
        market_key = {"moneyline": "h2h", "ml": "h2h"}.get(market_key, market_key)
        for book in row.get("bookmakers", []):
            if str(book.get("key", "")).lower() != "bet365":
                continue
            raw = book.get("outcomes") or {}
            outcomes = []
            for key, label in (("HOME", home), ("AWAY", away), ("OVER", "Over"), ("UNDER", "Under")):
                price = raw.get(key)
                if isinstance(price, (int, float)) and price > 1.01:
                    item = {"name": label, "price": float(price)}
                    if row.get("line") is not None and key in ("OVER", "UNDER"):
                        item["point"] = float(row["line"])
                    outcomes.append(item)
            if len(outcomes) >= 2:
                event["bookmakers"].append({
                    "title": "Bet365",
                    "markets": [{
                        "key": market_key, "outcomes": outcomes,
                        "last_update": book.get("last_update") or observed_at,
                    }],
                })
    return [event for event in events.values() if event["bookmakers"]]


def fetch_odds_api_events(api_key, sport="basket", league="NBA"):
    """Read Bet365 prices via ODSS documented licensed feed; one request per run."""
    from urllib.parse import urlencode
    from urllib.request import Request, urlopen
    query = urlencode({
        "sport": sport, "league": league, "bookmakers": "bet365",
        "state": "all", "content": "match", "limit": 500,
    })
    url = "https://odss-api.com/api/v1/odds?" + query
    req = Request(url, headers={
        "x-api-key": api_key,
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    })
    with urlopen(req, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return parse_odds_api_response(payload, url)

def fetch_public_events(url=None):
    """Fetch configured public pages and return only explicitly parsed bookmaker odds."""
    # Preferred Bet365 source: ODSS API Free plan, internal use only.
    # No Bet365 website scraping, private endpoints, or account credentials.
    api_key = os.environ.get("ODSS_API_KEY", "").strip()
    if api_key and os.environ.get("ODSS_PRIVATE_MODE", "").strip() == "1" and url is None:
        try:
            api_events = fetch_odds_api_events(api_key)
            print(f"[basketball-source] ODSS/Bet365: {len(api_events)} eventi")
            if api_events:
                return api_events
        except Exception as exc:
            print(f"[basketball-source] ODSS/Bet365 non disponibile: {exc}")
    configured = url or os.environ.get("BASKET_ODDS_PAGES", "")
    pages = [item.strip() for item in configured.split(",") if item.strip()] if configured else DEFAULT_PAGES
    events = []
    for page in pages[:8]:
        host = urlparse(page).hostname or ""
        if host not in {"www.covers.com", "covers.com", "betwatch.io", "www.betwatch.io", "scanodds.com", "www.scanodds.com"}:
            continue
        try:
            if not _robots_allows(page):
                print(f"[basketball-source] robots.txt non consente: {page}")
                continue
            html = http.get_text(page, timeout=20, user_agent=USER_AGENT)
            parsed = parse_public_page(html, page)
            print(f"[basketball-source] {page}: {len(parsed)} eventi con quote riconosciute")
            events.extend(parsed)
        except Exception as exc:
            # One unavailable source must not prevent other public sources.
            print(f"[basketball-source] fonte non disponibile {page}: {exc}")
            continue
    # Merge the same matchup across independent public pages so bookmaker
    # coverage is not accidentally discarded when event IDs differ by provider.
    deduped = {}
    for event in events:
        identity = (
            " ".join(event["home_team"].lower().split()),
            " ".join(event["away_team"].lower().split()),
            event.get("commence_time") or "",
        )
        if identity not in deduped:
            deduped[identity] = event
            continue
        current = deduped[identity]
        seen_books = {book.get("title") for book in current["bookmakers"]}
        current["bookmakers"].extend(
            book for book in event["bookmakers"] if book.get("title") not in seen_books
        )
        current["source_url"] = current["source_url"] + " | " + event["source_url"]
        current["source_observed_at"] = max(current["source_observed_at"], event["source_observed_at"])
    return list(deduped.values())

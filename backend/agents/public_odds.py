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

from ..core import http

DEFAULT_PAGES = [
    "https://scanodds.com/en-us/basketball/",
    "https://www.covers.com/sport/basketball/nba/odds",
    "https://betwatch.io/odds/nba",
]
USER_AGENT = "APS-public-odds-monitor/1.0 (+https://github.com/Peppone420/1Aps)"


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
    if n <= 0:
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
    # De-duplicate the same event embedded in multiple script blocks.
    unique = {}
    for event in found:
        unique[event["id"]] = event
    return list(unique.values())


def fetch_public_events(url=None):
    """Fetch configured public pages and return only explicitly parsed bookmaker odds."""
    configured = url or os.environ.get("BASKET_ODDS_PAGES", "")
    pages = [item.strip() for item in configured.split(",") if item.strip()] if configured else DEFAULT_PAGES
    events = []
    for page in pages[:8]:
        host = urlparse(page).hostname or ""
        if host not in {"www.covers.com", "covers.com", "betwatch.io", "www.betwatch.io", "scanodds.com", "www.scanodds.com"}:
            continue
        try:
            html = http.get_text(page, timeout=20, user_agent=USER_AGENT)
            events.extend(parse_public_page(html, page))
        except Exception:
            # One unavailable source must not prevent other public sources.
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

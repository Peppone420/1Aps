"""Crypto-first financial monitor with technical context and official-source news alerts.

Signals are research prompts, never guarantees or orders. No trades are executed.
"""
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from .base import Agent
from ..core import budget, db, http

COINS = ("btc-bitcoin", "eth-ethereum", "sol-solana")
OFFICIAL_FEEDS = (
    ("SEC", "https://www.sec.gov/rss/news/press.xml", "regulatory"),
    ("SEC Investor Alerts", "https://www.sec.gov/rss/investor/alertsandbulletins.xml", "investor_protection"),
    ("ECB", "https://www.ecb.europa.eu/rss/press.html", "macro"),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", "macro"),
    ("Eurostat", "https://ec.europa.eu/eurostat/api/dissemination/catalogue/rss/en/statistics-update.rss", "macro"),
)
CRYPTO_TERMS = re.compile(r"\b(bitcoin|btc|ethereum|eth|crypto|cryptocurrency|stablecoin|token|blockchain|digital asset|defi)\b", re.I)
EQUITY_TERMS = re.compile(r"\b(stock|stocks|equity|equities|shareholders?|issuer|listed company|ipo|earnings|etf|fund|securities|market)\b", re.I)
RISK_TERMS = re.compile(r"\b(enforcement action|fraud|hack|breach|sanction|lawsuit|investigation|warning|risk|ban|rejected|rate decision|inflation|unemployment|recession|default|insolvency|liquidation|charged|charges)\b", re.I)


def parse_news_feed(xml_text, source, category):
    """Extract only headline, published date and link from public RSS/Atom feeds."""
    root = ET.fromstring(xml_text)
    items = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1].lower() not in ("item", "entry"):
            continue
        fields, link = {}, ""
        for child in list(node):
            key = child.tag.rsplit("}", 1)[-1].lower()
            value = (child.text or "").strip()
            if key == "link":
                link = value or child.attrib.get("href", "")
            else:
                fields[key] = value
        title = re.sub(r"\s+", " ", fields.get("title", "")).strip()
        if title and link.startswith(("https://", "http://")):
            items.append({"source": source, "category": category, "title": title[:500],
                          "url": link[:2000], "published": fields.get("pubdate") or fields.get("published") or fields.get("updated") or ""})
    return items


def classify_news(item):
    headline = item["title"]
    if re.search(r"\b(termination of|terminated|terminates|approval of application|approved application|extends? comment period|speech|remarks)\b", headline, re.I):
        return None
    if not RISK_TERMS.search(headline):
        return None
    if CRYPTO_TERMS.search(headline):
        asset_class = "crypto"
    elif EQUITY_TERMS.search(headline):
        asset_class = "stocks_etfs"
    else:
        asset_class = "macro"
    severity = "high" if re.search(r"fraud|hack|breach|sanction|charged|charges|default|insolvency|rejected|ban", headline, re.I) else "medium"
    return {"asset_class": asset_class, "severity": severity, "horizon": "breve/medio termine",
            "signal": "Notizia ufficiale da verificare nel contesto; non costituisce da sola un segnale di acquisto."}


def technical_snapshot(history):
    """Return transparent daily-price metrics; require >= 60 observations."""
    values = []
    for row in history if isinstance(history, list) else []:
        price = row.get("price") or row.get("close")
        if isinstance(price, (int, float)) and price > 0:
            values.append(float(price))
    if len(values) < 60:
        return {"status": "insufficient_history", "observations": len(values)}
    # API returns oldest-to-newest in normal operation; normalize by timestamp if present.
    def stamp(row):
        return str(row.get("timestamp") or row.get("time_close") or "")
    rows = [r for r in history if isinstance(r, dict) and isinstance(r.get("price") or r.get("close"), (int, float))]
    if rows and stamp(rows[0]) and stamp(rows[-1]):
        rows.sort(key=stamp)
        values = [float(r.get("price") or r.get("close")) for r in rows]
    last = values[-1]
    sma20 = sum(values[-20:]) / 20
    sma50 = sum(values[-50:]) / 50
    delta = [values[i] - values[i-1] for i in range(1, len(values))]
    gains = [max(x, 0) for x in delta[-14:]]
    losses = [max(-x, 0) for x in delta[-14:]]
    avg_gain, avg_loss = sum(gains) / 14, sum(losses) / 14
    rsi = 100.0 if avg_loss == 0 else 100 - (100 / (1 + avg_gain / avg_loss))
    ret30 = (last / values[-31] - 1) * 100 if len(values) >= 31 else None
    ret90 = (last / values[-91] - 1) * 100 if len(values) >= 91 else None
    trend = "positive" if last > sma20 > sma50 else ("negative" if last < sma20 < sma50 else "mixed")
    risk = "elevated" if trend == "negative" or rsi >= 75 or rsi <= 25 else "normal"
    if trend == "positive" and 35 <= rsi <= 65 and (ret30 is None or ret30 > 0):
        assessment = "SETUP_INTERESSANTE_DA_APPROFONDIRE"
        rationale = "Prezzo sopra SMA20 e SMA50, RSI non estremo e momentum recente non negativo."
    elif trend == "negative" or rsi > 75 or rsi < 25:
        assessment = "ATTENDERE / RISCHIO_ELEVATO"
        rationale = "Trend debole o oscillatore estremo: evitare di interpretarlo come occasione sicura."
    else:
        assessment = "OSSERVARE"
        rationale = "Segnali tecnici non pienamente allineati."
    return {"status": "ok", "observations": len(values), "last_price": last,
            "sma20": sma20, "sma50": sma50, "rsi14": rsi, "return30d_pct": ret30,
            "return90d_pct": ret90, "trend": trend, "risk": risk,
            "assessment": assessment, "rationale": rationale, "horizon": "1-6 mesi"}


class FinancialAgent(Agent):
    """Crypto-first alerts; stocks and ETFs mainly receive official-news alerts."""
    name = "financial"
    interval_min = 0

    def __init__(self, low_capital_ratio=0.20, symbols=None, feeds=None):
        self.low_capital_ratio = low_capital_ratio
        self.symbols = tuple(symbols or COINS)
        self.feeds = tuple(feeds or OFFICIAL_FEEDS)

    def _pending_approvals_count(self, conn):
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='approvals'").fetchone()
        if not row:
            return 0
        res = conn.execute("SELECT COUNT(*) AS cnt FROM approvals WHERE status='pending'").fetchone()
        return int(res["cnt"]) if res else 0

    def _ensure_tables(self, conn):
        conn.execute("""CREATE TABLE IF NOT EXISTS market_quotes (
            symbol TEXT PRIMARY KEY, label TEXT NOT NULL, price REAL, previous_close REAL,
            change_pct REAL, currency TEXT, quote_time TEXT, source TEXT, status TEXT,
            updated_at TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS financial_news (
            id INTEGER PRIMARY KEY, url TEXT UNIQUE, source TEXT, category TEXT,
            title TEXT, published TEXT, discovered_at TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS financial_alerts (
            id INTEGER PRIMARY KEY, dedupe_key TEXT UNIQUE, asset_class TEXT,
            severity TEXT, horizon TEXT, title TEXT, source TEXT, url TEXT,
            signal TEXT, created_at TEXT, status TEXT DEFAULT 'new')""")
        conn.execute("""CREATE TABLE IF NOT EXISTS crypto_analysis (
            symbol TEXT PRIMARY KEY, label TEXT, metrics_json TEXT, source TEXT,
            updated_at TEXT)""")
        conn.commit()

    def _fetch_quote(self, coin_id):
        payload = http.get_json(f"https://api.coinpaprika.com/v1/tickers/{coin_id}", timeout=18)
        quotes = (payload.get("quotes") or {}).get("USD") or {}
        price = quotes.get("price")
        if not isinstance(price, (int, float)):
            raise RuntimeError("prezzo USD non disponibile")
        return {"symbol": str(payload.get("symbol") or coin_id).upper(), "label": payload.get("name") or coin_id,
                "price": float(price), "previous_close": None, "change_pct": quotes.get("percent_change_24h"),
                "currency": "USD", "quote_time": payload.get("last_updated") or db.now(),
                "source": "CoinPaprika Free API (uso personale)", "status": "ok", "updated_at": db.now()}

    def _fetch_history(self, coin_id):
        start = (datetime.now(timezone.utc) - timedelta(days=180)).date().isoformat()
        url = f"https://api.coinpaprika.com/v1/tickers/{coin_id}/historical?start={start}&interval=1d"
        return http.get_json(url, timeout=20)

    def _collect_news(self, conn):
        fetched, failures, new_alerts = 0, [], 0
        for source, url, category in self.feeds:
            try:
                raw = http.get_text(url, timeout=15, user_agent="APS-FinancialMonitor/1.0")
                items = parse_news_feed(raw, source, category)
                fetched += len(items)
                for item in items:
                    cur = conn.execute("INSERT OR IGNORE INTO financial_news(url,source,category,title,published,discovered_at) VALUES(?,?,?,?,?,?)",
                        (item["url"], source, category, item["title"], item["published"], db.now()))
                    alert = classify_news(item)
                    if cur.rowcount and alert:
                        ins = conn.execute("""INSERT OR IGNORE INTO financial_alerts
                            (dedupe_key,asset_class,severity,horizon,title,source,url,signal,created_at)
                            VALUES(?,?,?,?,?,?,?,?,?)""",
                            (item["url"], alert["asset_class"], alert["severity"], alert["horizon"],
                             item["title"], source, item["url"], alert["signal"], db.now()))
                        new_alerts += max(0, ins.rowcount)
            except Exception as exc:
                failures.append(f"{source}: {str(exc)[:120]}")
        # Reconcile stored headlines after rule changes, removing stale/false-positive alerts.
        for row in conn.execute("SELECT url,source,category,title,published FROM financial_news").fetchall():
            item = dict(row)
            alert = classify_news(item)
            if not alert:
                conn.execute("DELETE FROM financial_alerts WHERE dedupe_key=?", (item["url"],))
                continue
            conn.execute("""INSERT OR IGNORE INTO financial_alerts
                (dedupe_key,asset_class,severity,horizon,title,source,url,signal,created_at)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (item["url"], alert["asset_class"], alert["severity"], alert["horizon"],
                 item["title"], item["source"], item["url"], alert["signal"], db.now()))
        conn.commit()
        return {"news_items_seen": fetched, "news_alerts_new": new_alerts, "news_errors": failures}

    def run(self, conn):
        self._ensure_tables(conn)
        conn.execute("DELETE FROM market_quotes WHERE source LIKE 'Yahoo Finance%'")
        s = budget.summary(conn)
        init_cap = float(s.get("initial_capital", 0.0) or 0.0)
        curr_cap = float(s.get("current_capital", init_cap) or 0.0)
        costs = float(s.get("costs", 0.0) or 0.0)
        revenue = float(s.get("revenue", 0.0) or 0.0)
        net_profit = float(s.get("net_profit", revenue-costs) or 0.0)
        pending = self._pending_approvals_count(conn)
        threshold = init_cap * self.low_capital_ratio if init_cap > 0 else 0.0
        is_low = (init_cap > 0 and curr_cap <= threshold) or curr_cap < 0.0

        ok, failed, analyses = 0, [], []
        for coin_id in self.symbols:
            try:
                q = self._fetch_quote(coin_id)
                conn.execute("""INSERT INTO market_quotes
                    (symbol,label,price,previous_close,change_pct,currency,quote_time,source,status,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET
                    label=excluded.label,price=excluded.price,previous_close=excluded.previous_close,
                    change_pct=excluded.change_pct,currency=excluded.currency,quote_time=excluded.quote_time,
                    source=excluded.source,status=excluded.status,updated_at=excluded.updated_at""",
                    (q["symbol"],q["label"],q["price"],q["previous_close"],q["change_pct"],q["currency"],q["quote_time"],q["source"],q["status"],q["updated_at"]))
                ok += 1
                try:
                    metrics = technical_snapshot(self._fetch_history(coin_id))
                except Exception as exc:
                    metrics = {"status": "unavailable", "error": str(exc)[:120]}
                conn.execute("""INSERT INTO crypto_analysis(symbol,label,metrics_json,source,updated_at)
                    VALUES(?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET label=excluded.label,
                    metrics_json=excluded.metrics_json,source=excluded.source,updated_at=excluded.updated_at""",
                    (q["symbol"],q["label"],__import__("json").dumps(metrics), "CoinPaprika daily history", db.now()))
                analyses.append({"symbol":q["symbol"],"label":q["label"],**metrics})
                if metrics.get("assessment") == "SETUP_INTERESSANTE_DA_APPROFONDIRE":
                    conn.execute("""INSERT OR IGNORE INTO financial_alerts
                        (dedupe_key,asset_class,severity,horizon,title,source,url,signal,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?)""",
                        (f"technical:{q['symbol']}:{db.now()[:10]}", "crypto", "medium", "1-6 mesi",
                         f"{q['label']} ({q['symbol']}): setup tecnico da approfondire",
                         "CoinPaprika daily historical prices", "https://coinpaprika.com/", metrics["rationale"], db.now()))
            except Exception as exc:
                failed.append(f"{coin_id}: {str(exc)[:100]}")
                symbol = coin_id.split("-")[0].upper()
                conn.execute("""INSERT INTO market_quotes(symbol,label,status,source,updated_at)
                    VALUES(?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at""",
                    (symbol,coin_id,"unavailable","CoinPaprika Free API",db.now()))

        news = self._collect_news(conn)
        conn.commit()
        level = "warn" if (is_low or pending or failed or news["news_errors"]) else "info"
        extra = f", approvazioni pending: {pending}" if pending else ""
        if is_low: extra += f", ATTENZIONE capitale basso (soglia {threshold:.2f} EUR)"
        if failed: extra += f", feed crypto non disponibili: {', '.join(failed)}"
        if news["news_errors"]: extra += f", feed news non disponibili: {len(news['news_errors'])}"
        db.log(conn, self.name, level,
               f"Capitale {curr_cap:.2f} EUR (iniziale {init_cap:.2f}), costi {costs:.2f}, ricavi {revenue:.2f}, netto {net_profit:+.2f}; crypto aggiornate {ok}/{len(self.symbols)}; news ufficiali viste {news['news_items_seen']}, nuovi alert {news['news_alerts_new']}{extra}")
        rows = [dict(r) for r in conn.execute("SELECT * FROM market_quotes ORDER BY symbol").fetchall()]
        alerts = [dict(r) for r in conn.execute("SELECT * FROM financial_alerts ORDER BY id DESC LIMIT 100").fetchall()]
        return {**s, "pending_approvals":pending, "low_capital_alert":is_low, "quotes_updated":ok,
                "quotes":rows, "quote_errors":failed, "crypto_analysis":analyses,
                "news":news, "alerts":alerts}

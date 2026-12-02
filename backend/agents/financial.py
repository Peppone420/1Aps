"""Financial ledger monitor plus free public market snapshots (read-only)."""
from urllib.parse import quote
from .base import Agent
from ..core import budget, db, http

SYMBOLS = ("SPY", "QQQ", "GLD", "BTC-USD", "EURUSD=X")


class FinancialAgent(Agent):
    """Monitora il ledger e acquisisce snapshot pubblici; non esegue operazioni."""
    name = "financial"
    interval_min = 0  # refresh on every scheduled APS cycle (30 min)

    def __init__(self, low_capital_ratio=0.20, symbols=None):
        self.low_capital_ratio = low_capital_ratio
        self.symbols = tuple(symbols or SYMBOLS)

    def _pending_approvals_count(self, conn):
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='approvals'").fetchone()
        if not row:
            return 0
        res = conn.execute("SELECT COUNT(*) AS cnt FROM approvals WHERE status = 'pending'").fetchone()
        return int(res["cnt"]) if res else 0

    def _ensure_quotes_table(self, conn):
        conn.execute("""CREATE TABLE IF NOT EXISTS market_quotes (
            symbol TEXT PRIMARY KEY, label TEXT NOT NULL, price REAL, previous_close REAL,
            change_pct REAL, currency TEXT, quote_time TEXT, source TEXT, status TEXT,
            updated_at TEXT NOT NULL
        )""")
        conn.commit()

    def _fetch_quote(self, symbol):
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol, safe='')}?range=5d&interval=1d"
        payload = http.get_json(url, timeout=18, user_agent="Mozilla/5.0 (compatible; APS-FinancialMonitor/1.0; +https://github.com/Peppone420/1Aps)")
        result = (((payload or {}).get("chart") or {}).get("result") or [None])[0]
        if not result:
            error = (payload or {}).get("chart", {}).get("error")
            raise RuntimeError(str(error or "nessun dato nel feed"))
        meta = result.get("meta") or {}
        price = meta.get("regularMarketPrice")
        previous = meta.get("chartPreviousClose") or meta.get("previousClose")
        timestamps = result.get("timestamp") or []
        if price is None:
            closes = (((result.get("indicators") or {}).get("quote") or [{}])[0].get("close") or [])
            valid = [x for x in closes if isinstance(x, (int, float))]
            if valid:
                price = valid[-1]
                previous = valid[-2] if len(valid) > 1 else previous
        if not isinstance(price, (int, float)):
            raise RuntimeError("prezzo non disponibile")
        change = ((float(price) / float(previous)) - 1) * 100 if isinstance(previous, (int, float)) and previous else None
        quote_time = meta.get("regularMarketTime")
        from datetime import datetime, timezone
        when = datetime.fromtimestamp(quote_time, timezone.utc).isoformat() if quote_time else (
            datetime.fromtimestamp(timestamps[-1], timezone.utc).isoformat() if timestamps else db.now()
        )
        return {
            "symbol": symbol, "label": meta.get("longName") or meta.get("shortName") or symbol,
            "price": float(price), "previous_close": float(previous) if isinstance(previous, (int, float)) else None,
            "change_pct": float(change) if change is not None else None,
            "currency": meta.get("currency") or "", "quote_time": when,
            "source": "Yahoo Finance chart (unofficial public endpoint)", "status": "ok",
            "updated_at": db.now(),
        }

    def run(self, conn):
        self._ensure_quotes_table(conn)
        s = budget.summary(conn)
        init_cap = float(s.get("initial_capital", 0.0) or 0.0)
        curr_cap = float(s.get("current_capital", init_cap) or 0.0)
        costs = float(s.get("costs", 0.0) or 0.0)
        revenue = float(s.get("revenue", 0.0) or 0.0)
        net_profit = float(s.get("net_profit", revenue - costs) or 0.0)
        pending = self._pending_approvals_count(conn)
        threshold = init_cap * self.low_capital_ratio if init_cap > 0 else 0.0
        is_low = (init_cap > 0 and curr_cap <= threshold) or curr_cap < 0.0

        ok, failed = 0, []
        for symbol in self.symbols:
            try:
                q = self._fetch_quote(symbol)
                conn.execute("""INSERT INTO market_quotes
                    (symbol,label,price,previous_close,change_pct,currency,quote_time,source,status,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(symbol) DO UPDATE SET label=excluded.label, price=excluded.price,
                    previous_close=excluded.previous_close, change_pct=excluded.change_pct,
                    currency=excluded.currency, quote_time=excluded.quote_time, source=excluded.source,
                    status=excluded.status, updated_at=excluded.updated_at""",
                    (q["symbol"], q["label"], q["price"], q["previous_close"], q["change_pct"],
                     q["currency"], q["quote_time"], q["source"], q["status"], q["updated_at"]))
                ok += 1
            except Exception as exc:
                failed.append(f"{symbol}: {str(exc)[:100]}")
                conn.execute("""INSERT INTO market_quotes
                    (symbol,label,status,source,updated_at) VALUES(?,?,?,?,?)
                    ON CONFLICT(symbol) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at""",
                    (symbol, symbol, "unavailable", "Yahoo Finance chart (public endpoint)", db.now()))
        conn.commit()

        level = "warn" if (is_low or pending > 0 or failed) else "info"
        extra = f", approvazioni pending: {pending}" if pending else ""
        if is_low:
            extra += f", ATTENZIONE capitale basso (soglia {threshold:.2f} EUR)"
        if failed:
            extra += f", feed non disponibili: {', '.join(failed)}"
        db.log(conn, self.name, level,
               f"Capitale {curr_cap:.2f} EUR (iniziale {init_cap:.2f}), costi {costs:.2f}, ricavi {revenue:.2f}, netto {net_profit:+.2f}; quotazioni aggiornate {ok}/{len(self.symbols)}{extra}")
        rows = [dict(r) for r in conn.execute("SELECT * FROM market_quotes ORDER BY symbol").fetchall()]
        return {**s, "pending_approvals": pending, "low_capital_alert": is_low,
                "quotes_updated": ok, "quotes": rows, "quote_errors": failed}

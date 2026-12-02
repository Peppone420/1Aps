"""Financial ledger monitor and free, keyless crypto market snapshots."""
from .base import Agent
from ..core import budget, db, http

# CoinPaprika's keyless free tier is intended for personal use.
COINS = ("btc-bitcoin", "eth-ethereum", "sol-solana")


class FinancialAgent(Agent):
    """Monitora cassa e mercati crypto pubblici; non esegue operazioni."""
    name = "financial"
    interval_min = 0  # refresh on every scheduled APS cycle (30 min)

    def __init__(self, low_capital_ratio=0.20, symbols=None):
        self.low_capital_ratio = low_capital_ratio
        self.symbols = tuple(symbols or COINS)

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

    def _fetch_quote(self, coin_id):
        payload = http.get_json(f"https://api.coinpaprika.com/v1/tickers/{coin_id}", timeout=18)
        quotes = (payload.get("quotes") or {}).get("USD") or {}
        price = quotes.get("price")
        if not isinstance(price, (int, float)):
            raise RuntimeError("prezzo USD non disponibile")
        return {
            "symbol": str(payload.get("symbol") or coin_id).upper(),
            "label": payload.get("name") or coin_id,
            "price": float(price),
            "previous_close": None,
            "change_pct": quotes.get("percent_change_24h"),
            "currency": "USD",
            "quote_time": payload.get("last_updated") or db.now(),
            "source": "CoinPaprika Free API (personal use)",
            "status": "ok",
            "updated_at": db.now(),
        }

    def run(self, conn):
        self._ensure_quotes_table(conn)
        # Remove snapshots from the retired, unofficial Yahoo scraper.
        conn.execute("DELETE FROM market_quotes WHERE source LIKE 'Yahoo Finance%'")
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
        for coin_id in self.symbols:
            try:
                q = self._fetch_quote(coin_id)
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
                failed.append(f"{coin_id}: {str(exc)[:100]}")
                symbol = coin_id.split("-")[0].upper()
                conn.execute("""INSERT INTO market_quotes
                    (symbol,label,status,source,updated_at) VALUES(?,?,?,?,?)
                    ON CONFLICT(symbol) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at""",
                    (symbol, coin_id, "unavailable", "CoinPaprika Free API", db.now()))
        conn.commit()

        level = "warn" if (is_low or pending > 0 or failed) else "info"
        extra = f", approvazioni pending: {pending}" if pending else ""
        if is_low:
            extra += f", ATTENZIONE capitale basso (soglia {threshold:.2f} EUR)"
        if failed:
            extra += f", feed non disponibili: {', '.join(failed)}"
        db.log(conn, self.name, level,
               f"Capitale {curr_cap:.2f} EUR (iniziale {init_cap:.2f}), costi {costs:.2f}, ricavi {revenue:.2f}, netto {net_profit:+.2f}; quotazioni crypto aggiornate {ok}/{len(self.symbols)}{extra}")
        rows = [dict(r) for r in conn.execute("SELECT * FROM market_quotes ORDER BY symbol").fetchall()]
        return {**s, "pending_approvals": pending, "low_capital_alert": is_low,
                "quotes_updated": ok, "quotes": rows, "quote_errors": failed}

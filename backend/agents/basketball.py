import json
import os
from datetime import datetime, timezone
from .base import Agent
from ..core import db, metrics
from .public_odds import fetch_public_events

MIN_ODDS = 1.55
MAX_ODDS = 6.50
MIN_EDGE = 0.03       # +3% valore atteso
MIN_BOOKS = 2
STAKE = 1.0           # stake fisso, mai martingala
STALE_DAYS = 7

PREMATCH_MARKETS = ["h2h", "spreads", "totals"]
# Public-page adapters normalize only markets actually exposed by the source.
LIVE_MARKETS = ["h2h", "spreads", "totals"]


def _norm(name):
    return " ".join(str(name or "").strip().lower().split())


def _parse_iso(ts_str):
    if not ts_str:
        return None
    try:
        return datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
    except ValueError:
        return None


def _outcome_label(outcome):
    name = str(outcome.get("name") or "").strip()
    point = outcome.get("point")
    if point is not None:
        pt_str = f"{float(point):+g}" if name.lower() not in ("over", "under") else f"{float(point):g}"
        return f"{name} {pt_str}".strip()
    return name


def _market_consensus(event, market_key):
    """Calcola consenso de-vigged e miglior quota per ciascun esito in un dato mercato."""
    probs, best, books = {}, {}, 0
    for bk in event.get("bookmakers", []):
        m = next((m for m in bk.get("markets", []) if m.get("key") == market_key), None)
        if not m or len(m.get("outcomes", [])) < 2:
            continue
        # Ignore clearly stale observations; missing timestamps remain usable only
        # for deterministic test fixtures.
        market_update = _parse_iso(m.get("last_update"))
        if market_update:
            age_seconds = (datetime.now(timezone.utc) - market_update.astimezone(timezone.utc)).total_seconds()
            if age_seconds > 15 * 60 or age_seconds < -60:
                continue
        valid = [
            o for o in m["outcomes"]
            if isinstance(o.get("price"), (int, float)) and o["price"] > 1.01 and _outcome_label(o)
        ]
        if len(valid) < 2:
            continue
        books += 1
        inv = {_outcome_label(o): 1.0 / float(o["price"]) for o in valid}
        tot = sum(inv.values())
        for o in valid:
            label = _outcome_label(o)
            price = float(o["price"])
            probs.setdefault(label, []).append(inv[label] / tot)
            if price > best.get(label, (0.0, ""))[0]:
                best[label] = (price, bk.get("title", "unknown"))
    return {k: sum(v) / len(v) for k, v in probs.items()}, best, books


def consensus(event):
    """Compatibilità pubblica: consenso H2H, quote migliori e numero bookmaker."""
    return _market_consensus(event, "h2h")


def _risk_reward_score(prob, odds, edge):
    """Bilancia valore atteso, probabilita' e contenimento del rischio (evita quote troppo lunghe)."""
    risk_factor = max(0.25, 1.0 - max(0.0, odds - 2.0) * 0.14)
    return round(edge * 100.0 * prob * risk_factor * 10.0, 4)


def _target_odds(prob, edge=MIN_EDGE):
    """Quota minima da raggiungere per mantenere almeno MIN_EDGE data la probabilita' stimata."""
    if prob <= 0:
        return None
    fair = 1.0 / prob
    return round(max(MIN_ODDS, fair * (1.0 + edge)), 2)


class BasketballAgent(Agent):
    """Paper analysis of pre-match and live full-game markets from public sources."""
    name = "basketball"
    _default_interval = "180" if os.environ.get("ODSS_PRIVATE_MODE", "").strip() == "1" and os.environ.get("ODSS_API_KEY") else "0"\n    interval_min = int(os.environ.get("BASKET_INTERVAL_MIN", _default_interval))

    def __init__(self, fetch=None, key=None, leagues=None):
        # Production uses public HTML pages; custom fetch is only a test seam.
        self.fetch_injected = fetch is not None
        self.fetch = fetch or fetch_public_events
        self.key = ""
        raw_leagues = leagues if leagues is not None else os.environ.get(
            "BASKET_LEAGUES", "basketball_nba"
        ).split(",")
        self.leagues = [lg.strip() for lg in raw_leagues if lg.strip()]

    def _already_open_or_done(self, conn, event_id, section, selection):
        row = conn.execute(
            "SELECT 1 FROM paper_bets WHERE event_id=? AND market=? AND selection=?",
            (event_id, section, selection),
        ).fetchone()
        return row is not None

    def _insert_bet(self, conn, payload):
        conn.execute(
            """INSERT INTO paper_bets(ts,league,match,market,odds,p_est,stake,event_id,selection,commence,bookmaker,reason,reliability)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                db.now(),
                payload["league"],
                payload["match"],
                payload["market"],
                payload["odds"],
                payload["p_est"],
                STAKE,
                payload["event_id"],
                payload["selection"],
                payload["commence"],
                payload["bookmaker"],
                payload["reason"],
                payload["reliability"],
            ),
        )

    def _store_public_quotes(self, conn, league, events):
        """Persist raw, source-labelled prices even when they are not strong enough for a paper signal."""
        conn.execute("""CREATE TABLE IF NOT EXISTS basketball_quotes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, league TEXT, event_id TEXT, home_team TEXT,
            away_team TEXT, commence_time TEXT, market TEXT, bookmaker TEXT,
            home_odds REAL, away_odds REAL, outcomes_json TEXT, source_url TEXT,
            observed_at TEXT, aggregate_odds INTEGER DEFAULT 0, updated_at TEXT,
            UNIQUE(event_id, market, bookmaker)
        )""")
        saved = 0
        for event in events:
            for book in event.get("bookmakers", []):
                for market in book.get("markets", []):
                    outcomes = market.get("outcomes") or []
                    by_name = {_norm(o.get("name")): o.get("price") for o in outcomes if isinstance(o, dict)}
                    home_odds = by_name.get(_norm(event.get("home_team")))
                    away_odds = by_name.get(_norm(event.get("away_team")))
                    conn.execute("""INSERT INTO basketball_quotes
                        (league,event_id,home_team,away_team,commence_time,market,bookmaker,
                         home_odds,away_odds,outcomes_json,source_url,observed_at,aggregate_odds,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(event_id,market,bookmaker) DO UPDATE SET
                        league=excluded.league, home_team=excluded.home_team, away_team=excluded.away_team,
                        commence_time=excluded.commence_time, home_odds=excluded.home_odds,
                        away_odds=excluded.away_odds, outcomes_json=excluded.outcomes_json,
                        source_url=excluded.source_url, observed_at=excluded.observed_at,
                        aggregate_odds=excluded.aggregate_odds, updated_at=excluded.updated_at""",
                        (str(event.get("league") or league), str(event.get("id") or ""), event.get("home_team"), event.get("away_team"),
                         event.get("commence_time"), str(market.get("key") or "h2h"),
                         str(book.get("title") or "Fonte pubblica"), home_odds, away_odds,
                         json.dumps(outcomes, ensure_ascii=False), event.get("source_url"),
                         event.get("source_observed_at") or db.now(), int(bool(event.get("aggregate_odds"))), db.now()))
                    saved += 1
        conn.commit()
        return saved

    def run(self, conn):
        settled = self.settle(conn)
        prematch_opened = 0
        live_opened = 0
        if self.fetch_injected:
            event_batches = {}
            for lg in self.leagues:
                try:
                    event_batches[lg] = self.fetch("https://unit.test/odds/" + lg)
                except Exception as exc:
                    db.log(conn, self.name, "warn", f"Errore fetch quote {lg}: {exc}")
                    event_batches[lg] = []
        else:
            try:
                public_events = self.fetch()
            except Exception as exc:
                db.log(conn, self.name, "warn", f"Errore lettura fonti pubbliche: {exc}")
                public_events = []
            event_batches = {lg: public_events for lg in self.leagues}

        for lg, events in event_batches.items():
            if not isinstance(events, list):
                db.log(conn, self.name, "warn", f"Nessuna struttura quote riconosciuta per {lg}")
                continue
            if not events:
                db.log(conn, self.name, "warn",
                       f"Nessuna quota strutturata leggibile per {lg}; consultare le fonti pubbliche manualmente")
                continue
            stored = self._store_public_quotes(conn, lg, events)
            db.log(conn, self.name, "info", f"Quote grezze salvate: {stored} righe da {len(events)} eventi pubblici")
            for ev in events:
                event_league = str(ev.get("league") or lg)
                if event_league != lg:
                    continue  # Save every league's prices, but only run NBA paper analysis on NBA games.
                commence_dt = _parse_iso(ev.get("commence_time"))
                if commence_dt and commence_dt <= datetime.now(timezone.utc):
                    live_opened += self.evaluate_live(conn, lg, ev)
                else:
                    prematch_opened += self.evaluate_prematch(conn, lg, ev)

        total_opened = prematch_opened + live_opened
        db.log(
            conn,
            self.name,
            "info",
            f"Aperte {total_opened} (prematch: {prematch_opened}, live: {live_opened}), chiuse {settled}",
        )
        return {
            "opened": total_opened,
            "prematch_opened": prematch_opened,
            "live_opened": live_opened,
            "settled": settled,
        }

    def evaluate_prematch(self, conn, lg, ev):
        """Sceglie UNA sola giocata per evento (non solo h2h) con miglior rapporto rischio/quota."""
        commence_dt = _parse_iso(ev.get("commence_time"))
        if commence_dt and commence_dt <= datetime.now(timezone.utc):
            return 0

        if conn.execute("SELECT 1 FROM paper_bets WHERE event_id=? AND market LIKE 'prematch:%'", (ev["id"],)).fetchone():
            return 0

        best_candidate = None
        for mkey in PREMATCH_MARKETS:
            probs, best, books = _market_consensus(ev, mkey)
            if books < MIN_BOOKS and not ev.get("aggregate_odds"):
                continue
            for sel, prob in probs.items():
                odds, bk = best[sel]
                if not (MIN_ODDS <= odds <= MAX_ODDS):
                    continue
                edge = metrics.edge(prob, odds)
                if edge < MIN_EDGE:
                    continue
                rr_score = _risk_reward_score(prob, odds, edge)
                if best_candidate is None or rr_score > best_candidate["rr_score"]:
                    best_candidate = {
                        "mkey": mkey,
                        "selection": sel,
                        "odds": odds,
                        "bookmaker": bk,
                        "prob": prob,
                        "edge": edge,
                        "books": books,
                        "rr_score": rr_score,
                    }

        if not best_candidate:
            return 0

        c = best_candidate
        t_odds = _target_odds(c["prob"], MIN_EDGE)
        reason = (
            f"[PRONOSTICO | {c['mkey']}] Scelta unica evento (score R/R {c['rr_score']}): "
            f"p={c['prob']:.1%}, quota migliore {c['odds']:.2f} ({c['bookmaker']}), "
            f"target >= {t_odds:.2f}, edge {c['edge']*100:+.1f}%, book {c['books']}; "
            f"fonte {ev.get('source_url', 'feed test')} rilevata {ev.get('source_observed_at', 'timestamp non disponibile')}"
        )
        self._insert_bet(
            conn,
            {
                "league": lg,
                "match": f"{ev.get('home_team', '?')} - {ev.get('away_team', '?')}",
                "market": f"prematch:{c['mkey']}",
                "odds": c["odds"],
                "p_est": round(c["prob"], 4),
                "event_id": ev["id"],
                "selection": f"{c['selection']} [target>={t_odds:.2f}]",
                "commence": ev.get("commence_time"),
                "bookmaker": c["bookmaker"],
                "reason": reason,
                "reliability": "media" if c["books"] >= 5 else "bassa",
            },
        )
        conn.commit()
        return 1

    def evaluate_live(self, conn, lg, ev):
        """Valuta giocate sui quarti per eventi live, indicando quota migliore e quota target d'ingresso."""
        commence_dt = _parse_iso(ev.get("commence_time"))
        if not commence_dt or commence_dt > datetime.now(timezone.utc):
            return 0

        opened = 0
        for mkey in LIVE_MARKETS:
            probs, best, books = _market_consensus(ev, mkey)
            if books < MIN_BOOKS:
                continue
            quarter = "LIVE"
            for sel, prob in probs.items():
                odds, bk = best[sel]
                if not (MIN_ODDS <= odds <= MAX_ODDS):
                    continue
                edge = metrics.edge(prob, odds)
                t_odds = _target_odds(prob, MIN_EDGE)
                # Entra subito se ha gia' edge >= MIN_EDGE oppure registra il setup con quota target da raggiungere
                if edge < MIN_EDGE and odds < t_odds:
                    continue
                market_tag = f"live:{quarter}:{mkey}"
                label = f"[{quarter}] {sel}"
                if self._already_open_or_done(conn, ev["id"], market_tag, label):
                    continue
                entry_status = "ENTRATA OK" if edge >= MIN_EDGE else f"ATTENDI QUOTA >= {t_odds:.2f}"
                reason = (
                    f"[LIVE {quarter} | {mkey}] {entry_status}: p={prob:.1%}, "
                    f"quota migliore {odds:.2f} ({bk}), target >= {t_odds:.2f}, edge {edge*100:+.1f}%; "
                    f"fonte {ev.get('source_url', 'feed test')} rilevata {ev.get('source_observed_at', 'timestamp non disponibile')}"
                )
                self._insert_bet(
                    conn,
                    {
                        "league": lg,
                        "match": f"{ev.get('home_team', '?')} - {ev.get('away_team', '?')}",
                        "market": market_tag,
                        "odds": odds,
                        "p_est": round(prob, 4),
                        "event_id": ev["id"],
                        "selection": label,
                        "commence": ev.get("commence_time"),
                        "bookmaker": bk,
                        "reason": reason,
                        "reliability": "bassa",
                    },
                )
                opened += 1
        if opened:
            conn.commit()
        return opened

    def settle(self, conn):
        open_bets = conn.execute("SELECT * FROM paper_bets WHERE status='open'").fetchall()
        if not self.fetch_injected:
            # Public odds pages are not authoritative result feeds.
            # Expired unresolved paper bets are voided, never guessed as wins/losses.
            now_utc = datetime.now(timezone.utc)
            n = 0
            for bet in open_bets:
                commence_dt = _parse_iso(bet["commence"])
                if commence_dt and (now_utc - commence_dt).days >= STALE_DAYS:
                    conn.execute("UPDATE paper_bets SET status='void', pnl=0.0 WHERE id=?", (bet["id"],))
                    n += 1
            if n:
                conn.commit()
            return n
        if not open_bets:
            return 0

        now_utc = datetime.now(timezone.utc)
        n = 0
        for lg in {b["league"] for b in open_bets}:
            try:
                scores = self.fetch("https://unit.test/scores/" + lg)
            except Exception as exc:
                db.log(conn, self.name, "warn", f"Errore fetch scores {lg}: {exc}")
                continue
            if not isinstance(scores, list):
                continue

            done = {s["id"]: s for s in scores if s.get("completed") and s.get("scores")}
            for b in [b for b in open_bets if b["league"] == lg]:
                if b["event_id"] in done:
                    # I parziali di singolo quarto non sono sempre separati in /scores:
                    # per i mercati non-h2h senza linea numerica completa si chiude in void per evitare referti errati.
                    if not str(b["market"]).endswith(":h2h") or "over" in _norm(b["selection"]) or "under" in _norm(b["selection"]) or "+" in b["selection"] or "-" in b["selection"].split("]")[-1]:
                        conn.execute("UPDATE paper_bets SET status='void', pnl=0.0 WHERE id=?", (b["id"],))
                        n += 1
                        continue
                    sc = {_norm(x.get("name")): float(x["score"]) for x in done[b["event_id"]]["scores"] if x.get("score") is not None}
                    raw_sel = b["selection"].split(" [target>=")[0].split("]")[-1].strip()
                    sel_key = _norm(raw_sel)
                    if not sc or sel_key not in sc:
                        db.log(conn, self.name, "warn", f"Referto incompleto per event_id={b['event_id']} ({b['selection']})")
                        continue
                    top = max(sc.values())
                    if list(sc.values()).count(top) > 1:
                        status, pnl = "void", 0.0
                    else:
                        won = sc[sel_key] == top
                        status, pnl = ("won" if won else "lost"), metrics.settle(b["stake"], b["odds"], won)
                    conn.execute("UPDATE paper_bets SET status=?, pnl=? WHERE id=?", (status, pnl, b["id"]))
                    n += 1
                else:
                    commence_dt = _parse_iso(b["commence"])
                    if commence_dt and (now_utc - commence_dt).days >= STALE_DAYS:
                        conn.execute("UPDATE paper_bets SET status='void', pnl=0.0 WHERE id=?", (b["id"],))
                        n += 1
        if n:
            conn.commit()
        return n

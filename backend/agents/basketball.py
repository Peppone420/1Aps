import os
from .base import Agent
from ..core import db, http, metrics

MIN_ODDS = 1.50
MIN_EDGE = 0.03       # +3% valore atteso
MIN_BOOKS = 3
STAKE = 1.0           # stake fisso, mai martingala
BASE = "https://api.the-odds-api.com/v4/sports"

def consensus(event):
    """Probabilita' di consenso senza margine del bookmaker + miglior quota per ogni squadra."""
    probs, best, books = {}, {}, 0
    for bk in event.get("bookmakers", []):
        m = next((m for m in bk.get("markets", []) if m["key"] == "h2h"), None)
        if not m or len(m["outcomes"]) != 2:
            continue
        books += 1
        inv = {o["name"]: 1 / o["price"] for o in m["outcomes"]}
        tot = sum(inv.values())
        for o in m["outcomes"]:
            probs.setdefault(o["name"], []).append(inv[o["name"]] / tot)
            if o["price"] > best.get(o["name"], (0, ""))[0]:
                best[o["name"]] = (o["price"], bk["title"])
    return {t: sum(v) / len(v) for t, v in probs.items()}, best, books

class BasketballAgent(Agent):
    """Solo paper betting. Stima = consenso de-vigged dei bookmaker; cerca la quota migliore (line shopping).
    Non e' un modello predittivo: affidabilita' dichiarata di conseguenza."""
    name = "basketball"
    interval_min = int(os.environ.get("BASKET_INTERVAL_MIN", "360"))

    def __init__(self, fetch=None, key=None, leagues=None):
        self.fetch = fetch or http.get_json
        self.key = key if key is not None else os.environ.get("ODDS_API_KEY", "")
        self.leagues = leagues or os.environ.get("BASKET_LEAGUES", "basketball_nba").split(",")

    def run(self, conn):
        if not self.key:
            db.log(conn, self.name, "warn", "ODDS_API_KEY mancante: nessun dato recuperato")
            return {"skipped": "no_api_key"}
        settled = self.settle(conn)
        opened = 0
        for lg in self.leagues:
            events = self.fetch(f"{BASE}/{lg}/odds?regions=eu&markets=h2h&oddsFormat=decimal&apiKey={self.key}")
            for ev in events:
                opened += self.evaluate(conn, lg, ev)
        db.log(conn, self.name, "info", f"{opened} giocate simulate aperte, {settled} chiuse")
        return {"opened": opened, "settled": settled}

    def evaluate(self, conn, lg, ev):
        p, best, books = consensus(ev)
        if books < MIN_BOOKS:
            return 0
        n = 0
        for team, prob in p.items():
            odds, bk = best[team]
            e = metrics.edge(prob, odds)
            if odds < MIN_ODDS or e < MIN_EDGE:
                continue
            if conn.execute("SELECT 1 FROM paper_bets WHERE event_id=? AND selection=?", (ev["id"], team)).fetchone():
                continue
            reason = (f"Consenso {books} bookmaker: p={prob:.3f} (implicita a {odds}: {metrics.implied_prob(odds):.3f}); "
                      f"quota migliore da {bk}, valore atteso {e*100:+.1f}%")
            conn.execute("""INSERT INTO paper_bets(ts,league,match,market,odds,p_est,stake,event_id,selection,commence,bookmaker,reason,reliability)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (db.now(), lg, f"{ev['home_team']} - {ev['away_team']}", "h2h", odds, round(prob, 4), STAKE,
                          ev["id"], team, ev.get("commence_time"), bk, reason, "bassa" if books < 6 else "media"))
            n += 1
        conn.commit()
        return n

    def settle(self, conn):
        open_bets = conn.execute("SELECT * FROM paper_bets WHERE status='open'").fetchall()
        n = 0
        for lg in {b["league"] for b in open_bets}:
            scores = self.fetch(f"{BASE}/{lg}/scores?daysFrom=3&apiKey={self.key}")
            done = {s["id"]: s for s in scores if s.get("completed") and s.get("scores")}
            for b in [b for b in open_bets if b["league"] == lg and b["event_id"] in done]:
                sc = {x["name"]: float(x["score"]) for x in done[b["event_id"]]["scores"]}
                top = max(sc.values())
                if list(sc.values()).count(top) > 1:
                    status, pnl = "void", 0.0
                else:
                    won = sc.get(b["selection"]) == top
                    status, pnl = ("won" if won else "lost"), metrics.settle(b["stake"], b["odds"], won)
                conn.execute("UPDATE paper_bets SET status=?, pnl=? WHERE id=?", (status, pnl, b["id"]))
                n += 1
        conn.commit()
        return n

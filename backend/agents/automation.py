import os
from .base import Agent
from ..core import budget, db, metrics


class AutomationAgent(Agent):
    """Genera un report Markdown chiaro e leggibile da iPhone (docs/report.md) dai dati reali del DB."""
    name = "automation"
    interval_min = 60

    def __init__(self, out="docs/report.md"):
        self.out = out

    def _table_exists(self, conn, table_name):
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        ).fetchone()
        return row is not None

    def run(self, conn):
        f = budget.summary(conn)
        init_cap = float(f.get("initial_capital", 0.0) or 0.0)
        curr_cap = float(f.get("current_capital", init_cap) or 0.0)
        costs = float(f.get("costs", 0.0) or 0.0)
        revenue = float(f.get("revenue", 0.0) or 0.0)
        net_profit = float(f.get("net_profit", revenue - costs) or 0.0)

        bets = [dict(r) for r in conn.execute("SELECT * FROM paper_bets")] if self._table_exists(conn, "paper_bets") else []
        perf = metrics.performance(bets, start_bankroll=init_cap if init_cap > 0 else 100.0)
        open_bets = [b for b in bets if b.get("status") == "open"]
        prematch_open = [b for b in open_bets if str(b.get("market", "")).startswith("prematch:")]
        live_open = [b for b in open_bets if str(b.get("market", "")).startswith("live:")]

        strat = (
            conn.execute("SELECT name, score, status FROM strategies ORDER BY score DESC").fetchall()
            if self._table_exists(conn, "strategies")
            else []
        )

        opp_cols = {
            r["name"] for r in conn.execute("PRAGMA table_info(opportunities)").fetchall()
        } if self._table_exists(conn, "opportunities") else set()

        if {"monetization_score", "monetization_signal", "niche"}.issubset(opp_cols):
            opp = conn.execute(
                """SELECT title, niche, monetization_score, monetization_signal, points, url
                   FROM opportunities
                   ORDER BY monetization_score DESC, points DESC
                   LIMIT 6"""
            ).fetchall()
        elif opp_cols:
            opp = conn.execute(
                "SELECT title, points, url FROM opportunities ORDER BY points DESC LIMIT 6"
            ).fetchall()
        else:
            opp = []

        lines = [
            f"# Report APS - {db.now()}",
            "",
            "## Finanza (valori reali)",
            f"- **Capitale iniziale:** {init_cap:.2f} EUR",
            f"- **Capitale attuale:** {curr_cap:.2f} EUR",
            f"- **Costi:** {costs:.2f} EUR | **Ricavi:** {revenue:.2f} EUR",
            f"- **Profitto netto:** {net_profit:+.2f} EUR",
            "",
            "## Strategie (ranking)",
        ]

        if strat:
            for s in strat:
                lines.append(f"- **{s['name']}** — Score: `{s['score']}` ({s['status']})")
        else:
            lines.append("- Nessuna strategia registrata.")

        lines += [
            "",
            "## Basket (SIMULAZIONE, non denaro reale)",
            f"- **Chiuse:** {perf['bets']} | **Hit rate:** {perf['hit_rate']}% | **PnL:** {perf.get('pnl', 0.0):+.2f}",
            f"- **ROI:** {perf['roi']}% | **Yield:** {perf['yield']}% | **Max drawdown:** {perf['max_drawdown']}",
            f"- **Aperte totali:** {len(open_bets)} (Pronostici: {len(prematch_open)} | Live quarti: {len(live_open)})",
        ]

        if open_bets:
            lines.append("")
            lines.append("### Giocate aperte (ultime 8)")
            for b in open_bets[-8:]:
                lines.append(
                    f"- `{b.get('market', '')}` **{b.get('match', '')}** -> *{b.get('selection', '')}* "
                    f"@ `{b.get('odds', '')}` (p={b.get('p_est', '')}, stake={b.get('stake', '')})"
                )

        lines += [
            "",
            "## Segnali di mercato (da valutare)",
        ]

        if opp:
            for o in opp:
                keys = o.keys()
                if "monetization_score" in keys:
                    sig = f" [{o['monetization_signal']}]" if o["monetization_signal"] else ""
                    niche = f" ({o['niche']})" if o["niche"] else ""
                    lines.append(
                        f"- **Score {o['monetization_score']}**{niche}: {o['title']}{sig} "
                        f"({o['points']} pt) — {o['url']}"
                    )
                else:
                    lines.append(f"- {o['title']} ({o['points']} pt) — {o['url']}")
        else:
            lines.append("- Nessun segnale di mercato salvato.")

        out_dir = os.path.dirname(os.path.abspath(self.out))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(self.out, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

        return {
            "report": self.out,
            "open_bets": len(open_bets),
            "opportunities_shown": len(opp),
        }

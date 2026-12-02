import os
from .base import Agent
from ..core import budget, db, metrics

class AutomationAgent(Agent):
    """Genera il report Markdown leggibile da iPhone (docs/report.md) dai dati reali del DB."""
    name = "automation"
    interval_min = 60

    def __init__(self, out="docs/report.md"):
        self.out = out

    def run(self, conn):
        f = budget.summary(conn)
        bets = [dict(r) for r in conn.execute("SELECT * FROM paper_bets")]
        perf = metrics.performance(bets)
        strat = conn.execute("SELECT name,score,status FROM strategies ORDER BY score DESC").fetchall()
        opp = conn.execute("SELECT title,points,url FROM opportunities ORDER BY points DESC LIMIT 5").fetchall()
        L = [f"# Report APS - {db.now()}", "", "## Finanza (valori reali)",
             f"- Capitale iniziale: {f['initial_capital']:.2f} EUR", f"- Costi: {f['costs']:.2f} EUR",
             f"- Ricavi: {f['revenue']:.2f} EUR", f"- Profitto netto: {f['net_profit']:.2f} EUR", "",
             "## Strategie"] + [f"- {s['name']}: {s['score']} ({s['status']})" for s in strat]
        L += ["", "## Basket (SIMULAZIONE, non denaro reale)", f"- Giocate chiuse: {perf['bets']}",
              f"- ROI: {perf['roi']}  Yield: {perf['yield']}  Max drawdown: {perf['max_drawdown']}", "",
              "## Segnali di mercato (da valutare)"] + [f"- {o['title']} ({o['points']} punti) {o['url']}" for o in opp]
        os.makedirs(os.path.dirname(self.out), exist_ok=True)
        with open(self.out, "w") as fh:
            fh.write("\n".join(L) + "\n")
        return {"report": self.out}

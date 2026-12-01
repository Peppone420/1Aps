import json
from .base import Agent
from ..core import db

# criteri 0-10 (piu' alto = meglio). Pesi misurabili e dichiarati.
WEIGHTS = {"capital": 2, "time": 1, "ease": 1, "potential": 2, "risk": 2, "automation": 1.5, "sustainability": 1.5}
SEED = {
  "services_it": ("Servizi di automazione/report per piccole attivita' italiane",
                  dict(capital=10, time=6, ease=6, potential=7, risk=8, automation=5, sustainability=7)),
  "digital_products": ("Prodotti digitali (template, fogli) su marketplace con free tier",
                  dict(capital=10, time=7, ease=7, potential=5, risk=8, automation=8, sustainability=6)),
  "affiliate_site": ("Sito di nicchia con affiliazione",
                  dict(capital=6, time=3, ease=6, potential=6, risk=6, automation=8, sustainability=6)),
  "basketball_paper": ("Analisi basket (solo paper betting, ricerca)",
                  dict(capital=10, time=6, ease=5, potential=2, risk=2, automation=9, sustainability=3)),
  "micro_saas": ("Micro-SaaS", dict(capital=7, time=2, ease=3, potential=7, risk=5, automation=6, sustainability=7)),
}

def score(c):
    return round(sum(c[k] * w for k, w in WEIGHTS.items()) / sum(WEIGHTS.values()), 2)

class StrategyAgent(Agent):
    name = "strategy"
    def run(self, conn):
        for key, (desc, crit) in SEED.items():
            row = conn.execute("SELECT status FROM strategies WHERE name=?", (key,)).fetchone()
            status = row["status"] if row else ("active" if key == "digital_products" else
                                              "paper_only" if key == "basketball_paper" else "candidate")
            conn.execute("INSERT OR REPLACE INTO strategies VALUES(?,?,?,?,?,?)",
                         (key, desc, json.dumps(crit), score(crit), status, db.now()))
        conn.commit()
        top = conn.execute("SELECT name,score FROM strategies ORDER BY score DESC LIMIT 1").fetchone()
        db.log(conn, self.name, "info", f"Ranking aggiornato, migliore: {top['name']} ({top['score']})")
        return {"top": top["name"]}

import json
from .base import Agent
from ..core import db

# Criteri 0-10 (piu' alto = meglio). Pesi misurabili e dichiarati.
WEIGHTS = {
    "capital": 2.0,
    "time": 1.0,
    "ease": 1.0,
    "potential": 2.0,
    "risk": 2.0,
    "automation": 1.5,
    "sustainability": 1.5,
}

SEED = {
    "services_it": (
        "Servizi di automazione/report per piccole attivita' italiane",
        dict(capital=10, time=6, ease=6, potential=7, risk=8, automation=5, sustainability=7),
    ),
    "digital_products": (
        "Prodotti digitali (template, fogli) su marketplace con free tier",
        dict(capital=10, time=7, ease=7, potential=5, risk=8, automation=8, sustainability=6),
    ),
    "affiliate_site": (
        "Sito di nicchia con affiliazione",
        dict(capital=6, time=3, ease=6, potential=6, risk=6, automation=8, sustainability=6),
    ),
    "basketball_paper": (
        "Analisi basket (solo paper betting, ricerca)",
        dict(capital=10, time=6, ease=5, potential=2, risk=2, automation=9, sustainability=3),
    ),
    "micro_saas": (
        "Micro-SaaS",
        dict(capital=7, time=2, ease=3, potential=7, risk=5, automation=6, sustainability=7),
    ),
}

NICHE_STRATEGY_MAP = {
    "AI & Automations": "services_it",
    "Creator & Digital Assets": "digital_products",
    "FinTech, Billing & SaaS Ops": "micro_saas",
    "Developer Tools & APIs": "micro_saas",
}


def score(criteria, bonus=0.0):
    total_w = sum(WEIGHTS.values())
    raw = sum(float(criteria.get(k, 0)) * w for k, w in WEIGHTS.items()) / total_w
    return round(min(10.0, max(0.0, raw + bonus)), 2)


class StrategyAgent(Agent):
    name = "strategy"

    def _market_bonuses(self, conn):
        """Calcola un piccolo bonus (max +0.50) in base alle opportunita' ad alto score nel DB."""
        has_opp = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='opportunities'"
        ).fetchone()
        if not has_opp:
            return {}
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(opportunities)").fetchall()}
        if not {"niche", "monetization_score"}.issubset(cols):
            return {}

        rows = conn.execute(
            "SELECT niche, COUNT(*) AS cnt FROM opportunities WHERE monetization_score >= 65 GROUP BY niche"
        ).fetchall()
        bonuses = {}
        for r in rows:
            strat_key = NICHE_STRATEGY_MAP.get(r["niche"])
            if strat_key:
                bonuses[strat_key] = round(min(0.50, bonuses.get(strat_key, 0.0) + r["cnt"] * 0.10), 2)
        return bonuses

    def run(self, conn):
        bonuses = self._market_bonuses(conn)
        now = db.now()

        for key, (desc, crit) in SEED.items():
            default_status = (
                "active" if key == "digital_products"
                else "paper_only" if key == "basketball_paper"
                else "candidate"
            )
            final_score = score(crit, bonus=bonuses.get(key, 0.0))
            payload = {"criteria": crit, "market_bonus": bonuses.get(key, 0.0)}

            conn.execute(
                """
                INSERT INTO strategies (name, description, criteria, score, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    description = excluded.description,
                    criteria = excluded.criteria,
                    score = excluded.score,
                    updated_at = excluded.updated_at
                """,
                (key, desc, json.dumps(payload), final_score, default_status, now),
            )

        conn.commit()
        ranking = conn.execute(
            "SELECT name, score, status FROM strategies ORDER BY score DESC"
        ).fetchall()
        top = ranking[0] if ranking else {"name": "none", "score": 0}
        db.log(conn, self.name, "info", f"Ranking aggiornato, migliore: {top['name']} ({top['score']})")
        return {
            "top": top["name"],
            "ranking": [{"name": r["name"], "score": r["score"], "status": r["status"]} for r in ranking],
        }

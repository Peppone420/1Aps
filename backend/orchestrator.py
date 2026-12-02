import traceback
from datetime import datetime, timezone
from .core import db
from .agents.market import MarketResearchAgent
from .agents.basketball import BasketballAgent
from .agents.strategy import StrategyAgent
from .agents.automation import AutomationAgent
from .agents.financial import FinancialAgent
from .agents.security import SecurityAgent

def build_agents():
    return [MarketResearchAgent(), BasketballAgent(), StrategyAgent(), AutomationAgent(), FinancialAgent(), SecurityAgent()]

def due(row, interval_min):
    if not row["last_run"] or not interval_min:
        return True
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(row["last_run"])).total_seconds() / 60
    return age >= interval_min

def run_cycle(conn, agents=None):
    results = {}
    if not conn.execute("SELECT 1 FROM ledger WHERE kind='capital'").fetchone():
        conn.execute("INSERT INTO ledger(ts,kind,strategy,amount,note) VALUES(?,?,?,?,?)",
                     (db.now(), "capital", None, 20.0, "Capitale iniziale"))
        conn.commit()
    for a in agents or build_agents():
        conn.execute("INSERT OR IGNORE INTO agents(name) VALUES(?)", (a.name,))
        row = conn.execute("SELECT * FROM agents WHERE name=?", (a.name,)).fetchone()
        if not row["enabled"] or not due(row, a.interval_min):
            continue
        try:
            results[a.name] = a.run(conn)
            conn.execute("UPDATE agents SET last_run=?, last_status='ok' WHERE name=?", (db.now(), a.name))
        except Exception as e:
            conn.execute("UPDATE agents SET last_run=?, last_status=?, errors=errors+1 WHERE name=?",
                         (db.now(), "error: " + str(e)[:200], a.name))
            db.log(conn, a.name, "error", traceback.format_exc()[-300:])
        conn.commit()
    db.log(conn, "orchestrator", "info", f"Ciclo completato: {len(results)} agenti eseguiti")
    return results

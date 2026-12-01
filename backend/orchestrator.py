import json, traceback
from .core import db
from .agents.strategy import StrategyAgent
from .agents.financial import FinancialAgent
from .agents.security import SecurityAgent

AGENTS = [StrategyAgent(), FinancialAgent(), SecurityAgent()]

def run_cycle(conn):
    results = {}
    if not conn.execute("SELECT 1 FROM ledger WHERE kind='capital'").fetchone():
        conn.execute("INSERT INTO ledger(ts,kind,strategy,amount,note) VALUES(?,?,?,?,?)", (db.now(), 'capital', None, 20.0, 'Capitale iniziale'))
        conn.commit()
    for a in AGENTS:
        conn.execute("INSERT OR IGNORE INTO agents(name) VALUES(?)", (a.name,))
        if not conn.execute("SELECT enabled FROM agents WHERE name=?", (a.name,)).fetchone()["enabled"]:
            continue
        try:
            results[a.name] = a.run(conn)
            conn.execute("UPDATE agents SET last_run=?, last_status='ok' WHERE name=?", (db.now(), a.name))
        except Exception as e:
            conn.execute("UPDATE agents SET last_run=?, last_status=?, errors=errors+1 WHERE name=?",
                         (db.now(), "error: " + str(e)[:200], a.name))
            db.log(conn, a.name, "error", traceback.format_exc()[-300:])
        conn.commit()
    db.log(conn, "orchestrator", "info", f"Ciclo completato: {len(results)} agenti")
    return results

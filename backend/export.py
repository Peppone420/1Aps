import json, os
from .core import budget, metrics

def rows(conn, q):
    return [dict(r) for r in conn.execute(q)]

def export_state(conn, out="dashboard/public/data/state.json"):
    bets = rows(conn, "SELECT * FROM paper_bets")
    state = {
        "finance": budget.summary(conn),
        "strategies": rows(conn, "SELECT name,description,score,status FROM strategies ORDER BY score DESC"),
        "agents": rows(conn, "SELECT * FROM agents"),
        "approvals": rows(conn, "SELECT * FROM approvals ORDER BY id DESC LIMIT 20"),
        "paper_bets": bets[-50:],
        "opportunities": rows(conn, "SELECT * FROM opportunities ORDER BY points DESC LIMIT 30"),
        "basketball_performance": metrics.performance(bets),
        "logs": rows(conn, "SELECT * FROM logs ORDER BY id DESC LIMIT 100"),
        "note": "Valori reali dal DB. Zero = nessun dato ancora; le simulazioni sono solo in paper_bets.",
    }
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        json.dump(state, f, indent=1)
    return state

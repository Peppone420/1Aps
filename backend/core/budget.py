"""Budget guard: nessuna spesa viene registrata senza approvazione esplicita dell'utente."""
from .db import now

TOTAL_BUDGET = 20.0
RESERVE = 10.0        # riserva intoccabile
EXPERIMENTS = 10.0    # spendibile solo con approvazione

def request_spend(conn, strategy, amount, reason):
    """Crea una richiesta di approvazione. NON registra alcun costo."""
    cur = conn.execute("INSERT INTO approvals(ts,strategy,amount,reason) VALUES(?,?,?,?)",
                       (now(), strategy, amount, reason))
    conn.commit()
    return cur.lastrowid

def record_cost(conn, approval_id):
    """Registra il costo solo se la richiesta e' stata approvata dall'utente."""
    a = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    if not a or a["status"] != "approved":
        raise PermissionError("Spesa non approvata")
    if spent(conn) + a["amount"] > EXPERIMENTS + 1e-9:
        raise PermissionError("Supera il budget esperimenti (la riserva e' intoccabile)")
    conn.execute("INSERT INTO ledger(ts,kind,strategy,amount,note,approval_id) VALUES(?,?,?,?,?,?)",
                 (now(), "cost", a["strategy"], a["amount"], a["reason"], approval_id))
    conn.commit()

def spent(conn):
    return conn.execute("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE kind='cost'").fetchone()[0]

def summary(conn):
    def s(kind):
        return conn.execute("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE kind=?", (kind,)).fetchone()[0]
    capital, costs, revenue = s("capital"), s("cost"), s("revenue")
    return {"initial_capital": capital, "costs": costs, "revenue": revenue,
            "net_profit": revenue - costs, "current_capital": capital + revenue - costs,
            "roi_pct": round((revenue - costs) / costs * 100, 2) if costs else None,
            "reserve_locked": RESERVE, "experiment_budget_left": max(0.0, EXPERIMENTS - costs)}

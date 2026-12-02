"""Budget guard: nessuna spesa viene registrata senza approvazione esplicita dell'utente."""
from .db import now

TOTAL_BUDGET = 20.0
RESERVE = 10.0        # riserva intoccabile
EXPERIMENTS = 10.0    # spendibile solo con approvazione


def request_spend(conn, strategy, amount, reason):
    """Crea una richiesta di approvazione. NON registra alcun costo."""
    val = float(amount)
    if val <= 0:
        raise ValueError("L'importo della richiesta deve essere maggiore di zero")
    cur = conn.execute(
        "INSERT INTO approvals(ts,strategy,amount,reason) VALUES(?,?,?,?)",
        (now(), strategy, val, reason),
    )
    conn.commit()
    return cur.lastrowid


def record_cost(conn, approval_id):
    """Registra il costo solo se la richiesta e' stata approvata dall'utente."""
    a = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    if not a or a["status"] != "approved":
        raise PermissionError("Spesa non approvata")
    amount = float(a["amount"] or 0.0)
    if amount <= 0:
        raise ValueError("Importo approvato non valido")
    current_spent = float(spent(conn) or 0.0)
    if current_spent + amount > EXPERIMENTS + 1e-9:
        raise PermissionError("Supera il budget esperimenti (la riserva e' intoccabile)")
    conn.execute(
        "INSERT INTO ledger(ts,kind,strategy,amount,note,approval_id) VALUES(?,?,?,?,?,?)",
        (now(), "cost", a["strategy"], amount, a["reason"], approval_id),
    )
    conn.commit()


def spent(conn):
    row = conn.execute("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE kind='cost'").fetchone()
    return float(row[0] or 0.0) if row else 0.0


def summary(conn):
    def s(kind):
        row = conn.execute("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE kind=?", (kind,)).fetchone()
        return float(row[0] or 0.0) if row else 0.0

    capital, costs, revenue = s("capital"), s("cost"), s("revenue")
    total_spent = spent(conn)
    return {
        "initial_capital": capital,
        "costs": costs,
        "revenue": revenue,
        "net_profit": revenue - costs,
        "current_capital": capital + revenue - costs,
        "roi_pct": round((revenue - costs) / costs * 100, 2) if costs else None,
        "reserve_locked": RESERVE,
        "experiment_budget_left": max(0.0, EXPERIMENTS - total_spent),
    }

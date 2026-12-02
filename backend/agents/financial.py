from .base import Agent
from ..core import budget, db


class FinancialAgent(Agent):
    """Monitora cassa reale (tabella ledger), soglie di sicurezza e approvazioni pendenti."""
    name = "financial"

    def __init__(self, low_capital_ratio=0.20):
        self.low_capital_ratio = low_capital_ratio

    def _pending_approvals_count(self, conn):
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='approvals'"
        ).fetchone()
        if not row:
            return 0
        res = conn.execute(
            "SELECT COUNT(*) AS cnt FROM approvals WHERE status = 'pending'"
        ).fetchone()
        return int(res["cnt"]) if res else 0

    def run(self, conn):
        s = budget.summary(conn)
        init_cap = float(s.get("initial_capital", 0.0) or 0.0)
        curr_cap = float(s.get("current_capital", init_cap) or 0.0)
        costs = float(s.get("costs", 0.0) or 0.0)
        revenue = float(s.get("revenue", 0.0) or 0.0)
        net_profit = float(s.get("net_profit", revenue - costs) or 0.0)
        pending = self._pending_approvals_count(conn)

        threshold = init_cap * self.low_capital_ratio if init_cap > 0 else 0.0
        is_low = (init_cap > 0 and curr_cap <= threshold) or curr_cap < 0.0

        level = "warn" if (is_low or pending > 0) else "info"
        extra = f", approvazioni pending: {pending}" if pending > 0 else ""
        if is_low:
            extra += f", ATTENZIONE capitale basso (soglia {threshold:.2f} EUR)"

        db.log(
            conn,
            self.name,
            level,
            f"Capitale {curr_cap:.2f} EUR (iniziale {init_cap:.2f}), "
            f"costi {costs:.2f}, ricavi {revenue:.2f}, netto {net_profit:+.2f}{extra}",
        )

        return {
            **s,
            "pending_approvals": pending,
            "low_capital_alert": is_low,
        }

from .base import Agent
from ..core import budget, db


class SecurityAgent(Agent):
    name = "security"

    def run(self, conn):
        issues = []

        orphan = conn.execute(
            "SELECT COUNT(*) FROM ledger WHERE kind='cost' AND approval_id IS NULL"
        ).fetchone()[0]
        if orphan:
            issues.append(f"{orphan} costi senza approvazione")

        if budget.spent(conn) > budget.EXPERIMENTS + 1e-9:
            issues.append("Budget esperimenti superato")

        fin = budget.summary(conn)
        if fin.get("current_capital", 0.0) < budget.RESERVE - 1e-9:
            issues.append("Riserva intoccabile intaccata")

        failing = conn.execute(
            "SELECT name, errors FROM agents WHERE enabled=1 AND errors >= 3"
        ).fetchall()
        for ag in failing:
            issues.append(f"Agente '{ag['name']}' ha {ag['errors']} errori consecutivi")

        pending = conn.execute(
            "SELECT COUNT(*) FROM approvals WHERE status='pending'"
        ).fetchone()[0]

        for i in issues:
            db.log(conn, self.name, "error", i)
        if pending:
            db.log(conn, self.name, "warn", f"{pending} richieste in attesa di tua approvazione")
        if not issues:
            db.log(conn, self.name, "info", "Audit OK")

        return {
            "issues": issues,
            "pending_approvals": pending,
            "reserve_ok": fin.get("current_capital", 0.0) >= budget.RESERVE - 1e-9,
        }

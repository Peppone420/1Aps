import unittest, tempfile, os
from backend.core import db, budget, metrics
from backend.orchestrator import run_cycle
from backend.export import export_state

class T(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(os.path.join(tempfile.mkdtemp(), "t.db"))

    def test_spend_requires_approval(self):
        aid = budget.request_spend(self.conn, "x", 5, "dominio")
        with self.assertRaises(PermissionError):
            budget.record_cost(self.conn, aid)
        self.conn.execute("UPDATE approvals SET status='approved' WHERE id=?", (aid,))
        budget.record_cost(self.conn, aid)
        self.assertEqual(budget.spent(self.conn), 5)

    def test_reserve_untouchable(self):
        aid = budget.request_spend(self.conn, "x", 11, "troppo")
        self.conn.execute("UPDATE approvals SET status='approved'")
        with self.assertRaises(PermissionError):
            budget.record_cost(self.conn, aid)

    def test_metrics(self):
        self.assertAlmostEqual(metrics.implied_prob(1.5), 0.6667, 3)
        self.assertAlmostEqual(metrics.edge(0.70, 1.5), 0.05)
        bets = [dict(status="won", stake=1, pnl=0.5), dict(status="lost", stake=1, pnl=-1), dict(status="lost", stake=1, pnl=-1)]
        p = metrics.performance(bets)
        self.assertEqual(p["max_drawdown"], 2.0)
        self.assertEqual(p["hit_rate"], 33.33)

    def test_cycle_and_export(self):
        from backend.agents.strategy import StrategyAgent
        from backend.agents.financial import FinancialAgent
        from backend.agents.security import SecurityAgent
        r = run_cycle(self.conn, [StrategyAgent(), FinancialAgent(), SecurityAgent()])
        self.assertEqual(set(r), {"strategy", "financial", "security"})
        s = export_state(self.conn, os.path.join(tempfile.mkdtemp(), "s.json"))
        self.assertEqual(s["finance"]["revenue"], 0); self.assertEqual(s["finance"]["current_capital"], 20)
        self.assertEqual(len(s["strategies"]), 5)

if __name__ == "__main__":
    unittest.main()

from .base import Agent
from ..core import budget, db

class FinancialAgent(Agent):
    name = "financial"
    def run(self, conn):
        s = budget.summary(conn)
        db.log(conn, self.name, "info",
               f"Capitale {s['current_capital']:.2f} EUR, costi {s['costs']:.2f}, ricavi {s['revenue']:.2f}")
        return s

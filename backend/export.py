import json, os
from .core import budget, metrics
from .agents.paid_work import MARKETPLACE_SEARCHES
from .agents.registry import catalog_with_runtime

def rows(conn,q):
    return [dict(r) for r in conn.execute(q)]
def export_state(conn,out="dashboard/public/data/state.json"):
    bets=rows(conn,"SELECT * FROM paper_bets")
    agents=catalog_with_runtime(rows(conn,"SELECT * FROM agents ORDER BY name"))
    state={
      "finance":budget.summary(conn),
      "strategies":rows(conn,"SELECT name,description,score,status FROM strategies ORDER BY score DESC"),
      "agents":agents,"agent_catalog":agents,
      "approvals":rows(conn,"SELECT * FROM approvals ORDER BY id DESC LIMIT 20"),
      "paper_bets":bets[-50:],
      "opportunities":rows(conn,"SELECT * FROM opportunities ORDER BY points DESC LIMIT 30"),
      "paid_work_opportunities":rows(conn,"SELECT * FROM paid_work_opportunities WHERE status='new' ORDER BY score DESC,discovered_at DESC LIMIT 30") if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paid_work_opportunities'").fetchone() else [],
      "marketplace_searches":MARKETPLACE_SEARCHES,"basketball_performance":metrics.performance(bets),
      "logs":rows(conn,"SELECT * FROM logs ORDER BY id DESC LIMIT 100"),
      "note":"Valori reali dal DB. Zero = nessun dato ancora; le simulazioni sono solo in paper_bets."
    }
    os.makedirs(os.path.dirname(out),exist_ok=True)
    with open(out,"w",encoding="utf-8") as fh: json.dump(state,fh,indent=1,ensure_ascii=False)
    return state

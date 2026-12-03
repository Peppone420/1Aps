import inspect
import os
import traceback
from datetime import datetime, timezone
from .core import db
from .agents.market import MarketResearchAgent
from .agents.microtasks import MicrotaskAgent
from .agents.basketball import BasketballAgent
from .agents.strategy import StrategyAgent
from .agents.automation import AutomationAgent
from .agents.financial import FinancialAgent
from .agents.security import SecurityAgent


def build_agents():
    return [
        MarketResearchAgent(db_path=None),
        MicrotaskAgent(),
        BasketballAgent(),
        StrategyAgent(),
        AutomationAgent(),
        FinancialAgent(),
        SecurityAgent(),
    ]


def _agent_name(agent) -> str:
    name = getattr(agent, "name", None) or getattr(agent, "agent_name", None) or type(agent).__name__
    if not getattr(agent, "name", None):
        setattr(agent, "name", name)
    return str(name)


def _call_agent_run(agent, conn):
    run_fn = agent.run
    sig = inspect.signature(run_fn)
    params = [
        p for p in sig.parameters.values()
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
    ]
    has_varargs = any(p.kind == p.VAR_POSITIONAL for p in sig.parameters.values())
    if len(params) >= 1 or has_varargs:
        return run_fn(conn)
    return run_fn()


def due(row, interval_min):
    if not row["last_run"] or not interval_min:
        return True
    try:
        last = datetime.fromisoformat(row["last_run"])
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - last).total_seconds() / 60
        return age >= interval_min
    except Exception:
        return True


def run_cycle(conn, agents=None):
    results = {}
    if not conn.execute("SELECT 1 FROM ledger WHERE kind='capital'").fetchone():
        conn.execute(
            "INSERT INTO ledger(ts,kind,strategy,amount,note) VALUES(?,?,?,?,?)",
            (db.now(), "capital", None, 20.0, "Capitale iniziale"),
        )
        conn.commit()

    for a in agents or build_agents():
        name = _agent_name(a)
        interval_min = getattr(a, "interval_min", 0)
        conn.execute("INSERT OR IGNORE INTO agents(name) VALUES(?)", (name,))
        row = conn.execute("SELECT * FROM agents WHERE name=?", (name,)).fetchone()
        force_market = name == "market" and os.getenv("APS_FORCE_MARKET", "").lower() == "true"
        force_microtasks = name == "microtasks" and os.getenv("APS_FORCE_MICROTASKS", "").lower() == "true"
        forced = force_market or force_microtasks
        if row and (not row["enabled"] or (not forced and not due(row, interval_min))):
            continue
        try:
            results[name] = _call_agent_run(a, conn)
            conn.execute(
                "UPDATE agents SET last_run=?, last_status='ok' WHERE name=?",
                (db.now(), name),
            )
        except Exception as e:
            conn.execute(
                "UPDATE agents SET last_run=?, last_status=?, errors=errors+1 WHERE name=?",
                (db.now(), "error: " + str(e)[:200], name),
            )
            db.log(conn, name, "error", traceback.format_exc()[-300:])
        conn.commit()

    db.log(conn, "orchestrator", "info", f"Ciclo completato: {len(results)} agenti eseguiti")
    return results

import json
import os
import time
import traceback
from .core import db
from .agents.market import MarketResearchAgent
from .agents.microtasks import MicrotaskAgent
from .agents.basketball import BasketballAgent
from .agents.strategy import StrategyAgent
from .agents.automation import AutomationAgent
from .agents.financial import FinancialAgent
from .agents.security import SecurityAgent
from .coordinator import plan_cycle


def build_agents():
    """Only these explicitly managed agents run in the central APS cycle."""
    return [MarketResearchAgent(db_path=None), MicrotaskAgent(), BasketballAgent(),
            StrategyAgent(), AutomationAgent(), FinancialAgent(), SecurityAgent()]


def _agent_name(agent):
    return str(getattr(agent, "name", None) or getattr(agent, "agent_name", None) or type(agent).__name__)


def _call_agent_run(agent, conn):
    fn = agent.run
    try:
        import inspect
        sig = inspect.signature(fn)
        params = [p for p in sig.parameters.values()
                  if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        has_varargs = any(p.kind == p.VAR_POSITIONAL for p in sig.parameters.values())
        return fn(conn) if len(params) >= 1 or has_varargs else fn()
    except (ValueError, TypeError):
        return fn(conn)


def _result_summary(result, limit=1200):
    try:
        value = json.dumps(result, ensure_ascii=False, default=str, separators=(",", ":"))
    except Exception:
        value = str(result)
    return value[:limit]


def run_cycle(conn, agents=None):
    results = {}
    agents = list(agents if agents is not None else build_agents())
    if not conn.execute("SELECT 1 FROM ledger WHERE kind='capital'").fetchone():
        conn.execute("INSERT INTO ledger(ts,kind,strategy,amount,note) VALUES(?,?,?,?,?)",
                     (db.now(), "capital", None, 20.0, "Capitale iniziale"))
        conn.commit()

    # Ensure every managed agent has a runtime row before planning.
    for agent in agents:
        conn.execute("INSERT OR IGNORE INTO agents(name) VALUES(?)", (_agent_name(agent),))
    conn.commit()
    runtime = [dict(row) for row in conn.execute("SELECT * FROM agents").fetchall()]
    forced = set()
    if os.getenv("APS_FORCE_MARKET", "").lower() == "true":
        forced.add("market")
    if os.getenv("APS_FORCE_MICROTASKS", "").lower() == "true":
        forced.add("microtasks")

    plan = plan_cycle(agents, runtime, forced_names=forced)
    for item in plan["skipped"]:
        db.log(conn, "coordinator", "info",
               f"{item['decision'].upper()} {item['name']}: {item['reason']}")
    db.log(conn, "coordinator", "info",
           "Piano ciclo: " + ", ".join(x["name"] for x in plan["selected"]) +
           f"; rinviati/esclusi: {len(plan['skipped'])}; limite: {plan['max_agents_per_cycle'] or 'nessuno'}")

    for item in plan["selected"]:
        agent = item["agent"]
        name = item["name"]
        started = time.perf_counter()
        try:
            result = _call_agent_run(agent, conn)
            duration = int((time.perf_counter() - started) * 1000)
            stamp = db.now()
            results[name] = result
            conn.execute("""UPDATE agents SET last_run=?,last_status='ok',last_duration_ms=?,
                last_result_summary=?,last_success=?,consecutive_errors=0,total_runs=total_runs+1
                WHERE name=?""", (stamp, duration, _result_summary(result), stamp, name))
        except Exception as exc:
            duration = int((time.perf_counter() - started) * 1000)
            conn.execute("""UPDATE agents SET last_run=?,last_status=?,last_duration_ms=?,
                last_result_summary=?,errors=errors+1,consecutive_errors=consecutive_errors+1,
                total_runs=total_runs+1 WHERE name=?""",
                (db.now(), "error: " + str(exc)[:200], duration,
                 _result_summary({"error": str(exc)}), name))
            db.log(conn, name, "error", traceback.format_exc()[-300:])
        conn.commit()

    db.log(conn, "orchestrator", "info",
           f"Ciclo completato: {len(results)} agenti eseguiti con successo")
    return results

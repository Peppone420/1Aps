"""Deterministic APS scheduling policy.

The coordinator only schedules existing managed agents. It never activates dormant
or support modules and never authorizes spending or external side effects.
"""
import os
from datetime import datetime, timezone

# Lower number runs earlier. Security checks precede any research/build work.
PRIORITY = {
    "security": 0,
    "microtasks": 10,
    "market": 20,
    "financial": 30,
    "basketball": 40,
    "strategy": 50,
    "automation": 60,
}


def _as_utc(value):
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
        except ValueError:
            return None
    return None


def is_due(last_run, interval_min, now=None):
    """Missing/invalid history is due; interval 0 means every APS cycle."""
    if not last_run or not interval_min:
        return True
    last = _as_utc(last_run)
    if last is None:
        return True
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return (current.astimezone(timezone.utc) - last).total_seconds() >= int(interval_min) * 60


def plan_cycle(agents, runtime_rows, now=None, forced_names=None, max_agents=None):
    """Return ordered run decisions and explicit skip/defer reasons."""
    forced_names = set(forced_names or ())
    rows = {str(row.get("name")): row for row in runtime_rows}
    candidates, skipped = [], []
    for agent in agents:
        name = str(getattr(agent, "name", None) or type(agent).__name__)
        row = rows.get(name, {})
        interval = max(0, int(getattr(agent, "interval_min", 0) or 0))
        if row and not bool(row.get("enabled", 1)):
            skipped.append({"name": name, "decision": "skip", "reason": "disabilitato"})
            continue
        forced = name in forced_names
        if not forced and not is_due(row.get("last_run"), interval, now):
            skipped.append({"name": name, "decision": "skip", "reason": "intervallo non scaduto", "interval_min": interval})
            continue
        candidates.append({
            "name": name, "agent": agent, "decision": "run",
            "reason": "forzato" if forced else "prima esecuzione" if not row.get("last_run") else "intervallo scaduto",
            "interval_min": interval, "priority": PRIORITY.get(name, 100),
        })

    candidates.sort(key=lambda item: (item["priority"], item["name"]))
    try:
        cap = int(max_agents if max_agents is not None else os.getenv("APS_MAX_AGENTS_PER_CYCLE", "0"))
    except (TypeError, ValueError):
        cap = 0
    if cap > 0 and len(candidates) > cap:
        deferred = candidates[cap:]
        candidates = candidates[:cap]
        skipped.extend({"name": item["name"], "decision": "defer", "reason": "limite agenti per ciclo", "priority": item["priority"]} for item in deferred)

    return {"selected": candidates, "skipped": skipped, "max_agents_per_cycle": cap}

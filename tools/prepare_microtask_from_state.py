"""Prepare one manually approved, eligible APS microtask using the Gemini Actions secret.

The task is fetched from the latest public APS snapshot. This script never claims,
submits, messages, or delivers the task. It creates a private draft artifact only.
"""
import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agents.microtask_executor import MicrotaskDraftExecutor


STATE_URL = "https://raw.githubusercontent.com/Peppone420/1Aps/main/dashboard/public/data/state.json"


def truthy(value):
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def main():
    external_id = str(os.getenv("APS_MICROTASK_EXTERNAL_ID", "")).strip()
    if not external_id:
        raise SystemExit("Manca external_id: seleziona un incarico dalla Dashboard APS.")
    if not truthy(os.getenv("APS_MICROTASK_CLIENT_AI_AUTHORIZED")):
        raise SystemExit("Bloccato: conferma esplicita dell'autorizzazione AI del cliente non fornita.")
    if not truthy(os.getenv("APS_MICROTASK_DATA_NON_SENSITIVE")):
        raise SystemExit("Bloccato: il brief non è stato attestato come privo di dati sensibili.")
    if not os.getenv("GEMINI_API_KEY", "").strip():
        raise SystemExit("GEMINI_API_KEY non configurata nei GitHub Actions Secrets.")
    
    response = requests.get(STATE_URL, timeout=20)
    response.raise_for_status()
    state = response.json()
    task = next((item for item in state.get("microtask_opportunities", [])
                 if str(item.get("external_id") or "") == external_id), None)
    if not task:
        raise SystemExit("Incarico non trovato nello snapshot APS aggiornato.")
    checks = task.get("shortlist_checks")
    if task.get("shortlist_eligible") is not True or task.get("worthwhile") is not True:
        raise SystemExit("Incarico escluso dai filtri economici/operativi APS.")
    if not isinstance(checks, dict) or not checks or not all(checks.values()):
        raise SystemExit("Uno o più controlli di sicurezza/economia non sono superati.")
    if task.get("status_verified") is not True or task.get("one_off_scope_ok") is not True:
        raise SystemExit("L'incarico non è verificato come aperto e a consegna singola.")
    if int(task.get("estimated_human_review_minutes") or 10**6) > 15:
        raise SystemExit("Revisione umana stimata oltre 15 minuti: incarico escluso.")
    if task.get("token_cost_pricing_configured") is not True:
        raise SystemExit("Prezzo dei token Gemini non configurato: nessuna chiamata eseguita.")
    description = str(task.get("description") or "").strip()
    if not description:
        raise SystemExit("Il feed non contiene un brief utilizzabile.")
    try:
        gross_net = float(task.get("net_if_awarded_before_ai_cost_eur") or 0)
        expected_net = float(task.get("expected_net_per_attempt_eur") or 0)
    except (TypeError, ValueError):
        gross_net, expected_net = 0.0, 0.0
    if gross_net <= 0 or expected_net <= 0:
        raise SystemExit("Margine netto non positivo: Gemini non viene chiamato.")

    configured_cap = float(os.getenv("APS_MICROTASK_MAX_AI_COST_EUR", "0.01") or "0.01")
    per_task_cap = min(configured_cap, gross_net * 0.5)
    if per_task_cap <= 0:
        raise SystemExit("Tetto di costo Gemini non positivo.")

    planned_output = int(task.get("estimated_output_tokens") or 256)
    max_output = max(128, min(1200, planned_output * 2))
    brief = {
        "human_approved": True,
        "ai_use_authorized": True,
        "client_permission_evidence": (
            "Conferma manuale dell'utente nel workflow GitHub Actions: "
            "autorizzazione del cliente per questo specifico incarico."
        ),
        "data_is_non_sensitive": True,
        "category": task.get("category"),
        "title": task.get("title"),
        "description": description,
    }
    executor = MicrotaskDraftExecutor(
        max_output_tokens=max_output,
        max_cost_eur=per_task_cap,
    )
    result = executor.prepare(brief, output_dir="private_work/drafts")
    result["external_id"] = external_id
    result["task_url"] = task.get("url")
    result["task_budget_eur"] = task.get("budget_eur")
    result["task_expected_net_eur"] = expected_net
    result["per_task_ai_cost_cap_eur"] = round(per_task_cap, 6)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

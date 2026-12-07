"""Prepare one manually approved, eligible APS microtask using the Gemini Actions secret.

The task is fetched from the latest public APS snapshot. This script never claims,
submits, messages, or delivers the task. It creates a private draft artifact only.
"""
import json
import os
import hashlib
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


def build_manual_task(title, category, description, net_payout_eur, platform, url=""):
    allowed = {"transcription", "copywriting", "translation", "proofreading", "data_entry", "summarization"}
    title = str(title or "").strip()
    category = str(category or "").strip().lower()
    description = str(description or "").strip()
    platform = str(platform or "").strip().lower()
    try:
        net_payout = float(net_payout_eur)
    except (TypeError, ValueError):
        net_payout = 0.0
    if not title or len(title) > 160:
        raise ValueError("Titolo mancante o troppo lungo.")
    if category not in allowed:
        raise ValueError("Categoria non supportata.")
    if len(description) < 20 or len(description) > 12000:
        raise ValueError("Il brief deve contenere da 20 a 12.000 caratteri.")
    if net_payout <= 0:
        raise ValueError("Inserisci il compenso netto positivo dopo le fee della piattaforma.")
    if platform not in {"etsy", "fiverr", "other"}:
        raise ValueError("Piattaforma non riconosciuta.")
    safe_id = hashlib.sha256((platform + "|" + title + "|" + description).encode("utf-8")).hexdigest()[:16]
    return {"external_id": "manual_" + safe_id, "title": title, "category": category,
            "description": description, "net_payout_eur": net_payout,
            "platform": platform, "url": str(url or "").strip()}


def main():
    manual_description = os.getenv("APS_MICROTASK_MANUAL_DESCRIPTION", "").strip()
    external_id = str(os.getenv("APS_MICROTASK_EXTERNAL_ID", "")).strip()
    manual_task = None
    if manual_description:
        manual_task = build_manual_task(
            os.getenv("APS_MICROTASK_MANUAL_TITLE"), os.getenv("APS_MICROTASK_MANUAL_CATEGORY"),
            manual_description, os.getenv("APS_MICROTASK_MANUAL_NET_PAYOUT_EUR"),
            os.getenv("APS_MICROTASK_MANUAL_PLATFORM", "other"), os.getenv("APS_MICROTASK_MANUAL_URL", "")
        )
        external_id = manual_task["external_id"]
    elif not external_id:
        raise SystemExit("Inserisci un ID APS oppure compila il brief manuale Etsy/Fiverr.")
    if not truthy(os.getenv("APS_MICROTASK_CLIENT_AI_AUTHORIZED")):
        raise SystemExit("Bloccato: conferma esplicita dell'autorizzazione AI del cliente non fornita.")
    if not truthy(os.getenv("APS_MICROTASK_DATA_NON_SENSITIVE")):
        raise SystemExit("Bloccato: il brief non è stato attestato come privo di dati sensibili.")
    if not os.getenv("GEMINI_API_KEY", "").strip():
        raise SystemExit("GEMINI_API_KEY non configurata nei GitHub Actions Secrets.")
    
    if manual_task:
        task = {"external_id": external_id, "title": manual_task["title"],
                "category": manual_task["category"], "description": manual_task["description"],
                "url": manual_task["url"], "budget_eur": manual_task["net_payout_eur"],
                "net_if_awarded_before_ai_cost_eur": manual_task["net_payout_eur"],
                "expected_net_per_attempt_eur": manual_task["net_payout_eur"],
                "estimated_output_tokens": 400}
        gross_net = expected_net = manual_task["net_payout_eur"]
    else:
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
        try:
            gross_net = float(task.get("net_if_awarded_before_ai_cost_eur") or 0)
            expected_net = float(task.get("expected_net_per_attempt_eur") or 0)
        except (TypeError, ValueError):
            gross_net, expected_net = 0.0, 0.0
        if gross_net <= 0 or expected_net <= 0:
            raise SystemExit("Margine netto non positivo: Gemini non viene chiamato.")

    description = str(task.get("description") or "").strip()
    if not description:
        raise SystemExit("Il brief non contiene testo utilizzabile.")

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
    result["manual_platform"] = manual_task["platform"] if manual_task else None
    result["manual_submission_required"] = True
    result["per_task_ai_cost_cap_eur"] = round(per_task_cap, 6)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

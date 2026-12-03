"""Loopback-only bridge: one-click, consent-gated local microtask drafting.

Run locally with GEMINI_API_KEY and explicit positive Gemini token rates configured.
The dashboard sends only a listing ID and human attestations; this server fetches the
public APS state itself and writes drafts under private_work/drafts. It never submits.
"""
import json
import sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agents.microtask_executor import MicrotaskDraftExecutor


STATE_URL = "https://raw.githubusercontent.com/Peppone420/1Aps/main/dashboard/public/data/state.json"
ALLOWED_ORIGINS = {
    "https://peppone420.github.io",
    "http://127.0.0.1:8765",
    "http://localhost:8765",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "APS-Microtask-Local/1.0"

    def _json(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self):
        origin = self.headers.get("Origin")
        if origin not in ALLOWED_ORIGINS:
            self.send_response(403)
            self.end_headers()
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"ok": True, "service": "APS local microtask draft bridge"})
        else:
            self._json(404, {"error": "Not found"})

    def do_POST(self):
        if self.path != "/api/microtasks/prepare":
            self._json(404, {"error": "Not found"})
            return
        origin = self.headers.get("Origin")
        if origin and origin not in ALLOWED_ORIGINS:
            self._json(403, {"error": "Origine non autorizzata"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 16_384:
                raise ValueError("Richiesta vuota o troppo grande")
            request = json.loads(self.rfile.read(length).decode("utf-8"))
            external_id = str(request.get("external_id") or "").strip()
            if not external_id or request.get("human_approved") is not True:
                raise PermissionError("Serve un'approvazione umana esplicita")
            if request.get("ai_use_authorized") is not True or not str(request.get("client_permission_evidence") or "").strip():
                raise PermissionError("Manca il consenso verificabile del cliente all'uso dell'AI")
            if request.get("data_is_non_sensitive") is not True:
                raise PermissionError("I dati non sono attestati come non sensibili")

            response = requests.get(STATE_URL, timeout=20)
            response.raise_for_status()
            state = response.json()
            task = next((x for x in state.get("microtask_opportunities", [])
                         if str(x.get("external_id")) == external_id), None)
            if not task:
                raise ValueError("Annuncio non presente nello snapshot APS aggiornato")
            if task.get("shortlist_eligible") is not True or task.get("worthwhile") is not True or task.get("decision") != "SHORT_TASK_WORTH_REVIEWING":
                raise PermissionError("L'annuncio non supera più i filtri severi della shortlist")
            if task.get("status_verified") is not True or task.get("estimated_human_review_minutes", 10**9) > 15:
                raise PermissionError("Stato dell'annuncio o tempo umano non idonei")
            if not task.get("shortlist_checks") or not all(task["shortlist_checks"].values()):
                raise PermissionError("Uno o più controlli di selezione non risultano superati")
            if task.get("token_cost_pricing_configured") is not True:
                raise PermissionError("Costo token non verificato: generazione bloccata")
            if not str(task.get("description") or "").strip():
                raise ValueError("Il feed non contiene un brief testuale utilizzabile")
            if task.get("source") == "jobbi_index":
                if str(task.get("payment_state") or "").lower() != "funded":
                    raise PermissionError("Pagamento Jobbi non indicato come funded")
                if str(task.get("payout_grade") or "").upper() not in ("A", "B"):
                    raise PermissionError("Affidabilità payout Jobbi insufficiente")
                if str(task.get("payout_rail") or "unspecified") == "unspecified":
                    raise PermissionError("Metodo di pagamento non specificato")

            brief = {
                "human_approved": True,
                "ai_use_authorized": True,
                "client_permission_evidence": str(request["client_permission_evidence"]).strip(),
                "data_is_non_sensitive": True,
                "category": task.get("category"),
                "title": task.get("title"),
                "description": task.get("description"),
            }
            result = MicrotaskDraftExecutor().prepare(brief)
            self._json(201, result)
        except PermissionError as exc:
            self._json(403, {"error": str(exc)})
        except (ValueError, KeyError, requests.RequestException) as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:
            self._json(500, {"error": str(exc)})

    def log_message(self, fmt, *args):
        # Keep the local console useful without logging request bodies or secrets.
        super().log_message(fmt, *args)


def main():
    host, port = "127.0.0.1", 8765
    print(f"APS microtask bridge attivo solo su http://{host}:{port}")
    print("Lascia aperta questa finestra; premi Ctrl+C per fermarlo.")
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()

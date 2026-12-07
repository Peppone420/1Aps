import argparse
import http.server
import importlib
import inspect
import json
import os
import socketserver
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core import budget, db  # noqa: E402
from backend.agents.registry import catalog_with_runtime  # noqa: E402


def load_orchestrator_fn():
    """Tenta di importare e avviare orchestrator.py in modo flessibile."""
    try:
        mod = importlib.import_module("backend.orchestrator")
    except ModuleNotFoundError:
        mod = importlib.import_module("orchestrator")

    for fn_name in ("run_cycle", "run", "main", "step"):
        fn = getattr(mod, fn_name, None)
        if callable(fn):
            return fn
    return None


def run_once(conn):
    orch_fn = load_orchestrator_fn()
    if orch_fn is not None:
        sig = inspect.signature(orch_fn)
        params = [
            p for p in sig.parameters.values()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        ]
        if len(params) == 0:
            orch_fn()
        else:
            orch_fn(conn)
        return

    # Fallback se orchestrator.py espone una classe Orchestrator
    for mod_name in ("backend.orchestrator", "orchestrator"):
        try:
            mod = importlib.import_module(mod_name)
            cls = getattr(mod, "Orchestrator", None)
            if cls is not None:
                inst = cls(conn) if "conn" in inspect.signature(cls).parameters else cls()
                for m_name in ("run_cycle", "run", "step"):
                    m = getattr(inst, m_name, None)
                    if callable(m):
                        m()
                        return
        except ModuleNotFoundError:
            continue

    raise RuntimeError("Nessuna funzione/classe eseguibile trovata in orchestrator.py")


def rows_to_dicts(conn, query, params=()):
    try:
        cur = conn.execute(query, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception:
        return []


def export_state(conn, out_path: Path):
    out_path.parent.mkdir(parents=True, exist_ok=True)

    fin = budget.summary(conn)
    strategies = rows_to_dicts(
        conn,
        "SELECT name, description, score, status, updated FROM strategies ORDER BY score DESC",
    )
    runtime_agents = rows_to_dicts(conn, "SELECT * FROM agents ORDER BY name ASC")
    agents = catalog_with_runtime(runtime_agents)
    opportunities = rows_to_dicts(
        conn,
        "SELECT * FROM opportunities ORDER BY id DESC LIMIT 30",
    )
    microtask_opportunities = rows_to_dicts(
        conn,
        "SELECT * FROM microtask_opportunities ORDER BY score DESC, discovered_at DESC LIMIT 50",
    )
    paper_bets = rows_to_dicts(
        conn,
        "SELECT * FROM paper_bets ORDER BY id DESC LIMIT 100",
    )

    product_drafts = []
    drafts_dir = ROOT / "products" / "drafts"
    if drafts_dir.exists():
        for folder in sorted(drafts_dir.iterdir()):
            readme = folder / "README.md"
            listing = folder / "payhip_listing.md"
            if folder.is_dir() and readme.exists():
                heading = next((line[2:].strip() for line in readme.read_text(encoding="utf-8").splitlines() if line.startswith("# ")), folder.name)
                metadata_file = folder / "metadata.json"
                metadata = {}
                if metadata_file.exists():
                    try:
                        metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        metadata = {}
                product_drafts.append({"slug": folder.name, "title": heading,
                    "status": "draft_unpublished", "path": str(folder),
                    "listing_file": str(listing) if listing.exists() else None,
                    "metadata_file": str(metadata_file) if metadata_file.exists() else None,
                    **metadata})
    approvals = rows_to_dicts(
        conn,
        "SELECT * FROM approvals ORDER BY id DESC LIMIT 50",
    )
    logs = rows_to_dicts(
        conn,
        "SELECT id, ts, agent, level, msg FROM logs ORDER BY id DESC LIMIT 120",
    )

    financial_alerts = rows_to_dicts(conn, "SELECT * FROM financial_alerts ORDER BY id DESC LIMIT 100")
    crypto_analysis = rows_to_dicts(conn, "SELECT * FROM crypto_analysis ORDER BY symbol")
    market_quotes = rows_to_dicts(conn, "SELECT * FROM market_quotes ORDER BY symbol")
    basketball_quotes = rows_to_dicts(conn, "SELECT * FROM basketball_quotes ORDER BY CASE WHEN league='basketball_nba' THEN 0 ELSE 1 END, commence_time, home_team LIMIT 300")

    payload = {
        "generated_at": db.now(),
        "finance": fin,
        "market_quotes": market_quotes,
        "financial_alerts": financial_alerts,
        "crypto_analysis": crypto_analysis,
        "basketball_quotes": basketball_quotes,
        "strategies": strategies,
        "agents": agents,
        "agent_catalog": agents,
        "opportunities": opportunities,
        "microtask_opportunities": [dict(row, **(json.loads(row.get("economics_json") or "{}"))) for row in microtask_opportunities],
        "product_drafts": product_drafts,
        "paper_bets": paper_bets,
        "approvals": approvals,
        "logs": logs,
    }

    tmp_path = out_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, out_path)
    return payload


def serve_dashboard(port: int):
    handler = lambda *args, **kwargs: http.server.SimpleHTTPRequestHandler(
        *args, directory=str(ROOT), **kwargs
    )
    with socketserver.TCPServer(("127.0.0.1", port), handler) as httpd:
        print(f"Dashboard disponibile su http://127.0.0.1:{port}/index.html")
        print("Premi CTRL+C per fermare il server.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServer arrestato.")


def init_database(conn):
    for init_name in ("init_db", "init", "initialize", "setup_db", "create_tables", "migrate"):
        init_fn = getattr(db, init_name, None)
        if callable(init_fn):
            sig = inspect.signature(init_fn)
            params = [
                p for p in sig.parameters.values()
                if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
            ]
            if len(params) == 0:
                init_fn()
            else:
                init_fn(conn)
            return


def main():
    parser = argparse.ArgumentParser(description="Avvia ciclo APS, esporta state.json e serve la dashboard.")
    parser.add_argument("--loop", type=int, default=0, help="Secondi tra un ciclo e l'altro (0 = esegui una volta)")
    parser.add_argument("--serve", action="store_true", help="Avvia il server web locale per index.html")
    parser.add_argument("--port", type=int, default=8080, help="Porta del server locale")
    parser.add_argument(
        "--out",
        type=str,
        default=str(ROOT / "dashboard" / "public" / "data" / "state.json"),
        help="Percorso di output di state.json",
    )
    args = parser.parse_args()

    out_path = Path(args.out)

    def cycle():
        conn = db.connect()
        try:
            init_database(conn)
            run_once(conn)
            export_state(conn, out_path)
            print(f"[{db.now()}] Ciclo completato e {out_path} aggiornato.")
        finally:
            conn.close()

    cycle()

    if args.loop > 0 and not args.serve:
        while True:
            time.sleep(args.loop)
            cycle()
    elif args.serve:
        if args.loop > 0:
            import threading

            def bg_loop():
                while True:
                    time.sleep(args.loop)
                    try:
                        cycle()
                    except Exception as exc:
                        print(f"[LOOP ERROR] {exc}")

            threading.Thread(target=bg_loop, daemon=True).start()
        serve_dashboard(args.port)


if __name__ == "__main__":
    main()

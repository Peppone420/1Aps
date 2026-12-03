import json
import os
import sqlite3
from datetime import datetime, timezone

DB_PATH = os.environ.get("APS_DB", "data/aps.db")
SCHEMA = """
CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY,ts TEXT,agent TEXT,level TEXT,msg TEXT);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY,ts TEXT,agent TEXT,type TEXT,payload TEXT,status TEXT DEFAULT 'pending',result TEXT);
CREATE TABLE IF NOT EXISTS strategies(name TEXT PRIMARY KEY,description TEXT,criteria TEXT,score REAL,status TEXT,updated TEXT);
CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY,ts TEXT,kind TEXT CHECK(kind IN ('capital','cost','revenue')),strategy TEXT,amount REAL,note TEXT,approval_id INTEGER);
CREATE TABLE IF NOT EXISTS approvals(id INTEGER PRIMARY KEY,ts TEXT,strategy TEXT,amount REAL,reason TEXT,status TEXT DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS paper_bets(id INTEGER PRIMARY KEY,ts TEXT,league TEXT,match TEXT,market TEXT,odds REAL,p_est REAL,stake REAL,status TEXT DEFAULT 'open',pnl REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS agents(name TEXT PRIMARY KEY,enabled INTEGER DEFAULT 1,last_run TEXT,last_status TEXT,errors INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS opportunities(id INTEGER PRIMARY KEY,ts TEXT,source TEXT,keyword TEXT,title TEXT,url TEXT UNIQUE,points INTEGER,status TEXT DEFAULT 'new');
"""
EXTRA = {
"paper_bets":[("event_id","TEXT"),("selection","TEXT"),("commence","TEXT"),("bookmaker","TEXT"),("reason","TEXT"),("reliability","TEXT")],
"opportunities":[("external_id","TEXT"),("niche","TEXT DEFAULT 'General'"),("monetization_signal","TEXT DEFAULT ''"),("monetization_score","INTEGER DEFAULT 0"),("num_comments","INTEGER DEFAULT 0"),("created_at","INTEGER DEFAULT 0"),("discovered_at","INTEGER DEFAULT 0")],
"agents":[("last_duration_ms","INTEGER"),("last_result_summary","TEXT"),("last_success","TEXT"),("consecutive_errors","INTEGER DEFAULT 0"),("total_runs","INTEGER DEFAULT 0")]
}
def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
def connect(path=None,timeout=30.0):
    target=path or DB_PATH; directory=os.path.dirname(target)
    if directory: os.makedirs(directory,exist_ok=True)
    conn=sqlite3.connect(target,timeout=timeout); conn.row_factory=sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;"); conn.execute("PRAGMA journal_mode = WAL;")
    conn.executescript(SCHEMA); migrate(conn); return conn
def migrate(conn):
    for table,cols in EXTRA.items():
        have={r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name,kind in cols:
            if name not in have: conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    # Existing rows predate telemetry: preserve history without inventing duration data.
    conn.execute("UPDATE agents SET total_runs=1 WHERE total_runs=0 AND last_run IS NOT NULL")
    conn.execute("UPDATE agents SET last_success=last_run WHERE last_success IS NULL AND lower(coalesce(last_status,''))='ok' AND last_run IS NOT NULL")
    conn.execute("UPDATE agents SET consecutive_errors=1 WHERE consecutive_errors=0 AND lower(coalesce(last_status,'')) LIKE 'error:%'")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_logs_ts ON logs(ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_paper_bets_status ON paper_bets(status)")
    conn.commit()
def log(conn,agent,level,msg):
    conn.execute("INSERT INTO logs(ts,agent,level,msg) VALUES(?,?,?,?)",(now(),agent,level,msg)); conn.commit()
def enqueue(conn,agent,type_,payload=None):
    conn.execute("INSERT INTO tasks(ts,agent,type,payload) VALUES(?,?,?,?)",(now(),agent,type_,json.dumps(payload or {}))); conn.commit()

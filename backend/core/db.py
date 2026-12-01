import sqlite3, os, json
from datetime import datetime, timezone

DB_PATH = os.environ.get("APS_DB", "data/aps.db")
SCHEMA = """
CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY, ts TEXT, agent TEXT, level TEXT, msg TEXT);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, ts TEXT, agent TEXT, type TEXT, payload TEXT, status TEXT DEFAULT 'pending', result TEXT);
CREATE TABLE IF NOT EXISTS strategies(name TEXT PRIMARY KEY, description TEXT, criteria TEXT, score REAL, status TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT CHECK(kind IN ('capital','cost','revenue')), strategy TEXT, amount REAL, note TEXT, approval_id INTEGER);
CREATE TABLE IF NOT EXISTS approvals(id INTEGER PRIMARY KEY, ts TEXT, strategy TEXT, amount REAL, reason TEXT, status TEXT DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS paper_bets(id INTEGER PRIMARY KEY, ts TEXT, league TEXT, match TEXT, market TEXT, odds REAL, p_est REAL, stake REAL, status TEXT DEFAULT 'open', pnl REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS agents(name TEXT PRIMARY KEY, enabled INTEGER DEFAULT 1, last_run TEXT, last_status TEXT, errors INTEGER DEFAULT 0);
"""

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def connect(path=None):
    path = path or DB_PATH
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn

def log(conn, agent, level, msg):
    conn.execute("INSERT INTO logs(ts,agent,level,msg) VALUES(?,?,?,?)", (now(), agent, level, msg))
    conn.commit()

def enqueue(conn, agent, type_, payload=None):
    conn.execute("INSERT INTO tasks(ts,agent,type,payload) VALUES(?,?,?,?)",
                 (now(), agent, type_, json.dumps(payload or {})))
    conn.commit()

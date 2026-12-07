"""Discover bounded, fixed-price one-off tasks from permitted public feeds.

Etsy and Fiverr are manual marketplace entry points only: this agent does
not scrape Fiverr/Upwork, log in, send proposals, or accept contracts.
"""
import logging
import re
import sqlite3
import time
from urllib.parse import quote_plus

import requests

logger = logging.getLogger(__name__)


MARKETPLACE_SEARCHES = [
    {"name": "Fiverr", "url": "https://www.fiverr.com/search/gigs?query=excel%20spreadsheet"},
    {"name": "Etsy", "url": "https://www.etsy.com/search?q=custom%20excel%20spreadsheet"},
]


class PaidWorkScout:
    """Collect only individually scoped fixed-price deliverables; never applies or spends money."""

    name = "paid_work"
    interval_min = 360
    REMOTIVE_URL = "https://remotive.com/api/remote-jobs"
    ARBEITNOW_URL = "https://arbeitnow.com/api/job-board-api"

    SKILLS = {
        "copywriting": ("copywriting", "copywriter", "content writer", "blog writer", "seo writer"),
        "translation": ("translator", "translation", "localization", "proofreader", "editor"),
        "virtual_assistance": ("virtual assistant", "administrative assistant", "data entry", "operations assistant"),
        "research": ("research assistant", "market research", "web research", "lead generation"),
        "customer_support": ("customer support", "customer service", "chat support", "community moderator"),
        "design_content": ("social media", "newsletter", "email marketing", "content creator"),
    }
    FIXED_TERMS = ("fixed price", "fixed-price", "fixed project", "freelance project", "one-off", "one off", "single task", "per project", "project-based")
    RECURRING_TERMS = ("hourly", "per hour", "/hour", "monthly", "weekly", "retainer", "ongoing", "long-term", "long term", "part-time", "full-time", "continuous support", "subscription")

    def __init__(self, db_path=None, timeout=18, session=None):
        self.db_path = db_path
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": "APS-PaidWorkScout/1.0"})
        if db_path:
            self.ensure_table()

    def _conn(self):
        if not self.db_path:
            raise RuntimeError("PaidWorkScout requires the shared APS database connection")
        c = sqlite3.connect(self.db_path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    def ensure_table(self):
        with self._conn() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS paid_work_opportunities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_id TEXT UNIQUE,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                company TEXT DEFAULT '',
                url TEXT NOT NULL,
                category TEXT DEFAULT '',
                contract_type TEXT DEFAULT '',
                salary TEXT DEFAULT '',
                salary_eur_hour REAL,
                location TEXT DEFAULT '',
                score INTEGER DEFAULT 0,
                compensation_verified INTEGER DEFAULT 0,
                discovered_at INTEGER DEFAULT 0,
                status TEXT DEFAULT 'new'
            )""")
            c.execute("CREATE INDEX IF NOT EXISTS idx_paid_work_score ON paid_work_opportunities(score DESC)")
            c.execute("CREATE TABLE IF NOT EXISTS paid_work_source_fetches (source TEXT PRIMARY KEY, fetched_at INTEGER)")
            c.commit()

    @staticmethod
    def _hourly_eur(salary):
        text = str(salary or "").lower().replace(",", "")
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]
        if not nums:
            return None
        amount = sum(nums[:2]) / min(len(nums), 2)
        if "€" in text or "eur" in text:
            currency = 1.0
        elif "$" in text or "usd" in text:
            currency = 0.92
        elif "£" in text or "gbp" in text:
            currency = 1.17
        else:
            return None
        if any(x in text for x in ("/hour", "per hour", "hourly", "/hr")):
            return amount * currency
        if any(x in text for x in ("/year", "per year", "annually", "annual")):
            return amount * currency / 2080
        if any(x in text for x in ("/month", "per month", "monthly")):
            return amount * currency / 173
        return None

    @staticmethod
    def _project_fee(salary, contract_type):
        text = str(salary or "").lower().replace(",", "")
        kind = str(contract_type or "").lower()
        if not any(term in kind for term in ("project", "fixed", "freelance")):
            return None
        if not any(symbol in text for symbol in ("€", "eur", "$", "usd", "£", "gbp")):
            return None
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]
        if not nums:
            return None
        amount = sum(nums[:2]) / min(len(nums), 2)
        currency = 1.0 if ("€" in text or "eur" in text) else 0.92 if ("$" in text or "usd" in text) else 1.17
        return amount * currency

    @classmethod
    def _classify(cls, title, description, contract_type=""):
        text = (str(title) + " " + str(description) + " " + str(contract_type)).lower()
        category = next((name for name, terms in cls.SKILLS.items()
                         if any(term in text for term in terms)), None)
        contract = any(term in text for term in cls.FIXED_TERMS)
        recurring = any(term in text for term in cls.RECURRING_TERMS)
        return category, contract and not recurring

    @classmethod
    def _score(cls, title, description, salary, contract_type):
        category, contract = cls._classify(title, description, contract_type)
        if not category or not contract:
            return None
        hourly = cls._hourly_eur(salary)
        project_fee = cls._project_fee(salary, contract_type)
        # Reject hourly compensation even if the role is labelled freelance.
        if hourly is not None or project_fee is None or project_fee < 1:
            return None
        verified_pay = True
        score = 55 + min(35, max(0, int(project_fee / 10)))
        if any(x in (str(title) + " " + str(description)).lower()
               for x in ("portfolio", "writing sample", "experience required")):
            score += 5
        if any(x in (str(title) + " " + str(description) + " " + str(contract_type)).lower()
               for x in ("unpaid", "commission only", "pay to apply", "training fee",
                         "monthly retainer", "ongoing support", "long-term", "long term",
                         "weekly management", "hourly", "per hour", "subscription")):
            return None
        return max(0, min(100, score)), category, hourly, verified_pay

    def _due(self, conn, source, now):
        row = conn.execute("SELECT fetched_at FROM paid_work_source_fetches WHERE source=?", (source,)).fetchone()
        return not row or now - int(row["fetched_at"] or 0) >= 6 * 3600

    def _fetch_remotive(self):
        response = self.session.get(self.REMOTIVE_URL, params={"limit": 200}, timeout=self.timeout)
        response.raise_for_status()
        data = response.json()
        return data.get("jobs", []) if isinstance(data, dict) else []

    def _fetch_arbeitnow(self):
        response = self.session.get(self.ARBEITNOW_URL, timeout=self.timeout)
        response.raise_for_status()
        data = response.json()
        return data.get("data", []) if isinstance(data, dict) else []

    def run(self, conn=None):
        own = conn is None
        target = self._conn() if own else conn
        target.execute("""CREATE TABLE IF NOT EXISTS paid_work_opportunities (
            id INTEGER PRIMARY KEY AUTOINCREMENT, external_id TEXT UNIQUE,
            source TEXT NOT NULL, title TEXT NOT NULL, company TEXT DEFAULT '',
            url TEXT NOT NULL, category TEXT DEFAULT '', contract_type TEXT DEFAULT '',
            salary TEXT DEFAULT '', salary_eur_hour REAL, location TEXT DEFAULT '',
            score INTEGER DEFAULT 0, compensation_verified INTEGER DEFAULT 0,
            discovered_at INTEGER DEFAULT 0, status TEXT DEFAULT 'new'
        )""")
        target.execute("CREATE TABLE IF NOT EXISTS paid_work_source_fetches (source TEXT PRIMARY KEY, fetched_at INTEGER)")
        target.commit()
        now = int(time.time())
        counts = {"remotive": 0, "arbeitnow": 0}
        errors = []
        try:
            for source, fetcher in (("remotive", self._fetch_remotive), ("arbeitnow", self._fetch_arbeitnow)):
                if not self._due(target, source, now):
                    continue
                try:
                    jobs = fetcher()
                    for job in jobs:
                        if not isinstance(job, dict):
                            continue
                        title = str(job.get("title") or "").strip()
                        description = re.sub(r"<[^>]+>", " ", str(job.get("description") or ""))
                        salary = str(job.get("salary") or "")
                        contract = str(job.get("job_type") or job.get("job_type_slug") or " ".join(job.get("tags", []) if isinstance(job.get("tags"), list) else []))
                        scored = self._score(title, description, salary, contract)
                        url = str(job.get("url") or job.get("job_url") or "").strip()
                        if not scored or not url.startswith("https://"):
                            continue
                        score, category, hourly, verified_pay = scored
                        if score < 40:
                            continue
                        external = f"{source}:{job.get('id') or url}"
                        target.execute("""INSERT INTO paid_work_opportunities
                            (external_id,source,title,company,url,category,contract_type,salary,
                             salary_eur_hour,location,score,compensation_verified,discovered_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                            ON CONFLICT(external_id) DO UPDATE SET
                              score=excluded.score, salary=excluded.salary,
                              salary_eur_hour=excluded.salary_eur_hour,
                              compensation_verified=excluded.compensation_verified""",
                            (external, source, title, str(job.get("company_name") or job.get("company") or ""),
                             url, category, contract, salary, hourly,
                             str(job.get("candidate_required_location") or job.get("location") or ""),
                             score, 1 if verified_pay else 0, now))
                        counts[source] += 1
                    target.execute("INSERT INTO paid_work_source_fetches(source,fetched_at) VALUES(?,?) ON CONFLICT(source) DO UPDATE SET fetched_at=excluded.fetched_at", (source, now))
                    target.commit()
                except Exception as exc:
                    errors.append(f"{source}: {str(exc)[:180]}")
                    logger.warning("PaidWorkScout %s fetch failed: %s", source, exc)
            rows = [dict(r) for r in target.execute(
                "SELECT * FROM paid_work_opportunities WHERE status='new' ORDER BY score DESC, discovered_at DESC LIMIT 50"
            ).fetchall()]
            return {
                "new_or_updated": counts,
                "matched": len(rows),
                "top_opportunities": rows[:20],
                "marketplace_searches": MARKETPLACE_SEARCHES,
                "errors": errors,
                "policy": "Solo incarichi singoli a prezzo fisso con deliverable delimitato. Etsy e Fiverr sono link di ricerca manuale: nessuna lettura automatica dei loro ordini, candidatura, messaggio, accettazione o spesa.",
            }
        finally:
            if own:
                target.close()

import hashlib
import logging
import xml.etree.ElementTree as ET
import re
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests

from .product_factory import create_product_draft
from .gemini_builder import GeminiProductBuilder

logger = logging.getLogger(__name__)


class MarketResearchAgent:
    """Ricerca quotidiana di modelli alternativi per generare entrate online."""

    ALGOLIA_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"
    DEVTO_API_URL = "https://dev.to/api/articles"
    DEVTO_TAGS = ("indiehackers", "saas", "buildinpublic", "sideproject", "entrepreneurship", "aitools")
    RSS_FEEDS = {"indie_hackers": "https://www.indiehackers.com/feed.xml"}
    RSS_FEEDS = {
        "lobsters": "https://lobste.rs/rss",
    }
    STACKEXCHANGE_URL = "https://api.stackexchange.com/2.3/search/advanced"
    STACKEXCHANGE_QUERIES = (
        "looking for software tool",
        "manual workflow spreadsheet",
        "alternative to SaaS",
        "automate repetitive task",
    )
    GITHUB_ISSUES_URL = "https://api.github.com/search/issues"
    GITHUB_ISSUE_QUERIES = (
        '"looking for" "tool" in:title,body',
        '"alternative to" in:title,body',
        '"feature request" SaaS in:title,body',
        '"manual" workflow automation in:title,body',
        '"spreadsheet" replace software in:title,body',
    )
    INTERVAL_MINUTES = 360  # 6 ore
    name = "market"
    interval_min = 1440  # ricerca strategica una volta al giorno

    MONETIZATION_QUERIES = [
        "MRR ARR revenue", "paying customers profitable", "first paying customer",
        "first dollar side project", "micro saas bootstrapped", "indie hacker revenue",
        "subscription business sales", "bootstrapped SaaS revenue", "digital product sales",
        "gumroad lemon squeezy stripe", "customers asking for tool",
        "manual process spreadsheet pain", "alternative to expensive software",
        "small business workflow automation", "launched paid product",
        "customers paying for service", "niche software underserved",
        "repetitive task automation", "creator selling templates",
        "business owners struggle with", "open source business model customers",
        "validated demand digital product", "waitlist preorders product",
        "browser extension users paying",
    ]
    REVENUE_SIGNALS: List[Tuple[str, re.Pattern[str]]] = [
        (
            "revenue_amount",
            re.compile(
                r"(?:\$\s?\d+(?:[.,]\d+)?\s?(?:k|m)?|€\s?\d+(?:[.,]\d+)?\s?(?:k|m)?)\s?"
                r"(?:/mo|/month|per month|mrr|arr|revenue|sales|profit)?",
                re.IGNORECASE,
            ),
        ),
        (
            "business_metrics",
            re.compile(
                r"\b(?:mrr|arr|revenue|profit|profitable|paying customers?|paid users?|subscribers?|bootstrapped)\b",
                re.IGNORECASE,
            ),
        ),
        (
            "earning_action",
            re.compile(
                r"\b(?:first \$|made \$|earned \$|sold \$|crossed \$|reached \$)\b",
                re.IGNORECASE,
            ),
        ),
        (
            "payment_platform",
            re.compile(
                r"\b(?:gumroad|lemon\s?squeezy|stripe|paddle|app\s?store|shopify)\b",
                re.IGNORECASE,
            ),
        ),
        (
            "problem_demand",
            re.compile(
                r"\b(?:pain point|manual process|spreadsheet|workaround|too expensive|"
                r"frustrat(?:ed|ing)|struggle with|time-consuming|repetitive task|"
                r"need a tool|looking for a tool|wish there was|missing feature|"
                r"underserved|customer demand|waitlist|preorders?)\b",
                re.IGNORECASE,
            ),
        ),
        (
            "product_launch",
            re.compile(
                r"\b(?:launched|launching|built|building|side project|micro.?saas|"
                r"browser extension|plugin|template|digital product|indie hacker|"
                r"productized|self.?serve|subscription)\b",
                re.IGNORECASE,
            ),
        )
    ]

    NOISE_SIGNALS: List[re.Pattern[str]] = [
        re.compile(r"(?:ask hn:|\b(?:looking for feedback|idea validation|what should i build|closed us|account closed|funds held)\b)", re.IGNORECASE),
        re.compile(r"\b(?:free and open source|open-source alternative|mit license|agpl)\b", re.IGNORECASE),
        re.compile(r"\b(?:layoffs?|shutdown|shutting down|postmortem)\b", re.IGNORECASE),
    ]

    NICHE_RULES: Dict[str, List[re.Pattern[str]]] = {
        "AI & Automations": [
            re.compile(r"\b(?:ai|llm|agent|agents|automation|workflow|rag|prompt|voice ai)\b", re.IGNORECASE)
        ],
        "Developer Tools & APIs": [
            re.compile(r"\b(?:api|sdk|cli|database|postgres|sqlite|git|devops|monitoring|auth)\b", re.IGNORECASE)
        ],
        "Creator & Digital Assets": [
            re.compile(r"\b(?:notion|template|ebook|course|gumroad|newsletter|creator)\b", re.IGNORECASE)
        ],
        "FinTech, Billing & SaaS Ops": [
            re.compile(r"\b(?:invoice|billing|tax|accounting|crm|analytics|pricing|saas)\b", re.IGNORECASE)
        ],
        "E-Commerce & Retail": [
            re.compile(r"\b(?:shopify|ecommerce|e-commerce|store|dropship|inventory|checkout)\b", re.IGNORECASE)
        ],
        "Health, Fitness & Productivity": [
            re.compile(r"\b(?:habit|workout|fitness|health|sleep|calendar|focus|notes)\b", re.IGNORECASE)
        ],
    }

    def __init__(
        self,
        db_path: str = "app.db",
        min_points: int = 1,
        lookback_days: int = 45,
        results_per_query: int = 20,
        timeout: int = 15,
        db_timeout: float = 30.0,
        request_delay_sec: float = 0.35,
        product_output_dir: str = "products/drafts",
    ) -> None:
        self.db_path = db_path
        self.min_points = min_points
        self.lookback_days = lookback_days
        self.results_per_query = results_per_query
        self.timeout = timeout
        self.db_timeout = db_timeout
        self.request_delay_sec = max(0.0, request_delay_sec)
        self.product_output_dir = product_output_dir
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": "MarketResearchAgent/1.1"})
        if self.db_path:
            self._ensure_table()

    def _get_conn(self) -> sqlite3.Connection:
        if not self.db_path:
            raise RuntimeError("MarketResearchAgent richiede la connessione APS condivisa")
        conn = sqlite3.connect(self.db_path, timeout=self.db_timeout)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 30000;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def _ensure_table(self, conn: Optional[sqlite3.Connection] = None) -> None:
        """Prepara lo schema anche quando l'orchestratore passa la connessione condivisa."""
        own_conn = conn is None
        target = self._get_conn() if own_conn else conn
        try:
            target.execute(
                """
                CREATE TABLE IF NOT EXISTS opportunities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    external_id TEXT UNIQUE,
                    title TEXT NOT NULL,
                    url TEXT,
                    source TEXT DEFAULT 'hacker_news',
                    niche TEXT DEFAULT 'General',
                    monetization_signal TEXT DEFAULT '',
                    monetization_score INTEGER DEFAULT 0,
                    points INTEGER DEFAULT 0,
                    num_comments INTEGER DEFAULT 0,
                    created_at INTEGER DEFAULT 0,
                    discovered_at INTEGER DEFAULT 0
                )
                """
            )
            existing_cols = {
                row["name"] for row in target.execute("PRAGMA table_info(opportunities)").fetchall()
            }
            extra_columns = {
                "external_id": "TEXT",
                "source": "TEXT DEFAULT 'hacker_news'",
                "niche": "TEXT DEFAULT 'General'",
                "monetization_signal": "TEXT DEFAULT ''",
                "monetization_score": "INTEGER DEFAULT 0",
                "points": "INTEGER DEFAULT 0",
                "num_comments": "INTEGER DEFAULT 0",
                "created_at": "INTEGER DEFAULT 0",
                "discovered_at": "INTEGER DEFAULT 0",
                "evidence_level": "TEXT DEFAULT 'exploration_signal'",
            }
            for col_name, col_def in extra_columns.items():
                if col_name not in existing_cols:
                    target.execute(f"ALTER TABLE opportunities ADD COLUMN {col_name} {col_def}")
            target.execute(
                "CREATE INDEX IF NOT EXISTS idx_opportunities_score ON opportunities(monetization_score DESC)"
            )
            target.commit()
        finally:
            if own_conn:
                target.close()

    def _fetch_hits(self, query: str, min_timestamp: int) -> List[Dict[str, Any]]:
        params = {
            "query": query,
            "tags": "story",
            "numericFilters": f"created_at_i>{min_timestamp},points>{self.min_points}",
            "hitsPerPage": self.results_per_query,
        }
        try:
            resp = self._session.get(self.ALGOLIA_SEARCH_URL, params=params, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            hits = data.get("hits")
            return hits if isinstance(hits, list) else []
        except Exception as exc:
            logger.warning("Errore durante la query Algolia '%s': %s", query, exc)
            return []


    def _fetch_devto_articles(self) -> List[Dict[str, Any]]:
        """Fetch public build-in-public and SaaS articles from DEV.to."""
        items: List[Dict[str, Any]] = []
        for tag in self.DEVTO_TAGS:
            try:
                response = self._session.get(self.DEVTO_API_URL,
                    params={"tag": tag, "per_page": 30, "top": 30}, timeout=self.timeout)
                response.raise_for_status()
                payload = response.json()
                if isinstance(payload, list):
                    for article in payload:
                        if isinstance(article, dict):
                            article["_market_source"] = "devto"
                            items.append(article)
            except Exception as exc:
                logger.warning("Fonte DEV.to non disponibile (tag=%s): %s", tag, exc)
        return items

    def _fetch_github_issues(self) -> List[Dict[str, Any]]:
        """Search public GitHub issues for recurring product gaps and workflow pain."""
        items: List[Dict[str, Any]] = []
        for query in self.GITHUB_ISSUE_QUERIES:
            try:
                response = self._session.get(
                    self.GITHUB_ISSUES_URL,
                    params={"q": f"{query} is:issue is:open", "sort": "created", "order": "desc", "per_page": 30},
                    headers={"Accept": "application/vnd.github+json"},
                    timeout=self.timeout,
                )
                response.raise_for_status()
                payload = response.json()
                for issue in payload.get("items", []) if isinstance(payload, dict) else []:
                    if not isinstance(issue, dict):
                        continue
                    items.append({
                        "title": issue.get("title", ""),
                        "url": issue.get("html_url", ""),
                        "description": issue.get("body", "") or "",
                        "created_at": issue.get("created_at", ""),
                        "comments_count": issue.get("comments", 0),
                        "_market_source": "github_issues",
                    })
            except Exception as exc:
                logger.warning("Fonte GitHub Issues non disponibile (query=%s): %s", query, exc)
        return items

    def _fetch_stackexchange_questions(self) -> List[Dict[str, Any]]:
        """Search public Stack Exchange questions for recurring workflow pain."""
        items: List[Dict[str, Any]] = []
        for query in self.STACKEXCHANGE_QUERIES:
            try:
                response = self._session.get(
                    self.STACKEXCHANGE_URL,
                    params={"site": "stackoverflow", "q": query, "pagesize": 30,
                            "order": "desc", "sort": "creation", "filter": "withbody"},
                    timeout=self.timeout,
                )
                response.raise_for_status()
                payload = response.json()
                for question in payload.get("items", []) if isinstance(payload, dict) else []:
                    if not isinstance(question, dict):
                        continue
                    items.append({
                        "title": question.get("title", ""),
                        "url": question.get("link", ""),
                        "description": re.sub(r"<[^>]+>", " ", question.get("body", "") or ""),
                        "created_at": question.get("creation_date", 0),
                        "comments_count": question.get("answer_count", 0),
                        "_market_source": "stackoverflow",
                    })
            except Exception as exc:
                logger.warning("Fonte Stack Exchange non disponibile (query=%s): %s", query, exc)
        return items

    def _fetch_rss_items(self) -> List[Dict[str, Any]]:
        """Read public RSS/Atom feeds without credentials or page scraping."""
        items: List[Dict[str, Any]] = []
        feeds = self.RSS_FEEDS
        for source, feed_url in feeds.items():
            try:
                response = self._session.get(feed_url, timeout=self.timeout)
                response.raise_for_status()
                root = ET.fromstring(response.text)
                entries = root.findall(".//item") + root.findall(".//{*}entry")
                for entry in entries:
                    title = entry.findtext("title") or ""
                    link = entry.findtext("link") or ""
                    if not link:
                        node = entry.find("link")
                        if node is not None:
                            link = node.attrib.get("href", "")
                    description = entry.findtext("description") or entry.findtext("{*}summary") or ""
                    published = entry.findtext("pubDate") or entry.findtext("{*}published") or ""
                    items.append({"title": title, "url": link,
                        "description": re.sub(r"<[^>]+>", " ", description),
                        "published_at": published, "_market_source": source})
            except Exception as exc:
                logger.warning("Feed RSS non disponibile (%s): %s", source, exc)
        return items

    @staticmethod
    def _stable_external_id(source: str, url: str, title: str) -> str:
        digest = hashlib.sha1((url or title).encode("utf-8")).hexdigest()[:20]
        return f"{source}_{digest}"

    def _candidate_from_external(self, item: Dict[str, Any], source: str, now_ts: int) -> Optional[Dict[str, Any]]:
        title = re.sub(r"\s+", " ", str(item.get("title") or "").strip())
        url = str(item.get("url") or item.get("canonical_url") or "").strip()
        body = re.sub(r"\\s+", " ", str(item.get("description") or item.get("body_markdown") or "").strip())
        if not title or not url.startswith(("http://", "https://")):
            return None
        points = max(0, int(item.get("positive_reactions_count") or item.get("points") or 0))
        comments = max(0, int(item.get("comments_count") or item.get("num_comments") or 0))
        evaluation = self._evaluate_monetization(title, url, points, comments, body)
        if not evaluation:
            return None
        created_at = now_ts
        published = item.get("published_at") or item.get("created_at")
        if published:
            try:
                from datetime import datetime
                created_at = int(datetime.fromisoformat(str(published).replace("Z", "+00:00")).timestamp())
            except (TypeError, ValueError):
                pass
        return {"external_id": self._stable_external_id(source, url, title),
            "title": title, "url": url, "source": source, "niche": evaluation["niche"],
            "monetization_signal": evaluation["monetization_signal"],
            "monetization_score": evaluation["monetization_score"],
            "evidence_level": evaluation["evidence_level"], "points": points,
            "num_comments": comments, "created_at": created_at, "discovered_at": now_ts}

    def _detect_niche(self, title: str, url: str) -> str:
        text = f"{title} {url}".strip()
        best_niche = "General"
        best_matches = 0

        for niche, patterns in self.NICHE_RULES.items():
            matches = sum(len(pat.findall(text)) for pat in patterns)
            if matches > best_matches:
                best_matches = matches
                best_niche = niche

        if best_niche == "General" and url:
            domain = urlparse(url).netloc.lower()
            if domain:
                best_niche = f"Web ({domain.removeprefix('www.')})"

        return best_niche

    def _evaluate_monetization(self, title: str, url: str, points: int, comments: int, body: str = "") -> Optional[Dict[str, Any]]:
        text = f"{title} {url} {body}".strip()

        if any(pat.search(text) for pat in self.NOISE_SIGNALS):
            return None

        matched_signals: List[str] = []
        matched_categories = set()
        distinct_categories = 0

        for category, pattern in self.REVENUE_SIGNALS:
            found = pattern.findall(text)
            category_hits = 0
            for item in found:
                cleaned = re.sub(r"\s+", " ", str(item).strip())
                if cleaned and cleaned.lower() not in {s.lower() for s in matched_signals}:
                    matched_signals.append(cleaned)
                    category_hits += 1
            if category_hits > 0:
                matched_categories.add(category)
                distinct_categories += 1

        # Un importo o un payment provider da soli non sono prova di ricavi.
        # Accettiamo anche domanda/problemi concreti, distinguendoli dai ricavi.
        revenue_evidence = bool({"business_metrics", "earning_action"} & matched_categories)
        demand_evidence = (
            "problem_demand" in matched_categories
            and (
                "product_launch" in matched_categories
                or "payment_platform" in matched_categories
                or "business_metrics" in matched_categories
            )
        )
        exploration_evidence = bool({"problem_demand", "product_launch", "payment_platform"} & matched_categories)
        if not matched_signals or not (revenue_evidence or demand_evidence or exploration_evidence):
            return None

        evidence_level = (
            "revenue_signal" if revenue_evidence
            else "demand_signal" if demand_evidence
            else "exploration_signal"
        )
        score = min(
            100,
            (35 if revenue_evidence else 22 if demand_evidence else 8)
            + distinct_categories * 12
            + min(len(matched_signals) - 1, 3) * 5
            + min(points, 120) // 6
            + min(comments, 120) // 8,
        )
        niche = self._detect_niche(title, url)

        return {
            "niche": niche,
            "monetization_signal": ", ".join(matched_signals[:6]),
            "monetization_score": score,
            "evidence_level": evidence_level,
        }

    def run(self, conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
        """Collect monetization signals and persist them in the shared APS DB."""
        self._ensure_table(conn)
        now_ts = int(time.time())
        min_ts = now_ts - (self.lookback_days * 86400)
        seen_ids = set()
        candidates: List[Dict[str, Any]] = []

        for idx, query in enumerate(self.MONETIZATION_QUERIES):
            hits = self._fetch_hits(query, min_ts)
            if idx < len(self.MONETIZATION_QUERIES) - 1 and self.request_delay_sec > 0:
                time.sleep(self.request_delay_sec)
            for hit in hits:
                if not isinstance(hit, dict):
                    continue
                object_id = str(hit.get("objectID") or "").strip()
                title = re.sub(r"\s+", " ", str(hit.get("title") or "").strip())
                if not object_id or not title or object_id in seen_ids:
                    continue
                seen_ids.add(object_id)
                raw_url = str(hit.get("url") or "").strip()
                url = raw_url if raw_url.startswith(("http://", "https://")) else f"https://news.ycombinator.com/item?id={object_id}"
                points = max(0, int(hit.get("points") or 0))
                comments = max(0, int(hit.get("num_comments") or 0))
                created_at = int(hit.get("created_at_i") or now_ts)
                body = re.sub(r"\s+", " ", str(hit.get("story_text") or hit.get("description") or "").strip())
                evaluation = self._evaluate_monetization(title, url, points, comments, body)
                if not evaluation:
                    continue
                candidates.append({
                    "external_id": f"hn_{object_id}", "title": title, "url": url,
                    "source": "hacker_news", "niche": evaluation["niche"],
                    "monetization_signal": evaluation["monetization_signal"],
                    "monetization_score": evaluation["monetization_score"],
                    "evidence_level": evaluation["evidence_level"],
                    "points": points, "num_comments": comments,
                    "created_at": created_at, "discovered_at": now_ts,
                })

        # Fonti aggiuntive: DEV.to e Indie Hackers; i livelli di evidenza restano distinti.
        for external_item in self._fetch_devto_articles() + self._fetch_rss_items():
            source = str(external_item.get("_market_source") or "external")
            candidate = self._candidate_from_external(external_item, source, now_ts)
            if candidate and candidate["external_id"] not in seen_ids:
                seen_ids.add(candidate["external_id"])
                candidates.append(candidate)

        candidates.sort(key=lambda x: (
            {"revenue_signal": 0, "demand_signal": 1, "exploration_signal": 2}.get(x["evidence_level"], 3),
            -x["monetization_score"], -x["points"]
        ))
        own_conn = conn is None
        target = self._get_conn() if own_conn else conn
        try:
            # Re-score previously stored HN items so obsolete false positives disappear.
            existing = target.execute(
                "SELECT id, title, url, points, num_comments FROM opportunities WHERE source IN ('hacker_news','hackernews')"
            ).fetchall()
            for row in existing:
                if not self._evaluate_monetization(
                    row["title"] or "", row["url"] or "", int(row["points"] or 0),
                    int(row["num_comments"] or 0)
                ):
                    target.execute("DELETE FROM opportunities WHERE id=?", (row["id"],))
            new_count = 0
            for item in candidates:
                cursor = target.execute(
                    """INSERT OR IGNORE INTO opportunities (
                        external_id, title, url, source, niche, monetization_signal,
                        monetization_score, points, num_comments, created_at, discovered_at, evidence_level
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (item["external_id"], item["title"], item["url"], item["source"],
                     item["niche"], item["monetization_signal"], item["monetization_score"],
                     item["points"], item["num_comments"], item["created_at"], item["discovered_at"],
                     item["evidence_level"]),
                )
                if cursor.rowcount and cursor.rowcount > 0:
                    new_count += 1
            target.commit()
        finally:
            if own_conn:
                target.close()

        # Una sola chiamata AI al giorno, sul miglior segnale: niente chiamate per ogni risultato.
        product_drafts = []
        if candidates:
            builder = GeminiProductBuilder()
            try:
                if builder.enabled:
                    product_drafts.append(builder.build(candidates[0], self.product_output_dir))
                else:
                    product_drafts.append(create_product_draft(candidates[0], self.product_output_dir))
            except Exception as exc:
                logger.warning("AI Builder non disponibile; nessuna bozza AI creata: %s", exc)
        product_draft = product_drafts[0] if product_drafts else None
        revenue_count = sum(1 for item in candidates if item.get("evidence_level") == "revenue_signal")
        demand_count = sum(1 for item in candidates if item.get("evidence_level") == "demand_signal")
        exploration_count = sum(1 for item in candidates if item.get("evidence_level") == "exploration_signal")
        source_counts = {}
        for item in candidates:
            source_counts[item["source"]] = source_counts.get(item["source"], 0) + 1
        logger.info(
            "MarketResearchAgent: %d nuove opportunità su %d segnali validi "
            "(%d ricavi, %d domanda, %d esplorativi); fonti=%s; %d bozze prodotto",
            new_count, len(candidates), revenue_count, demand_count, exploration_count,
            source_counts, len(product_drafts)
        )
        if conn is not None:
            try:
                from ..core import db
                db.log(conn, self.name, "info",
                       f"Ricerca completata: {len(candidates)} segnali validi "
                       f"({revenue_count} ricavi, {demand_count} domanda, "
                       f"{exploration_count} esplorativi), fonti={source_counts}, {new_count} nuovi")
            except Exception:
                pass
        return {
            "new": new_count,
            "matched": len(candidates),
            "evidence_counts": {"revenue": revenue_count, "demand": demand_count, "exploration": exploration_count},
            "source_counts": source_counts,
            "top_opportunities": [
                {"title": c["title"], "url": c["url"], "source": c["source"],
                 "score": c["monetization_score"], "evidence_level": c["evidence_level"]}
                for c in candidates[:10]
            ],
            "top_niches": [c["niche"] for c in candidates[:5]],
            "product_draft": product_draft,
            "product_drafts": product_drafts,
            "research_focus": ["prodotti digitali", "affiliazioni", "newsletter e membership", "micro-SaaS e strumenti online", "contenuti monetizzabili", "licenze e asset digitali", "lead generation", "servizi automatizzabili", "nicchie emergenti"],
            "cadence": "daily",
        }

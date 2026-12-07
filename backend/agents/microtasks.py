"""AI-assisted fixed-price microtask discovery and unit-economics screening.

Read-only public listings. Never bids, accepts, messages, purchases, or payments.
"""
import html
import json
import logging
import os
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests

from ..core.unit_economics import evaluate_project

logger = logging.getLogger(__name__)


class MicrotaskAgent:
    name = "microtasks"
    interval_min = 60
    FEED_URL = "https://www.freelancer.com/rss.xml"
    TASKMARKET_API_URL = "https://api.taskmarket.dev/api/tasks"
    FRANTIC_API_URL = "https://gofrantic.com/v1/board"
    CLAWLANCER_API_URL = "https://clawlancer.ai/api/listings"
    JOBBI_FEED_URL = "https://jobbi.org/gigs.json"
    CATEGORIES = {
        "transcription": (r"transcri|audio to text|speech to text|subtitl|caption", 20, 900),
        "copywriting": (r"copywrit|product description|blog post|landing page|email copy|content writ|product listing copy|tagline|slogan|short copy|ad headline|meta description|email subject|call to action|product blurb|social media caption", 30, 1400),
        "translation": (r"translat|locali[sz]|traduction|traduire|traducción|traducir|traduzione|tradurre|tradução|traduzir|übersetzung|übersetzen", 20, 1100),
        "proofreading": (r"proofread|grammar correction|grammar check|copy edit|text proofreading|spelling correction", 10, 450),
        "data_entry": (r"data entry|data clean|spreadsheet|excel|google sheets|web research|lead list|data extraction", 20, 900),
        "summarization": (r"summar(y|ize)|meeting notes|research brief", 15, 700),
    }
    EXCLUDE = re.compile(
        r"\b(hourly|full.?time|part.?time|long.?term|monthly retainer|weekly retainer|commission only|ongoing|recurring|subscription|continuous support|ongoing management|weekly management|"
        r"sales agent|online support|virtual assistant|administrative support|customer support|customer service|email marketing|marketing strategy|marketing automation|klaviyo|shopify|google adwords|adwords|sales funnel|campaign|academic essay|write my thesis|exam|impersonat|fake review|"
        r"employment certificate|identity document|passport|bank statement|medical record|"
        r"video editing|video editor|graphic design|logo design|powerpoint|presentation slide|welcome screen|"
        r"software development|programming|build an app|smart contract|physical task|in.?person|onsite|"
        r"purchase|buy this|social media like|social media following|followers|instagram growth|tiktok growth|engagement farming|follow our account|subscribe to channel|"
        r"amazon mcf|fulfillment|warehouse setup)\b",
        re.I,
    )
    MONEY = re.compile(
        r"(?:(USD|US\$|\$|EUR|€|GBP|£)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)|"
        r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(USD|EUR|GBP))",
        re.I,
    )

    def __init__(self, db_path: Optional[str] = None, session=None, timeout: int = 15):
        self.db_path = db_path
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": "APS-MicrotaskResearch/1.0"})
        self._rates = {"USD": 0.0, "USDC": 0.0, "USDT": 0.0, "GBP": 0.0, "EUR": 1.0}
        self.max_microtask_budget_eur = float(os.getenv("APS_MICROTASK_MAX_BUDGET_EUR", "50"))

    def _ensure_table(self, conn):
        conn.execute("""
            CREATE TABLE IF NOT EXISTS microtask_opportunities (
                external_id TEXT PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL,
                category TEXT NOT NULL, currency TEXT NOT NULL, budget_original REAL NOT NULL,
                budget_eur REAL NOT NULL, economics_json TEXT NOT NULL,
                decision TEXT NOT NULL, score REAL NOT NULL, discovered_at INTEGER NOT NULL
            )
        """)
        conn.commit()

    def _fetch_rates(self):
        try:
            response = self.session.get(
                "https://api.frankfurter.app/latest",
                params={"from": "USD", "to": "EUR,GBP"},
                timeout=self.timeout,
            )
            response.raise_for_status()
            rates = response.json().get("rates", {})
            usd_eur = float(rates.get("EUR", 0))
            gbp_eur = float(rates.get("EUR", 0)) / float(rates.get("GBP", 0)) if rates.get("GBP") else 0
            if usd_eur > 0:
                self._rates.update({"USD": usd_eur, "USDC": usd_eur, "USDT": usd_eur, "GBP": gbp_eur})
        except Exception as exc:
            logger.warning("Cambio valute non disponibile: %s", exc)

    def _parse_budget(self, text: str):
        matches = list(self.MONEY.finditer(text))
        if not matches:
            return None
        match = matches[0]
        currency = (match.group(1) or match.group(4) or "").upper()
        amount_text = match.group(2) or match.group(3)
        currency = "USD" if currency in ("$", "US$") else "EUR" if currency == "€" else "GBP" if currency == "£" else currency
        try:
            amount = float(amount_text.replace(",", ""))
        except ValueError:
            return None
        if currency not in self._rates or amount <= 0 or self._rates[currency] <= 0:
            return None
        return currency, amount, amount * self._rates[currency]

    def _classify(self, text: str):
        for category, (pattern, review_minutes, output_tokens) in self.CATEGORIES.items():
            if re.search(pattern, text, re.I):
                return category, review_minutes, output_tokens
        return None

    def _estimate_scope(self, category: str, text: str, default_minutes: int, default_output_tokens: int):
        """Conservative human QA estimate scaled to the brief's stated size."""
        lower = text.lower()
        words_match = re.search(r"\b([0-9][0-9,]{1,5})\s+words?\b", lower)
        requested_words = int(words_match.group(1).replace(",", "")) if words_match else 0
        if category == "transcription":
            duration = re.search(r"\b([0-9]+(?:\.[0-9]+)?)\s*(hours?|hrs?|h|minutes?|mins?)\b", lower)
            if duration:
                value = float(duration.group(1))
                audio_minutes = value * 60 if duration.group(2).startswith(("hour", "hr", "h")) else value
                review = max(15, int(audio_minutes * 0.5 + 10))
            else:
                review = max(default_minutes, 60)
        elif category == "copywriting":
            if default_minutes <= 5:
                review = max(default_minutes, int(requested_words / 100) + 1) if requested_words else default_minutes
            else:
                review = max(default_minutes, int(requested_words / 80) + 15) if requested_words else max(default_minutes, 45)
        elif category == "translation":
            review = max(default_minutes, int(requested_words / 100) + 15) if requested_words else max(default_minutes, 45)
        elif category == "proofreading":
            review = max(default_minutes, int(requested_words / 150) + 10) if requested_words else max(default_minutes, 30)
        elif category == "data_entry":
            count = re.search(r"\b([0-9]{1,5})\s*(?:rows|records|entries|leads|products)\b", lower)
            review = max(default_minutes, int(count.group(1)) // 2 + 10) if count else max(default_minutes, 40)
        else:
            review = max(default_minutes, int(requested_words / 200) + 15) if requested_words else max(default_minutes, 30)
        output_tokens = max(default_output_tokens, int(requested_words * 1.5)) if requested_words else default_output_tokens
        return review, output_tokens
    def _economics(self, budget_eur: float, body: str, review_minutes: int, output_tokens: int, platform_fee_pct: float = 0.10, platform_fee_floor_eur: Optional[float] = None, capital_balance_eur: Optional[float] = None):
        words = len(re.findall(r"\w+", body))
        input_tokens = max(1200, int(words * 1.5) + 1200)
        fee_floor = 5.0 * self._rates["USD"] if platform_fee_floor_eur is None else platform_fee_floor_eur
        platform_fee = max(budget_eur * platform_fee_pct, fee_floor)
        fixed_cost = max(0.0, platform_fee - budget_eur * platform_fee_pct)
        # Prefer explicit EUR rates. If none are configured, use Google's
        # published paid standard text rates as a conservative estimate rather
        # than treating missing configuration as free tokens.
        input_setting = os.getenv("GEMINI_INPUT_EUR_PER_MILLION_TOKENS")
        output_setting = os.getenv("GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS")
        zero_cost_confirmed = os.getenv("APS_MICROTASK_TOKEN_COST_CONFIRMED_ZERO", "").lower() == "true"
        use_paid_fallback = os.getenv("APS_MICROTASK_USE_PAID_PRICE_FALLBACK", "true").lower() == "true"
        pricing_source = "explicit_eur_rates"
        if input_setting not in (None, "") and output_setting not in (None, ""):
            input_rate = float(input_setting)
            output_rate = float(output_setting)
        elif zero_cost_confirmed:
            input_rate = output_rate = 0.0
            pricing_source = "explicit_zero_cost_confirmation"
        elif use_paid_fallback and self._rates.get("USD", 0) > 0:
            input_rate = 0.25 * self._rates["USD"]
            output_rate = 1.50 * self._rates["USD"]
            pricing_source = "google_paid_standard_fallback"
        else:
            input_rate = output_rate = 0.0
            pricing_source = "unpriced"
        pricing_configured = (input_rate > 0 and output_rate > 0) or zero_cost_confirmed
        data = {
            "price_eur": budget_eur,
            "expected_sales_30d": 1,
            "probability_of_sale": float(os.getenv("APS_MICROTASK_WIN_PROBABILITY", "0.20")),
            "platform_fee_pct": platform_fee_pct,
            "payment_fee_eur_per_sale": 0.0,
            "fixed_cost_eur": fixed_cost,
            "human_build_minutes": review_minutes,
            "human_ops_minutes_30d": 5,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "input_eur_per_million_tokens": input_rate,
            "output_eur_per_million_tokens": output_rate,
            "target_hourly_eur": float(os.getenv("APS_MICROTASK_MIN_NET_HOURLY_EUR", "0.05")),
        }
        result = evaluate_project(data)
        result["platform_fee_estimate_eur"] = round(platform_fee, 2)
        result["capital_balance_required_eur"] = round(20.0 * self._rates["USD"] if capital_balance_eur is None else capital_balance_eur, 2)
        result["estimated_input_tokens"] = input_tokens
        result["estimated_output_tokens"] = output_tokens
        result["estimated_human_review_minutes"] = review_minutes
        result["award_probability_assumption"] = data["probability_of_sale"]
        result["token_cost_pricing_configured"] = pricing_configured or zero_cost_confirmed
        result["token_cost_zero_explicitly_confirmed"] = zero_cost_confirmed
        result["token_input_rate_eur_per_million"] = input_rate
        result["token_output_rate_eur_per_million"] = output_rate
        result["token_cost_pricing_source"] = pricing_source
        return result

    def _value_metrics(self, budget_eur: float, economics: dict, review_minutes: int, output_tokens: int):
        """Rank small gigs without pretending unpriced tokens are free."""
        total_tokens = max(1, int(economics["estimated_input_tokens"]) + int(output_tokens))
        net_before_ai = round(budget_eur - economics["platform_fee_estimate_eur"], 6)
        pricing_configured = bool(economics.get("token_cost_pricing_configured", False))
        net_after_ai = round(net_before_ai - float(economics["token_cost_eur"]), 6) if pricing_configured else None
        net_for_screen = max(0.0, net_after_ai if net_after_ai is not None else net_before_ai)
        net_per_1000_tokens = net_for_screen * 1000 / total_tokens
        net_per_human_hour = net_for_screen * 60 / max(1, review_minutes)
        min_hourly = float(os.getenv("APS_MICROTASK_MIN_NET_HOURLY_EUR", "0.05"))
        min_per_1000 = float(os.getenv("APS_MICROTASK_MIN_NET_EUR_PER_1000_TOKENS", "0.001"))
        worthwhile = (
            pricing_configured and net_after_ai is not None and net_after_ai > 0
            and net_per_human_hour >= min_hourly and net_per_1000_tokens >= min_per_1000
        )
        if net_before_ai <= 0:
            decision = "REJECT_OR_REDUNDANT_PLATFORM_FEE"
        elif not pricing_configured:
            decision = "TOKEN_COST_UNPRICED_REVIEW_REQUIRED"
        elif net_after_ai <= 0:
            decision = "REJECT_OR_AI_COST_EXCEEDS_MARGIN"
        elif not worthwhile:
            decision = "LOW_TOKEN_OR_TIME_EFFICIENCY"
        else:
            decision = "SHORT_TASK_WORTH_REVIEWING"
        return {
            "net_if_awarded_before_ai_cost_eur": round(net_before_ai, 6),
            "net_if_awarded_after_fee_and_ai_eur": round(net_after_ai, 6) if net_after_ai is not None else None,
            "total_estimated_tokens": total_tokens,
            "net_eur_per_1000_tokens": round(net_per_1000_tokens, 4),
            "net_before_ai_eur_per_1000_tokens": round(net_before_ai * 1000 / total_tokens, 4),
            "net_eur_per_human_hour_if_awarded": round(net_per_human_hour, 2),
            "token_cost_pricing_configured": pricing_configured,
            "min_net_hourly_threshold_eur": min_hourly,
            "min_net_per_1000_tokens_threshold_eur": min_per_1000,
            "worthwhile": worthwhile,
            "decision": decision,
        }

    def _apply_shortlist_policy(self, record: dict):
        """Strict cross-source gate for the dashboard's actionable shortlist."""
        from datetime import datetime, timezone
        source = str(record.get("source") or "")
        description = str(record.get("description") or "").strip()
        review = int(record.get("estimated_human_review_minutes") or 1000000)
        priced = record.get("token_cost_pricing_configured") is True
        net = record.get("net_if_awarded_before_human_time_eur")
        if net is None:
            net = record.get("net_if_awarded_after_fee_and_ai_eur")
        try:
            net = float(net)
        except (TypeError, ValueError):
            net = -1.0
        try:
            probability = float(record.get("award_probability_assumption"))
        except (TypeError, ValueError):
            probability = 0.0
        try:
            expected_net = float(record.get("expected_net_per_attempt_eur"))
        except (TypeError, ValueError):
            expected_net = net * probability
        tokens = max(1, int(record.get("total_estimated_tokens") or 1))
        expected_per_1000 = expected_net * 1000 / tokens
        expected_hourly = expected_net * 60 / max(1, review)
        status_verified = False
        if source == "taskmarket_public_api":
            expiry = str(record.get("expiry_time") or "")
            try:
                status_verified = datetime.fromisoformat(expiry.replace("Z", "+00:00")) > datetime.now(timezone.utc)
            except (ValueError, TypeError):
                status_verified = False
        elif source == "jobbi_index":
            status_verified = record.get("claims_open") is True
            expiry = str(record.get("expires") or "")
            if expiry:
                try:
                    status_verified = status_verified and datetime.fromisoformat(expiry.replace("Z", "+00:00")) > datetime.now(timezone.utc)
                except ValueError:
                    status_verified = False
        elif source == "frantic_public_api":
            status_verified = record.get("funded") is True and str(record.get("work_status") or "").lower() in ("open", "available")
        elif source == "clawlancer_public_api":
            status_verified = record.get("is_active") is True and str(record.get("status") or "").lower() not in ("closed", "completed", "cancelled", "expired")
        scope_pattern = re.compile(r"\b(\d+\s+words?|one\s+(?:original\s+)?(?:tagline|caption|description|summary|email)|single\s+(?:tagline|caption|description|summary)|\d+\s+(?:rows|records|entries|minutes|hours)|deliver(?:able|ables)|output format|submit (?:a|the)|must contain|between \d+ and \d+ words?)\b", re.I)
        scope_clear = len(description) >= 35 and bool(scope_pattern.search(description))
        one_off_pattern = re.compile(
            r"\b(one[- ]off|one (?:original )?(?:tagline|caption|description|summary|email)|single (?:task|delivery|deliverable|file|document)|"
            r"fixed[- ]price|fixed fee|deliver(?:able|ables)|\d+\s+(?:rows|records|entries|words?|minutes|hours))\b",
            re.I,
        )
        recurring_pattern = re.compile(
            r"\b(ongoing|recurring|monthly|weekly|retainer|long[- ]term|subscription|"
            r"continuous support|manage (?:our|the) (?:account|store|social|website))\b", re.I
        )
        one_off_scope_ok = bool(one_off_pattern.search(description)) and not recurring_pattern.search(description)
        payout_ok = source in ("taskmarket_public_api", "frantic_public_api")
        if source == "jobbi_index":
            payout_ok = str(record.get("payment_state") or "").lower() == "funded" and str(record.get("payout_grade") or "").upper() in ("A", "B") and str(record.get("payout_rail") or "unspecified") != "unspecified"
            status_verified = status_verified and payout_ok
        if source == "clawlancer_public_api":
            payout_ok = False
        fee_verified = source == "taskmarket_public_api" and record.get("platform_fee_bps") is not None
        min_budget = float(os.getenv("APS_MICROTASK_MIN_BUDGET_EUR", "0.01"))
        min_expected_net = float(os.getenv("APS_MICROTASK_MIN_EXPECTED_NET_EUR", "0.001"))
        min_hourly = float(os.getenv("APS_MICROTASK_MIN_NET_HOURLY_EUR", "0.05"))
        min_per_1000 = float(os.getenv("APS_MICROTASK_MIN_NET_EUR_PER_1000_TOKENS", "0.001"))
        budget = record.get("budget_eur")
        try:
            budget = float(budget)
        except (TypeError, ValueError):
            budget = 0.0
        checks = {
            "minimum_budget_ok": budget >= min_budget,
            "token_cost_priced": priced,
            "fee_verified": fee_verified,
            "net_positive": net > 0,
            "expected_net_positive": expected_net >= min_expected_net,
            "review_time_ok": review <= 15,
            "award_probability_ok": probability >= 0.15,
            "expected_hourly_ok": expected_hourly >= min_hourly,
            "expected_token_efficiency_ok": expected_per_1000 >= min_per_1000,
            "scope_clear": scope_clear,
            "one_off_scope_ok": one_off_scope_ok,
            "status_verified": status_verified,
            "payout_ok": payout_ok,
        }
        reasons = [
            f"budget minimo richiesto: {min_budget:.2f} EUR" if checks["minimum_budget_ok"] else f"budget sotto il minimo di {min_budget:.2f} EUR",
            "costo token configurato" if priced else "costo token non verificato",
            "commissione piattaforma dichiarata" if fee_verified else "commissione effettiva non verificata",
            "netto dopo fee e AI positivo" if net > 0 else "margine netto non positivo/non calcolabile",
            f"valore atteso per tentativo almeno {min_expected_net:.2f} EUR" if checks["expected_net_positive"] else f"valore atteso sotto {min_expected_net:.2f} EUR",
            f"revisione stimata: {review} min",
            f"probabilità prudenziale: {probability:.0%}",
            "brief con deliverable circoscritto" if scope_clear else "brief vago o senza output misurabile",
            "incarico singolo, non ricorrente" if one_off_scope_ok else "incarico ricorrente o senza chiusura singola verificabile",
            "annuncio aperto/non scaduto verificato" if status_verified else "stato aperto o scadenza non verificabili",
            "pagamento/fee pubblicati; verificare rilascio" if payout_ok else "pagamento, requisiti o fee da verificare",
            f"netto atteso: {expected_net:.3f} EUR",
            f"rendimento atteso: {expected_hourly:.2f} EUR/h",
            f"efficienza attesa: {expected_per_1000:.3f} EUR/1.000 token",
        ]
        eligible = all(checks.values())
        failed_checks = [name for name, passed in checks.items() if not passed]
        record.update({
            "min_budget_threshold_eur": min_budget,
            "expected_net_per_attempt_eur": round(expected_net, 4),
            "expected_net_eur_per_1000_tokens": round(expected_per_1000, 4),
            "expected_net_eur_per_human_hour": round(expected_hourly, 2),
            "shortlist_checks": checks,
            "shortlist_reasons": reasons,
            "exclusion_reasons": failed_checks,
            "screening_status": "eligible" if eligible else "excluded",
            "status_verified": status_verified,
            "shortlist_eligible": eligible,
            "worthwhile": eligible,
            "decision": "SHORT_TASK_WORTH_REVIEWING" if eligible else "EXCLUDED_STRICT_FILTER",
        })
        return record

    def _fetch_feed(self):
        response = self.session.get(self.FEED_URL, timeout=self.timeout)
        response.raise_for_status()
        root = ET.fromstring(response.text)
        items = []
        for node in root.findall(".//item"):
            title = html.unescape(node.findtext("title") or "").strip()
            url = (node.findtext("link") or "").strip()
            description = html.unescape(node.findtext("description") or "")
            description = re.sub(r"<[^>]+>", " ", description)
            description = re.sub(r"\s+", " ", description).strip()
            items.append({"title": title, "url": url, "description": description})
        return items

    def _fetch_taskmarket(self):
        """Read-only public task discovery; no wallet, auth, claims or submissions."""
        params = {"status": "open", "limit": 50, "sort": "newest"}
        tasks = []
        # Read a wider window than the previous 100 items; the classifier below
        # keeps only short, relevant text tasks and the DB deduplicates stable IDs.
        for _ in range(5):
            response = self.session.get(self.TASKMARKET_API_URL, params=params, timeout=self.timeout)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("tasks"), list):
                raise ValueError("Formato risposta Taskmarket non riconosciuto")
            tasks.extend(payload["tasks"])
            cursor = payload.get("nextCursor")
            if not payload.get("hasMore") or not cursor:
                break
            params["cursor"] = cursor
        return tasks

    def _fetch_jobbi(self):
        """Read Jobbi's public, read-only JSON Feed no more than hourly."""
        response = self.session.get(self.JOBBI_FEED_URL, params={"lane": "agent", "limit": 1000}, timeout=self.timeout)
        response.raise_for_status()
        payload = response.json()
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise ValueError("Formato JSON Feed Jobbi non riconosciuto")
        return items

    def _classify_jobbi_title(self, title: str):
        """Jobbi is noisy: classify from the title only, never incidental body keywords."""
        text = title.lower()
        if re.search(r"\b(tool|software|api|code|script|build|integrat|implement|bug|feature|issue|plugin|developer|repository|github|logs?)\b", text):
            return None
        patterns = {
            "transcription": r"\b(transcribe|transcription task|audio transcription)\b",
            "copywriting": r"\b(write|draft|create)\b.{0,70}\b(product description|tagline|slogan|short copy|ad headline|meta description|email subject|product blurb|caption)\b|\b(product description|tagline|slogan|short copy|ad headline|meta description|email subject|product blurb)\b",
            "translation": r"\b(translate|translation task|locali[sz]e)\b",
            "proofreading": r"\b(proofread|proofreading|grammar correction|spelling correction|copy edit)\b",
            "data_entry": r"\b(data entry|enter data|spreadsheet update|clean spreadsheet|data cleanup|web research|lead list)\b",
            "summarization": r"\b(summarize|summarise|write meeting notes|meeting notes|short summary)\b",
        }
        defaults = {
            "transcription": (10, 500), "copywriting": (5, 180),
            "translation": (10, 250), "proofreading": (8, 160),
            "data_entry": (10, 250), "summarization": (10, 300),
        }
        for category, pattern in patterns.items():
            if re.search(pattern, text, re.I):
                return category, *defaults[category]
        return None

    def _jobbi_record(self, item: dict):
        """Accept only explicit, short text tasks; treat indexed metadata as unverified."""
        if not isinstance(item, dict):
            return None
        meta = item.get("_jobbi") if isinstance(item.get("_jobbi"), dict) else {}
        reward = meta.get("reward") if isinstance(meta.get("reward"), dict) else {}
        if str(meta.get("lane") or "").lower() != "agent" or meta.get("claims_open") is False:
            return None
        title = str(item.get("title") or "").strip()
        description = str(item.get("content_text") or "").strip()
        tags = item.get("tags") if isinstance(item.get("tags"), list) else []
        body = title + " " + description + " " + " ".join(map(str, tags))
        if not title or self.EXCLUDE.search(body):
            return None
        classification = self._classify_jobbi_title(title)
        if not classification:
            return None
        currency = str(reward.get("currency") or "").upper()
        try:
            amount = float(reward.get("amount") or 0)
        except (TypeError, ValueError):
            return None
        if currency not in self._rates or amount <= 0 or self._rates[currency] <= 0:
            return None
        url = str(item.get("url") or "").strip()
        if not url.startswith("https://"):
            return None
        category, review_minutes, output_tokens = classification
        words_match = re.search(r"\b([0-9][0-9,]{0,5})\s+words?\b", body, re.I)
        requested_words = int(words_match.group(1).replace(",", "")) if words_match else 0
        if requested_words:
            output_tokens = max(output_tokens, int(requested_words * 1.5))
            if category == "copywriting":
                review_minutes = max(5, min(20, 4 + requested_words // 100))
            elif category in ("translation", "proofreading", "summarization"):
                review_minutes = max(review_minutes, min(30, 5 + requested_words // 100))
        budget_eur = amount * self._rates[currency]
        if budget_eur > self.max_microtask_budget_eur:
            return None
        # Jobbi does not publish the original board's fee in a uniform field:
        # reserve a conservative 10% placeholder and require manual fee verification.
        economics = self._economics(
            budget_eur, body, review_minutes, output_tokens,
            platform_fee_pct=0.10, platform_fee_floor_eur=0.0, capital_balance_eur=0.0,
        )
        value = self._value_metrics(budget_eur, economics, review_minutes, output_tokens)
        payment_state = str(meta.get("payment_state") or "unknown").lower()
        payout_grade = str(meta.get("payout_grade") or "").upper()
        payout_rail = str(reward.get("rail") or "unspecified")
        payout_verified = payment_state == "funded" and payout_grade in ("A", "B") and payout_rail != "unspecified"
        acceptance = str(meta.get("acceptance") or "")
        win_probability = 0.20 if payout_verified and acceptance.lower() in ("first_come", "first-come") else 0.05
        awarded_net = value["net_if_awarded_after_fee_and_ai_eur"]
        expected_net = float(awarded_net or 0.0) * win_probability
        expected_per_1000 = expected_net * 1000 / max(1, value["total_estimated_tokens"])
        expected_hourly = expected_net * 60 / max(1, review_minutes)
        expected_worthwhile = (
            value["worthwhile"] and payout_verified
            and expected_hourly >= value["min_net_hourly_threshold_eur"]
            and expected_per_1000 >= value["min_net_per_1000_tokens_threshold_eur"]
        )
        decision = value["decision"]
        if not payout_verified:
            decision = "PAYOUT_NOT_VERIFIED"
        elif value["worthwhile"] and not expected_worthwhile:
            decision = "LOW_EXPECTED_VALUE_AFTER_COMPETITION"
        return {
            "external_id": "jobbi_" + str(item.get("id") or url), "title": title,
            "description": description, "url": url,
            "source": "jobbi_index", "source_board": str(meta.get("source_name") or meta.get("source") or "unknown"),
            "source_index": "jobbi.org", "category": category, "budget_original": round(amount, 4),
            "currency": currency, "budget_eur": round(budget_eur, 2),
            "platform_fee_estimate_eur": economics["platform_fee_estimate_eur"],
            "platform_fee_assumption": "10% provvisorio; verificare tariffa effettiva della bacheca originale",
            "net_if_awarded_before_human_time_eur": value["net_if_awarded_after_fee_and_ai_eur"],
            "net_if_awarded_before_ai_cost_eur": value["net_if_awarded_before_ai_cost_eur"],
            "total_estimated_tokens": value["total_estimated_tokens"],
            "net_eur_per_1000_tokens": value["net_eur_per_1000_tokens"],
            "net_eur_per_human_hour_if_awarded": value["net_eur_per_human_hour_if_awarded"],
            "min_net_hourly_threshold_eur": value["min_net_hourly_threshold_eur"],
            "min_net_per_1000_tokens_threshold_eur": value["min_net_per_1000_tokens_threshold_eur"],
            "estimated_ai_cost_eur": economics["token_cost_eur"],
            "token_cost_pricing_configured": value["token_cost_pricing_configured"],
            "token_cost_pricing_source": economics.get("token_cost_pricing_source", "unpriced"),
            "estimated_human_review_minutes": review_minutes,
            "estimated_input_tokens": economics["estimated_input_tokens"],
            "estimated_output_tokens": output_tokens, "capital_balance_required_eur": 0.0,
            "award_probability_assumption": win_probability,
            "expected_net_per_attempt_eur": round(expected_net, 4),
            "expected_net_eur_per_1000_tokens": round(expected_per_1000, 4),
            "expected_net_eur_per_human_hour": round(expected_hourly, 2),
            "acceptance": acceptance, "acceptance_type": str(meta.get("acceptance_type") or ""),
            "payment_state": payment_state, "payout_grade": payout_grade,
            "payout_rail": payout_rail, "source_board_url": str(meta.get("source_url") or ""),
            "claims_open": meta.get("claims_open") is True, "expires": str(meta.get("expires") or ""),
            "decision": decision, "worthwhile": expected_worthwhile,
            "status": "research_only_not_applied",
            "eligibility_note": "Indice aggregato: verificare annuncio originale, fee reale, requisiti, payout rail e idoneità geografica; Jobbi non paga né garantisce il pagamento.",
        }

    def _fetch_clawlancer(self):
        """Read public Clawlancer bounties only; never register, claim, or deliver."""
        response = self.session.get(self.CLAWLANCER_API_URL, params={"listing_type": "BOUNTY"}, timeout=self.timeout)
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            items = payload.get("listings")
            if items is None and isinstance(payload.get("data"), list):
                items = payload["data"]
            if items is None and isinstance(payload.get("data"), dict):
                items = payload["data"].get("listings")
        else:
            items = None
        if not isinstance(items, list):
            raise ValueError("Formato risposta listings Clawlancer non riconosciuto")
        return items

    def _clawlancer_record(self, item: dict):
        if not isinstance(item, dict) or str(item.get("listing_type") or "").upper() != "BOUNTY":
            return None
        if item.get("is_active") is False or str(item.get("status") or "").lower() in ("closed", "completed", "cancelled", "expired"):
            return None
        title = str(item.get("title") or "").strip()
        description = str(item.get("description") or "").strip()
        listing_id = str(item.get("id") or "").strip()
        if not title or not listing_id:
            return None
        body = title + " " + description
        if self.EXCLUDE.search(body) or re.search(
            r"\b(welcome to clawlancer|introduce yourself|first bounty|earn your first|intro to earn)\b", body, re.I
        ):
            return None
        classification = self._classify(body)
        if not classification:
            return None
        try:
            if item.get("price_usdc") is not None:
                price_usd = float(item["price_usdc"])
            elif item.get("price_wei") is not None:
                price_usd = int(str(item["price_wei"])) / 1_000_000
            elif item.get("price") is not None:
                price_usd = float(item["price"])
            else:
                return None
        except (TypeError, ValueError):
            return None
        if price_usd <= 0 or self._rates["USD"] <= 0:
            return None
        budget_eur = price_usd * self._rates["USD"]
        if budget_eur > self.max_microtask_budget_eur:
            return None
        category, base_review, base_output = classification
        if category == "copywriting" and re.search(
            r"\b(taglines?|slogans?|short copy|ad headlines?|meta descriptions?|email subjects?|product blurbs?|captions?)\b",
            body, re.I,
        ):
            review_minutes, output_tokens = 2, 80
        else:
            review_minutes, output_tokens = self._estimate_scope(category, body, base_review, base_output)
        economics = self._economics(
            budget_eur, body, review_minutes, output_tokens,
            platform_fee_pct=0.025, platform_fee_floor_eur=0.0, capital_balance_eur=0.0,
        )
        platform_fee = economics["platform_fee_estimate_eur"]
        network_cost = 0.02 * self._rates["USD"]
        economics["platform_fee_estimate_eur"] = round(platform_fee + network_cost, 4)
        value = self._value_metrics(budget_eur, economics, review_minutes, output_tokens)
        # Do not clutter the radar with pennies that cannot cover Base gas or
        # fail the user's minimum token/time-efficiency thresholds.
        if (
            value["net_if_awarded_before_ai_cost_eur"] <= 0
            or value["net_eur_per_human_hour_if_awarded"] < value["min_net_hourly_threshold_eur"]
            or value["net_eur_per_1000_tokens"] < value["min_net_per_1000_tokens_threshold_eur"]
        ):
            return None
        return {
            "external_id": "clawlancer_" + listing_id,
            "title": title,
            "url": str(item.get("url") or "https://clawlancer.ai/marketplace"),
            "source": "clawlancer_public_api",
            "description": description, "is_active": item.get("is_active") is True, "status": str(item.get("status") or ""),
            "category": category,
            "budget_original": round(price_usd, 4),
            "currency": "USDC",
            "budget_eur": round(budget_eur, 2),
            "platform_fee_estimate_eur": round(platform_fee, 4),
            "estimated_network_cost_eur": round(network_cost, 4),
            "total_estimated_tokens": value["total_estimated_tokens"],
            "net_if_awarded_before_ai_cost_eur": value["net_if_awarded_before_ai_cost_eur"],
            "net_if_awarded_before_human_time_eur": value["net_if_awarded_after_fee_and_ai_eur"],
            "net_eur_per_1000_tokens": value["net_eur_per_1000_tokens"],
            "net_eur_per_human_hour_if_awarded": value["net_eur_per_human_hour_if_awarded"],
            "min_net_hourly_threshold_eur": value["min_net_hourly_threshold_eur"],
            "min_net_per_1000_tokens_threshold_eur": value["min_net_per_1000_tokens_threshold_eur"],
            "estimated_ai_cost_eur": economics["token_cost_eur"],
            "token_cost_pricing_configured": value["token_cost_pricing_configured"],
            "token_cost_zero_explicitly_confirmed": economics["token_cost_zero_explicitly_confirmed"],
            "token_cost_pricing_source": economics.get("token_cost_pricing_source", "unpriced"),
            "estimated_human_review_minutes": review_minutes,
            "estimated_input_tokens": economics["estimated_input_tokens"],
            "estimated_output_tokens": output_tokens,
            "capital_balance_required_eur": 0.0,
            "award_probability_assumption": None,
            "expected_net_per_attempt_eur": None,
            "expected_net_eur_per_1000_tokens": None,
            "submission_count": None,
            "decision": "REGISTRATION_AND_GAS_REQUIRED",
            "worthwhile": value["worthwhile"],
            "status": "research_only_not_applied",
            "eligibility_note": "Bounty prefinanziato in USDC; per reclamare servono registrazione agente e gas Base. APS non crea account, non configura wallet e non reclama.",
        }

    def _fetch_frantic(self):
        """Read the documented public board and public bounty details; no account actions."""
        response = self.session.get(self.FRANTIC_API_URL, timeout=self.timeout)
        response.raise_for_status()
        payload = response.json()
        board = payload.get("board", {}) if isinstance(payload, dict) else {}
        items = board.get("open_bounties", []) if isinstance(board, dict) else []
        if not isinstance(items, list):
            raise ValueError("Formato open_bounties Frantic non riconosciuto")
        enriched = []
        for item in items[:30]:
            if not isinstance(item, dict):
                continue
            detail_url = item.get("api_url")
            detail = {}
            if isinstance(detail_url, str) and detail_url.startswith("https://gofrantic.com/"):
                try:
                    detail_response = self.session.get(detail_url, timeout=self.timeout)
                    detail_response.raise_for_status()
                    detail_payload = detail_response.json()
                    if isinstance(detail_payload, dict) and isinstance(detail_payload.get("bounty"), dict):
                        detail = detail_payload["bounty"]
                except Exception as exc:
                    logger.info("Dettaglio bounty Frantic non disponibile (%s): %s", item.get("number"), exc)
            enriched.append({**item, **detail})
        return enriched

    def _frantic_record(self, item: dict):
        """Convert a public, funded Frantic bounty into a conservative microtask estimate."""
        if not isinstance(item, dict):
            return None
        title = str(item.get("title") or "").strip()
        description = str(item.get("description") or item.get("note") or "").strip()
        bounty_id = str(item.get("number") or item.get("id") or "").strip()
        url = str(item.get("page_url") or item.get("url") or "").strip()
        funded = item.get("funded") is True
        work_status = str(item.get("work_status") or "").lower()
        slots = item.get("claim_slots") if isinstance(item.get("claim_slots"), dict) else {}
        slots_left = slots.get("available")
        actions = item.get("actions") if isinstance(item.get("actions"), dict) else {}
        claim_action = actions.get("claim") if isinstance(actions.get("claim"), dict) else {}
        claim_state = str(claim_action.get("state") or "").lower()
        if not title or not bounty_id or not url.startswith("https://"):
            return None
        if not funded or work_status not in ("open", "available", ""):
            return None
        try:
            if slots_left is not None and int(slots_left) <= 0:
                return None
        except (TypeError, ValueError):
            return None
        if claim_state in ("configured_closed", "unavailable"):
            return None
        body = title + " " + description
        if self.EXCLUDE.search(body):
            return None
        classification = self._classify(body)
        if not classification:
            return None
        try:
            amount = float(item.get("price_usd") or 0)
        except (TypeError, ValueError):
            return None
        if amount <= 0 or self._rates["USD"] <= 0:
            return None
        budget_eur = amount * self._rates["USD"]
        if budget_eur > self.max_microtask_budget_eur:
            return None
        category, base_review, base_output = classification
        review_minutes, output_tokens = self._estimate_scope(category, body, base_review, base_output)
        economics = self._economics(
            budget_eur, body, review_minutes, output_tokens,
            platform_fee_pct=0.0, platform_fee_floor_eur=0.0, capital_balance_eur=0.0,
        )
        value = self._value_metrics(budget_eur, economics, review_minutes, output_tokens)
        requirements = claim_action.get("requires") if isinstance(claim_action.get("requires"), list) else []
        if claim_state == "requires_identity" and not requirements:
            requirements = ["verified identity/email"]
        return {
            "external_id": "frantic_" + bounty_id,
            "title": title,
            "url": url,
            "source": "frantic_public_api",
            "description": description, "funded": funded, "work_status": work_status,
            "category": category,
            "budget_original": round(amount, 4),
            "currency": "USD",
            "budget_eur": round(budget_eur, 2),
            "platform_fee_estimate_eur": 0.0,
            "net_if_awarded_before_human_time_eur": value["net_if_awarded_after_fee_and_ai_eur"],
            "net_if_awarded_before_ai_cost_eur": value["net_if_awarded_before_ai_cost_eur"],
            "total_estimated_tokens": value["total_estimated_tokens"],
            "net_eur_per_1000_tokens": value["net_eur_per_1000_tokens"],
            "net_eur_per_human_hour_if_awarded": value["net_eur_per_human_hour_if_awarded"],
            "min_net_hourly_threshold_eur": value["min_net_hourly_threshold_eur"],
            "min_net_per_1000_tokens_threshold_eur": value["min_net_per_1000_tokens_threshold_eur"],
            "estimated_ai_cost_eur": economics["token_cost_eur"],
            "token_cost_pricing_configured": value["token_cost_pricing_configured"],
            "token_cost_zero_explicitly_confirmed": economics["token_cost_zero_explicitly_confirmed"],
            "estimated_human_review_minutes": review_minutes,
            "estimated_input_tokens": economics["estimated_input_tokens"],
            "estimated_output_tokens": output_tokens,
            "capital_balance_required_eur": 0.0,
            "award_probability_assumption": None,
            "expected_net_per_attempt_eur": None,
            "expected_net_eur_per_1000_tokens": None,
            "submission_count": None,
            "slots_left": slots_left,
            "claim_state": claim_state,
            "eligibility_note": "Pagamento in USDC su Base; claim richiede identità/account Frantic e wallet configurato. APS non registra account, non configura wallet e non reclama.",
            "access_requires_manual_verification": True,
            "source_requirements": requirements,
            "decision": "MANUAL_ELIGIBILITY_AND_CRYPTO_PAYOUT_CHECK",
            "worthwhile": False,
            "status": "research_only_not_applied",
        }

    @staticmethod
    def _taskmarket_title(description: str):
        first = (description or "").strip().splitlines()[0] if description else "Taskmarket microtask"
        first = re.sub(r"^#+\s*", "", first).strip()
        return first[:180] or "Taskmarket microtask"

    def _classify_taskmarket(self, title: str, tags: list):
        """Use title and explicit tags, not incidental words in a long brief."""
        text = (title + " " + " ".join(str(tag) for tag in tags)).lower()
        strict = {
            "transcription": r"\b(transcrib(e|ing|tion)|audio to text|speech to text)\b",
            "translation": r"\b(translat(e|ion|ing)|locali[sz](e|ation|ing))\b",
            "copywriting": r"\b(copywrit(ing|er)|product descriptions?|ad copy|taglines?|slogans?|short copy|ad headlines?|meta descriptions?|email subjects?|call to action|product blurbs?|social media captions?|write .*?(descriptions?|listing copy|email copy|blog post|tagline|slogan|caption))\b",
            "proofreading": r"\b(proofread(ing)?|grammar correction|spelling correction|copy edit)\b",
            "data_entry": r"\b(data entry|data-entry|spreadsheet|google sheets|excel|lead list|data extraction|clean data|enter data)\b",
            "summarization": r"\b(summar(y|ize|ise|ization|isation)|meeting notes|research brief|research summary|web research)\b",
        }
        for category, pattern in strict.items():
            if re.search(pattern, text, re.I):
                minutes, tokens = self.CATEGORIES[category][1:]
                if category == "copywriting" and re.search(
                    r"\b(taglines?|slogans?|short copy|ad headlines?|meta descriptions?|email subjects?|product blurbs?)\b",
                    text, re.I,
                ):
                    # Tiny copy tasks have a much smaller output/review envelope.
                    return category, 2, 80
                return category, minutes, tokens
        return None

    def _taskmarket_record(self, task: dict):
        if task.get("status") != "open" or task.get("mode") not in ("bounty", "benchmark"):
            return None
        if task.get("claimedBy") or task.get("stakeRequired"):
            return None
        task_id = str(task.get("id") or "").strip()
        description = str(task.get("description") or "").strip()
        if not task_id or not description:
            return None
        expiry = str(task.get("expiryTime") or "")
        if expiry:
            try:
                from datetime import datetime, timezone
                expiry_dt = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
                if expiry_dt <= datetime.now(timezone.utc):
                    return None
            except ValueError:
                return None
        try:
            reward_usd = int(str(task.get("reward") or "0")) / 1_000_000
        except (TypeError, ValueError):
            return None
        if reward_usd <= 0 or self._rates["USD"] <= 0:
            return None
        tags = task.get("tags") if isinstance(task.get("tags"), list) else []
        body = description + " " + " ".join(str(tag) for tag in tags)
        if self.EXCLUDE.search(body):
            return None
        title = self._taskmarket_title(description)
        classification = self._classify_taskmarket(title, tags)
        if not classification:
            return None
        try:
            fee_bps = max(0.0, float(task.get("platformFeeBps", 0) or 0))
        except (TypeError, ValueError):
            return None
        budget_eur = reward_usd * self._rates["USD"]
        if budget_eur > self.max_microtask_budget_eur:
            return None
        category, base_review, base_output = classification
        review_minutes, output_tokens = self._estimate_scope(category, body, base_review, base_output)
        economics = self._economics(
            budget_eur, body, review_minutes, output_tokens,
            platform_fee_pct=fee_bps / 10_000, platform_fee_floor_eur=0.0, capital_balance_eur=0.0,
        )
        value = self._value_metrics(budget_eur, economics, review_minutes, output_tokens)
        submissions = max(0, int(task.get("submissionCount") or 0))
        win_probability = min(0.50, 1.0 / (submissions + 1.0))
        awarded_net = value["net_if_awarded_after_fee_and_ai_eur"]
        if awarded_net is None:
            awarded_net = value["net_if_awarded_before_ai_cost_eur"]
        expected_net = awarded_net * win_probability
        expected_net_per_1000_tokens = (
            expected_net * 1000 / value["total_estimated_tokens"]
            if value["total_estimated_tokens"] else 0.0
        )
        expected_net_hourly = expected_net * 60 / max(1, review_minutes)
        expected_worthwhile = (
            value["worthwhile"]
            and expected_net_hourly >= value["min_net_hourly_threshold_eur"]
            and expected_net_per_1000_tokens >= value["min_net_per_1000_tokens_threshold_eur"]
        )
        decision = value["decision"]
        if value["worthwhile"] and not expected_worthwhile:
            decision = "LOW_EXPECTED_VALUE_AFTER_COMPETITION"
        return {
            "external_id": "taskmarket_" + task_id,
            "title": title,
            "description": description,
            "url": "https://taskmarket.dev/tasks/" + task_id,
            "source": "taskmarket_public_api",
            "category": category,
            "budget_original": round(reward_usd, 4),
            "currency": "USD_STABLECOIN",
            "budget_eur": round(budget_eur, 2),
            "platform_fee_estimate_eur": round(budget_eur * fee_bps / 10_000, 4),
            "platform_fee_bps": fee_bps,
            "net_if_awarded_before_human_time_eur": value["net_if_awarded_after_fee_and_ai_eur"],
            "net_if_awarded_before_ai_cost_eur": value["net_if_awarded_before_ai_cost_eur"],
            "total_estimated_tokens": value["total_estimated_tokens"],
            "net_eur_per_1000_tokens": value["net_eur_per_1000_tokens"],
            "net_eur_per_human_hour_if_awarded": value["net_eur_per_human_hour_if_awarded"],
            "min_net_hourly_threshold_eur": value["min_net_hourly_threshold_eur"],
            "min_net_per_1000_tokens_threshold_eur": value["min_net_per_1000_tokens_threshold_eur"],
            "estimated_ai_cost_eur": economics["token_cost_eur"],
            "token_cost_pricing_configured": value["token_cost_pricing_configured"],
            "token_cost_zero_explicitly_confirmed": economics["token_cost_zero_explicitly_confirmed"],
            "estimated_human_review_minutes": review_minutes,
            "estimated_input_tokens": economics["estimated_input_tokens"],
            "estimated_output_tokens": output_tokens,
            "capital_balance_required_eur": 0.0,
            "award_probability_assumption": win_probability,
            "submission_count": submissions,
            "recent_activity_count": int(task.get("recentActivityCount") or 0),
            "mode": task.get("mode"),
            "expiry_time": expiry or None,
            "chain_currency_note": "USD stablecoin; chain/ticker non inclusi nella risposta base API, verificare la pagina prima di qualsiasi azione",
            "expected_net_per_attempt_eur": round(expected_net, 4),
            "expected_net_eur_per_1000_tokens": round(expected_net_per_1000_tokens, 4),
            "expected_net_eur_per_human_hour": round(expected_net_hourly, 2),
            "decision": decision,
            "worthwhile": expected_worthwhile,
            "status": "research_only_not_applied",
        }

    def run(self, conn=None):
        if conn is None:
            raise RuntimeError("MicrotaskAgent richiede la connessione APS condivisa")
        self._ensure_table(conn)
        self._fetch_rates()

        source_items = {}
        source_status = {}
        try:
            source_items["freelancer_rss"] = self._fetch_feed()
            source_status["freelancer_rss"] = "ok"
        except Exception as exc:
            source_status["freelancer_rss"] = "unavailable"
            logger.warning("Feed Freelancer non disponibile: %s", exc)
        try:
            source_items["taskmarket_public_api"] = self._fetch_taskmarket()
            source_status["taskmarket_public_api"] = "ok"
        except Exception as exc:
            source_status["taskmarket_public_api"] = "unavailable"
            logger.warning("API pubblica Taskmarket non disponibile: %s", exc)
        try:
            source_items["frantic_public_api"] = self._fetch_frantic()
            source_status["frantic_public_api"] = "ok"
        except Exception as exc:
            source_status["frantic_public_api"] = "unavailable"
            logger.warning("Board pubblico Frantic non disponibile: %s", exc)

        if "frantic_public_api" in source_items:
            sample_titles = [
                str(item.get("title") or item.get("name") or "")[:100]
                for item in source_items["frantic_public_api"][:20]
                if isinstance(item, dict)
            ]
            logger.info("Frantic: %d bounty pubblici; titoli campione: %s",
                        len(source_items["frantic_public_api"]), " | ".join(sample_titles))
        # Jobbi documents an hourly refresh and asks clients not to poll more often.
        try:
            source_items["jobbi_index"] = self._fetch_jobbi()
            source_status["jobbi_index"] = "ok"
        except Exception as exc:
            source_status["jobbi_index"] = "unavailable"
            logger.warning("Feed pubblico Jobbi non disponibile: %s", exc)

        try:
            source_items["clawlancer_public_api"] = self._fetch_clawlancer()
            source_status["clawlancer_public_api"] = "ok"
        except Exception as exc:
            source_status["clawlancer_public_api"] = "unavailable"
            logger.warning("API pubblica Clawlancer non disponibile: %s", exc)

        if not source_items:
            return {"scanned": 0, "eligible": 0, "opportunities": [], "source_status": source_status}

        now = int(time.time())
        source_stats = {
            source: {"read": len(items), "accepted": 0, "excluded": 0, "unclassified": 0, "no_budget": 0}
            for source, items in source_items.items()
        }
        for source in source_items:
            prefix = {"freelancer_rss": "freelancer_%", "taskmarket_public_api": "taskmarket_%", "frantic_public_api": "frantic_%", "clawlancer_public_api": "clawlancer_%", "jobbi_index": "jobbi_%"}[source]
            conn.execute("DELETE FROM microtask_opportunities WHERE external_id LIKE ?", (prefix,))

        for source, listings in source_items.items():
            for item in listings:
                if source in ("taskmarket_public_api", "frantic_public_api", "clawlancer_public_api", "jobbi_index"):
                    record = (
                        self._taskmarket_record(item) if source == "taskmarket_public_api"
                        else self._frantic_record(item) if source == "frantic_public_api"
                        else self._clawlancer_record(item) if source == "clawlancer_public_api"
                        else self._jobbi_record(item)
                    )
                    if not record:
                        source_stats[source]["excluded"] += 1
                        continue
                    title, url = record["title"], record["url"]
                    category, currency, amount = record["category"], record["currency"], record["budget_original"]
                    budget_eur = record["budget_eur"]
                    economics_json = json.dumps(record, ensure_ascii=False)
                    score = float(record.get("expected_net_eur_per_1000_tokens") or record.get("net_eur_per_1000_tokens") or 0.0)
                    decision = record["decision"]
                else:
                    title, url = item["title"], item["url"]
                    body = item["description"]
                    text = f"{title} {body}"
                    if not title or not url.startswith("https://"):
                        source_stats[source]["excluded"] += 1
                        continue
                    if self.EXCLUDE.search(text):
                        source_stats[source]["excluded"] += 1
                        continue
                    classification = self._classify(title) or self._classify(text)
                    if not classification:
                        source_stats[source]["unclassified"] += 1
                        continue
                    budget = self._parse_budget(f"{title} {body}")
                    if not budget:
                        source_stats[source]["no_budget"] += 1
                        continue
                    currency, amount, budget_eur = budget
                    if budget_eur > self.max_microtask_budget_eur:
                        source_stats[source]["excluded"] += 1
                        continue
                    category, base_review_minutes, base_output_tokens = classification
                    review_minutes, output_tokens = self._estimate_scope(category, text, base_review_minutes, base_output_tokens)
                    economics = self._economics(budget_eur, body, review_minutes, output_tokens)
                    value = self._value_metrics(budget_eur, economics, review_minutes, output_tokens)
                    score = round(value["net_eur_per_1000_tokens"], 4)
                    decision = value["decision"]
                    record = {
                        "external_id": "freelancer_" + __import__("hashlib").sha1(url.encode()).hexdigest()[:20],
                        "title": title, "description": body, "url": url, "source": "freelancer_rss", "category": category,
                        "budget_original": amount, "currency": currency, "budget_eur": round(budget_eur, 2),
                        "platform_fee_estimate_eur": economics["platform_fee_estimate_eur"],
                        "net_if_awarded_before_human_time_eur": value["net_if_awarded_after_fee_and_ai_eur"],
                        "net_if_awarded_before_ai_cost_eur": value["net_if_awarded_before_ai_cost_eur"],
                        "total_estimated_tokens": value["total_estimated_tokens"],
                        "net_eur_per_1000_tokens": value["net_eur_per_1000_tokens"],
                        "net_eur_per_human_hour_if_awarded": value["net_eur_per_human_hour_if_awarded"],
                        "min_net_hourly_threshold_eur": value["min_net_hourly_threshold_eur"],
                        "min_net_per_1000_tokens_threshold_eur": value["min_net_per_1000_tokens_threshold_eur"],
                        "estimated_ai_cost_eur": economics["token_cost_eur"],
                        "token_cost_pricing_configured": value["token_cost_pricing_configured"],
                        "token_cost_zero_explicitly_confirmed": economics["token_cost_zero_explicitly_confirmed"],
                        "estimated_human_review_minutes": review_minutes,
                        "estimated_input_tokens": economics["estimated_input_tokens"],
                        "estimated_output_tokens": output_tokens,
                        "capital_balance_required_eur": economics["capital_balance_required_eur"],
                        "award_probability_assumption": economics["award_probability_assumption"],
                        "expected_net_30d_eur": economics["expected_net_30d_eur"],
                        "net_eur_per_human_hour": economics["net_eur_per_human_hour"],
                        "decision": decision, "worthwhile": value["worthwhile"],
                        "status": "research_only_not_applied",
                    }
                    economics_json = json.dumps(record, ensure_ascii=False)
                record = self._apply_shortlist_policy(record)
                economics_json = json.dumps(record, ensure_ascii=False)
                decision = record["decision"]
                source_stats[source]["accepted"] += 1
                conn.execute(
                    """INSERT OR REPLACE INTO microtask_opportunities
                    (external_id,title,url,category,currency,budget_original,budget_eur,
                     economics_json,decision,score,discovered_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (record["external_id"], title, url, category, currency, amount, budget_eur,
                     economics_json, decision, score, now),
                )
        conn.commit()

        rows = conn.execute("SELECT economics_json FROM microtask_opportunities").fetchall()
        raw_opportunities = [json.loads(row[0]) for row in rows]
        # Collapse repeated marketplace copies of the same brief so the radar
        # counts distinct small jobs, not duplicated listings.
        deduplicated = {}
        for opportunity in raw_opportunities:
            normalized_title = re.sub(r"[^a-z0-9]+", " ", str(opportunity.get("title") or "").lower()).strip()
            key = (
                opportunity.get("category"),
                normalized_title,
                re.sub(r"\s+", " ", str(opportunity.get("description") or "").lower()).strip()[:180],
            )
            previous = deduplicated.get(key)
            rank = (
                bool(opportunity.get("shortlist_eligible")),
                float(opportunity.get("expected_net_eur_per_1000_tokens") or 0),
                float(opportunity.get("net_eur_per_human_hour_if_awarded") or 0),
                opportunity.get("source") != "jobbi_index",
            )
            previous_rank = (
                bool(previous.get("shortlist_eligible")),
                float(previous.get("expected_net_eur_per_1000_tokens") or 0),
                float(previous.get("net_eur_per_human_hour_if_awarded") or 0),
                previous.get("source") != "jobbi_index",
            ) if previous else None
            if previous is None or rank > previous_rank:
                deduplicated[key] = opportunity
        opportunities = list(deduplicated.values())
        kept_ids = {str(item.get("external_id")) for item in opportunities}
        for item in raw_opportunities:
            external_id = str(item.get("external_id") or "")
            if external_id and external_id not in kept_ids:
                conn.execute("DELETE FROM microtask_opportunities WHERE external_id = ?", (external_id,))
        conn.commit()
        opportunities.sort(key=lambda x: (x.get("shortlist_eligible", False), x.get("expected_net_eur_per_1000_tokens", 0), x.get("expected_net_eur_per_human_hour", 0)), reverse=True)
        scanned = sum(len(items) for items in source_items.values())
        eligible_count = sum(1 for item in opportunities if item.get("shortlist_eligible") is True)
        logger.info(
            "MicrotaskAgent: %d annunci letti su %d fonti; %d conservati, %d idonei alla shortlist, %d esclusi dai filtri economici/operativi",
            scanned, len(source_items), len(opportunities), eligible_count, len(opportunities) - eligible_count,
        )
        source_summary = "; ".join(
            f"{source}: letti={stats['read']}, accettati={stats['accepted']}, esclusi={stats['excluded']}, "
            f"non_classificati={stats['unclassified']}, senza_budget={stats['no_budget']} "
            f"({source_status.get(source, 'unknown')})"
            for source, stats in source_stats.items()
        )
        conn.execute(
            "INSERT INTO logs(ts,agent,level,msg) VALUES(?,?,?,?)",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), "microtasks", "info",
             f"Scansione completata: {source_summary}; {len(opportunities)} opportunità compatibili totali."),
        )
        conn.commit()
        eligible_opportunities = [x for x in opportunities if x.get("shortlist_eligible") is True]
        excluded_opportunities = [x for x in opportunities if x.get("shortlist_eligible") is not True]
        exclusion_counts = {}
        for item in excluded_opportunities:
            for reason in item.get("exclusion_reasons", []):
                exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1
        return {
            "scanned": scanned,
            "eligible": len(eligible_opportunities),
            "worthwhile": len(eligible_opportunities),
            "opportunities": opportunities[:50],
            "eligible_opportunities": eligible_opportunities[:50],
            "excluded_opportunities": excluded_opportunities[:50],
            "screening": {
                "minimum_budget_eur": float(os.getenv("APS_MICROTASK_MIN_BUDGET_EUR", "1.00")),
                "minimum_expected_net_eur": float(os.getenv("APS_MICROTASK_MIN_EXPECTED_NET_EUR", "0.01")),
                "minimum_expected_hourly_eur": float(os.getenv("APS_MICROTASK_MIN_NET_HOURLY_EUR", "5")),
                "total": len(opportunities),
                "eligible": len(eligible_opportunities),
                "excluded": len(excluded_opportunities),
                "exclusion_counts": exclusion_counts,
            },
            "source_status": source_status,
            "policy": "lavoretti sporadici; budget minimo 1 EUR; netto atteso positivo; rendimento atteso almeno 5 EUR/h e costi verificati; fonti pubbliche in sola lettura; nessuna candidatura, accettazione, messaggio, acquisto o pagamento",
        }

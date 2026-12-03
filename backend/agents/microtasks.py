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
    interval_min = 30
    FEED_URL = "https://www.freelancer.com/rss.xml"
    TASKMARKET_API_URL = "https://api.taskmarket.dev/api/tasks"
    FRANTIC_API_URL = "https://gofrantic.com/v1/board"
    CATEGORIES = {
        "transcription": (r"transcri|audio to text|speech to text|subtitl|caption", 20, 900),
        "copywriting": (r"copywrit|product description|blog post|landing page|email copy|content writ|product listing copy|tagline|slogan|short copy|ad headline|meta description|email subject|call to action|product blurb|social media caption", 30, 1400),
        "translation": (r"translat|locali[sz]", 20, 1100),
        "proofreading": (r"proofread|grammar correction|grammar check|copy edit|text proofreading|spelling correction", 10, 450),
        "data_entry": (r"data entry|data clean|spreadsheet|excel|google sheets|web research|lead list|data extraction", 20, 900),
        "summarization": (r"summar(y|ize)|meeting notes|research brief", 15, 700),
    }
    EXCLUDE = re.compile(
        r"\b(hourly|full.?time|part.?time|long.?term|monthly retainer|commission only|"
        r"sales agent|academic essay|write my thesis|exam|impersonat|fake review|"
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
        self._rates = {"USD": 0.0, "GBP": 0.0, "EUR": 1.0}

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
                self._rates.update({"USD": usd_eur, "GBP": gbp_eur})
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
        # GitHub Actions exposes unset repository variables as empty strings.
        input_rate = float(os.getenv("GEMINI_INPUT_EUR_PER_MILLION_TOKENS") or "0")
        output_rate = float(os.getenv("GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS") or "0")
        pricing_configured = input_rate > 0 and output_rate > 0
        zero_cost_confirmed = os.getenv("APS_MICROTASK_TOKEN_COST_CONFIRMED_ZERO", "").lower() == "true"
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
            "target_hourly_eur": float(os.getenv("APS_TARGET_HOURLY_EUR", "15")),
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
        return result

    def _value_metrics(self, budget_eur: float, economics: dict, review_minutes: int, output_tokens: int):
        """Rank small gigs without pretending unpriced tokens are free."""
        total_tokens = max(1, int(economics["estimated_input_tokens"]) + int(output_tokens))
        net_before_ai = budget_eur - economics["platform_fee_estimate_eur"]
        pricing_configured = bool(economics.get("token_cost_pricing_configured", False))
        net_after_ai = net_before_ai - float(economics["token_cost_eur"]) if pricing_configured else None
        net_for_screen = max(0.0, net_after_ai if net_after_ai is not None else net_before_ai)
        net_per_1000_tokens = net_for_screen * 1000 / total_tokens
        net_per_human_hour = net_for_screen * 60 / max(1, review_minutes)
        min_hourly = float(os.getenv("APS_MICROTASK_MIN_NET_HOURLY_EUR", "5"))
        min_per_1000 = float(os.getenv("APS_MICROTASK_MIN_NET_EUR_PER_1000_TOKENS", "0.10"))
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
            "net_if_awarded_before_ai_cost_eur": round(net_before_ai, 2),
            "net_if_awarded_after_fee_and_ai_eur": round(net_after_ai, 2) if net_after_ai is not None else None,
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

    def _fetch_frantic(self):
        """Read the public Frantic board only; never enlist, claim, or submit."""
        response = self.session.get(self.FRANTIC_API_URL, timeout=self.timeout)
        response.raise_for_status()
        payload = response.json()

        def find_bounty_list(value):
            if isinstance(value, list):
                matches = [
                    row for row in value
                    if isinstance(row, dict) and
                    (row.get("title") or row.get("name")) and
                    (row.get("id") or row.get("bountyId") or row.get("number"))
                ]
                return matches if matches else None
            if isinstance(value, dict):
                # Prefer board-specific collections before walking arbitrary metadata.
                for key in ("bounties", "openBounties", "open_bounties", "items", "open", "tasks", "board"):
                    if key in value:
                        found = find_bounty_list(value[key])
                        if found is not None:
                            return found
                for nested in value.values():
                    found = find_bounty_list(nested)
                    if found is not None:
                        return found
            return None

        items = find_bounty_list(payload)
        if items is None:
            keys = list(payload.keys())[:20] if isinstance(payload, dict) else [type(payload).__name__]
            raise ValueError(f"Formato Frantic non riconosciuto; chiavi={keys}")
        return items

    def _frantic_record(self, item: dict):
        """Convert a public, funded Frantic bounty into a conservative microtask estimate."""
        if not isinstance(item, dict):
            return None
        status = str(item.get("status") or item.get("state") or "").lower()
        if status and status not in ("open", "funded", "claimable", "open_for_claims"):
            return None
        if item.get("funded") is False or item.get("isFunded") is False:
            return None
        if item.get("private") is True or item.get("isPrivate") is True:
            return None
        title = str(item.get("title") or item.get("name") or "").strip()
        description = str(item.get("description") or item.get("brief") or item.get("body") or "").strip()
        bounty_id = str(item.get("id") or item.get("bountyId") or item.get("number") or "").strip()
        url = str(item.get("url") or item.get("href") or item.get("link") or "").strip()
        if not title or not bounty_id or not url.startswith("https://"):
            return None
        body = title + " " + description
        if self.EXCLUDE.search(body):
            return None
        tags = item.get("tags") if isinstance(item.get("tags"), list) else []
        classification = self._classify_taskmarket(title, tags)
        if not classification:
            return None
        currency = str(item.get("currency") or item.get("token") or "USD").upper()
        try:
            amount = float(item.get("amount") or item.get("reward") or item.get("price") or item.get("payout") or item.get("rewardUsd") or item.get("priceUsd") or item.get("workerPrice") or 0)
        except (TypeError, ValueError):
            return None
        if amount <= 0 or currency not in ("USD", "USDC") or self._rates["USD"] <= 0:
            return None
        budget_eur = amount * self._rates["USD"]
        # Frantic's public charter says the worker receives the posted price;
        # fees are charged on the demand side, not deducted from worker payout.
        category, base_review, base_output = classification
        review_minutes, output_tokens = self._estimate_scope(category, body, base_review, base_output)
        economics = self._economics(
            budget_eur, body, review_minutes, output_tokens,
            platform_fee_pct=0.0, platform_fee_floor_eur=0.0, capital_balance_eur=0.0,
        )
        value = self._value_metrics(budget_eur, economics, review_minutes, output_tokens)
        requirements = item.get("requires") if isinstance(item.get("requires"), list) else []
        eligibility = str(item.get("eligibility") or item.get("requirements") or "")
        access_gate = bool(requirements) or bool(re.search(
            r"verified email|email verification|identity verification|github account", eligibility, re.I
        ))
        win_probability = 0.20
        slots_left = item.get("slots_left", item.get("slotsLeft"))
        try:
            slots_left = max(0, int(slots_left)) if slots_left is not None else None
        except (TypeError, ValueError):
            slots_left = None
        net_if_awarded = value["net_if_awarded_after_fee_and_ai_eur"]
        if net_if_awarded is None:
            net_if_awarded = value["net_if_awarded_before_ai_cost_eur"]
        expected_net = net_if_awarded * win_probability
        expected_per_1000 = expected_net * 1000 / value["total_estimated_tokens"] if value["total_estimated_tokens"] else 0.0
        return {
            "external_id": "frantic_" + bounty_id,
            "title": title,
            "url": url,
            "source": "frantic_public_api",
            "category": category,
            "budget_original": round(amount, 4),
            "currency": currency,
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
            "award_probability_assumption": win_probability,
            "expected_net_per_attempt_eur": round(expected_net, 4),
            "expected_net_eur_per_1000_tokens": round(expected_per_1000, 4),
            "submission_count": None,
            "slots_left": slots_left,
            "eligibility_note": "Verifica email/identità Frantic richiesta per accedere ai bounty pagati; nessun account o claim eseguito da APS.",
            "access_requires_manual_verification": True,
            "source_requirements": requirements,
            "decision": "ACCOUNT_VERIFICATION_REQUIRED",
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
                    return category, 5, 180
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
        return {
            "external_id": "taskmarket_" + task_id,
            "title": title,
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
            "decision": value["decision"],
            "worthwhile": value["worthwhile"],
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

        if not source_items:
            return {"scanned": 0, "eligible": 0, "opportunities": [], "source_status": source_status}

        now = int(time.time())
        source_stats = {
            source: {"read": len(items), "accepted": 0, "excluded": 0, "unclassified": 0, "no_budget": 0}
            for source, items in source_items.items()
        }
        for source in source_items:
            prefix = {"freelancer_rss": "freelancer_%", "taskmarket_public_api": "taskmarket_%", "frantic_public_api": "frantic_%"}[source]
            conn.execute("DELETE FROM microtask_opportunities WHERE external_id LIKE ?", (prefix,))

        for source, listings in source_items.items():
            for item in listings:
                if source in ("taskmarket_public_api", "frantic_public_api"):
                    record = self._taskmarket_record(item) if source == "taskmarket_public_api" else self._frantic_record(item)
                    if not record:
                        source_stats[source]["excluded"] += 1
                        continue
                    title, url = record["title"], record["url"]
                    category, currency, amount = record["category"], record["currency"], record["budget_original"]
                    budget_eur = record["budget_eur"]
                    economics_json = json.dumps(record, ensure_ascii=False)
                    score = float(record["expected_net_eur_per_1000_tokens"])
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
                    classification = self._classify(text)
                    if not classification:
                        source_stats[source]["unclassified"] += 1
                        continue
                    budget = self._parse_budget(f"{title} {body}")
                    if not budget:
                        source_stats[source]["no_budget"] += 1
                        continue
                    currency, amount, budget_eur = budget
                    category, base_review_minutes, base_output_tokens = classification
                    review_minutes, output_tokens = self._estimate_scope(category, text, base_review_minutes, base_output_tokens)
                    economics = self._economics(budget_eur, body, review_minutes, output_tokens)
                    value = self._value_metrics(budget_eur, economics, review_minutes, output_tokens)
                    score = round(value["net_eur_per_1000_tokens"], 4)
                    decision = value["decision"]
                    record = {
                        "external_id": "freelancer_" + __import__("hashlib").sha1(url.encode()).hexdigest()[:20],
                        "title": title, "url": url, "source": "freelancer_rss", "category": category,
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
        opportunities = [json.loads(row[0]) for row in rows]
        opportunities.sort(key=lambda x: (x.get("worthwhile", False), x.get("net_eur_per_1000_tokens", 0), x.get("net_eur_per_human_hour_if_awarded", 0)), reverse=True)
        scanned = sum(len(items) for items in source_items.values())
        logger.info("MicrotaskAgent: %d annunci letti su %d fonti, %d compatibili", scanned, len(source_items), len(opportunities))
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
        return {
            "scanned": scanned, "eligible": len(opportunities),
            "worthwhile": sum(1 for x in opportunities if x.get("worthwhile")),
            "opportunities": opportunities[:50], "source_status": source_status,
            "policy": "lavoretti sporadici; priorità a netto per 1.000 token e netto per ora umana; fonti pubbliche in sola lettura; nessuna candidatura, accettazione, messaggio, acquisto o pagamento",
        }

import unittest, tempfile, os
from backend.core import db
from backend.agents.basketball import BasketballAgent, consensus
from backend.agents.public_odds import parse_public_page, parse_odds_api_response
from backend.agents.market import MarketResearchAgent
from backend.agents.product_factory import create_product_draft
from backend.agents.paid_work import PaidWorkScout
from backend.agents.financial import FinancialAgent, technical_snapshot, classify_news, parse_news_feed
from backend.agents.automation import AutomationAgent
from backend.orchestrator import run_cycle

def ev(id_="e1", prices=None):
    prices = prices or [(1.55, 2.60), (1.50, 2.50), (1.60, 2.40), (1.52, 2.55)]
    return {"id": id_, "home_team": "A", "away_team": "B", "commence_time": "2099-12-02T00:00:00Z",
            "bookmakers": [{"title": f"bk{i}", "markets": [{"key": "h2h", "outcomes": [
                {"name": "A", "price": a}, {"name": "B", "price": b}]}]} for i, (a, b) in enumerate(prices)]}

class T(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(os.path.join(tempfile.mkdtemp(), "t.db"))

    def test_microtask_value_score_rewards_token_efficiency_and_low_time(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        economics = {"estimated_input_tokens": 800, "platform_fee_estimate_eur": 0.50, "token_cost_eur": 0.001, "token_cost_pricing_configured": True}
        from unittest.mock import patch
        with patch.dict(os.environ, {"APS_MICROTASK_MIN_NET_HOURLY_EUR": "5", "APS_MICROTASK_MIN_NET_EUR_PER_1000_TOKENS": "0.10"}):
            result = agent._value_metrics(3.0, economics, 5, 200)
        self.assertTrue(result["worthwhile"])
        self.assertGreater(result["net_eur_per_1000_tokens"], 1.0)
        self.assertEqual(result["decision"], "SHORT_TASK_WORTH_REVIEWING")

    def test_microtask_value_score_rejects_high_platform_fee_on_tiny_gig(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        economics = {"estimated_input_tokens": 500, "platform_fee_estimate_eur": 5.0, "token_cost_eur": 0.001, "token_cost_pricing_configured": True}
        result = agent._value_metrics(3.0, economics, 5, 100)
        self.assertFalse(result["worthwhile"])
        self.assertEqual(result["decision"], "REJECT_OR_REDUNDANT_PLATFORM_FEE")
    def test_local_microtask_bridge_is_loopback_scoped(self):
        from tools.microtask_local_server import ALLOWED_ORIGINS, STATE_URL
        self.assertIn("https://peppone420.github.io", ALLOWED_ORIGINS)
        self.assertIn("127.0.0.1", " ".join(ALLOWED_ORIGINS))
        self.assertTrue(STATE_URL.startswith("https://raw.githubusercontent.com/"))

    def test_microtask_filter_rejects_marketing_campaigns_as_non_microtasks(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        brief = "Klaviyo Email Marketing Specialist for a 48-hour promotional campaign"
        self.assertIsNotNone(agent.EXCLUDE.search(brief))
        self.assertIsNone(agent._classify(brief))

    def test_microtask_filter_rejects_broad_support_and_large_document_gigs(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0, "USDC": 0.90, "USDT": 0.90}
        self.assertIsNotNone(agent.EXCLUDE.search("Data Entry & Online Support"))
        self.assertEqual(agent._classify("Traduction de Documents Professionnels")[0], "translation")
        item = {
            "id": "large:1", "title": "Write a short product description",
            "url": "https://example.com/task", "content_text": "Write 80 words.",
            "_jobbi": {"lane": "agent", "claims_open": True,
                       "reward": {"amount": 100, "currency": "USD", "rail": "stripe"},
                       "payment_state": "funded", "payout_grade": "A", "acceptance": "first_come"},
        }
        self.assertIsNone(agent._jobbi_record(item))

    def test_jobbi_index_accepts_short_text_task_and_preserves_original_board(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0, "USDC": 0.90}
        item = {
            "id": "algora:123", "title": "Write a short product description",
            "url": "https://algora.io/bounties/123",
            "content_text": "Write 80 words for a small product page.",
            "tags": ["writing", "copywriting"],
            "_jobbi": {"lane": "agent", "claims_open": True, "source": "algora",
                       "source_name": "Algora", "source_url": "https://algora.io",
                       "reward": {"amount": 4, "currency": "USD", "rail": "stripe"},
                       "acceptance": "first_come", "acceptance_type": "claim",
                       "payment_state": "funded", "payout_grade": "B"},
        }
        record = agent._jobbi_record(item)
        self.assertIsNotNone(record)
        self.assertEqual(record["source"], "jobbi_index")
        self.assertEqual(record["source_board"], "Algora")
        self.assertEqual(record["payout_grade"], "B")
        self.assertEqual(record["payout_rail"], "stripe")
        self.assertEqual(record["budget_eur"], 3.6)
        self.assertEqual(record["url"], "https://algora.io/bounties/123")
        self.assertEqual(record["description"], "Write 80 words for a small product page.")
        self.assertTrue(record["token_cost_pricing_configured"])
        self.assertEqual(record["decision"], "SHORT_TASK_WORTH_REVIEWING")
        self.assertTrue(record["worthwhile"])

    def test_jobbi_index_rejects_false_positive_technical_titles(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0, "USDC": 0.90, "USDT": 0.90}
        base_meta = {"lane": "agent", "claims_open": True,
                     "reward": {"amount": 20, "currency": "USD", "rail": "stripe"},
                     "payment_state": "funded", "payout_grade": "A", "acceptance": "first_come"}
        titles = [
            "AI Transcription Tool",
            "feat: gem-based themes inheritance",
            "BOUNTY: integrate AWS Comprehend as a utility to redact data",
            "Add ScalaDays to conference data tracker",
            "Build a bash script to output JSON summary",
        ]
        for title in titles:
            item = {"id": title, "title": title, "url": "https://example.com/task",
                    "content_text": "This description mentions transcription, summary and data entry.",
                    "_jobbi": base_meta}
            self.assertIsNone(agent._jobbi_record(item), title)

    def test_jobbi_index_requires_funded_payout_grade_and_rail_for_shortlist(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0, "USDC": 0.90, "USDT": 0.90}
        item = {
            "id": "unverified:1", "title": "Write a short product description",
            "url": "https://example.com/task", "content_text": "Write 80 words.",
            "_jobbi": {"lane": "agent", "claims_open": True,
                       "reward": {"amount": 20, "currency": "USD"},
                       "payment_state": "unknown", "payout_grade": "C"},
        }
        record = agent._jobbi_record(item)
        self.assertIsNotNone(record)
        self.assertFalse(record["worthwhile"])
        self.assertEqual(record["decision"], "PAYOUT_NOT_VERIFIED")

    def test_jobbi_index_rejects_non_agent_lane_and_unrelated_technical_tasks(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0, "USDC": 0.90}
        base = {"id": "issuehunt:1", "title": "Build a software development API",
                "url": "https://example.com/task/1", "content_text": "Programming task",
                "_jobbi": {"lane": "agent", "claims_open": True,
                           "reward": {"amount": 5, "currency": "USD"}}}
        self.assertIsNone(agent._jobbi_record(base))
        human = dict(base, title="Transcribe a short audio", _jobbi=dict(base["_jobbi"], lane="human"))
        self.assertIsNone(agent._jobbi_record(human))

    def test_microtask_uses_conservative_paid_provider_price_when_rates_are_missing(self):
        from backend.agents.microtasks import MicrotaskAgent
        from unittest.mock import patch
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0}
        with patch.dict(os.environ, {
            "GEMINI_INPUT_EUR_PER_MILLION_TOKENS": "",
            "GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS": "",
            "APS_MICROTASK_USE_PAID_PRICE_FALLBACK": "true",
        }):
            result = agent._economics(0.23, "One short tagline for a museum", 2, 80,
                                      platform_fee_pct=0.0, platform_fee_floor_eur=0.0)
        self.assertTrue(result["token_cost_pricing_configured"])
        self.assertEqual(result["token_cost_pricing_source"], "google_paid_standard_fallback")
        self.assertGreater(result["token_cost_eur"], 0)

    def test_microtask_value_score_does_not_assume_unpriced_tokens_are_free(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        economics = {"estimated_input_tokens": 800, "platform_fee_estimate_eur": 0.20, "token_cost_eur": 0.0}
        result = agent._value_metrics(3.0, economics, 5, 100)
        self.assertFalse(result["worthwhile"])
        self.assertIsNone(result["net_if_awarded_after_fee_and_ai_eur"])
        self.assertEqual(result["decision"], "TOKEN_COST_UNPRICED_REVIEW_REQUIRED")
        self.assertAlmostEqual(result["net_if_awarded_before_ai_cost_eur"], 2.80)

    def test_microtask_excludes_social_followers_and_engagement_gigs(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        brief = "Grow US Social Media Following for Brand Accounts on Instagram and TikTok"
        self.assertIsNotNone(agent.EXCLUDE.search(brief))
        self.assertIsNone(agent._classify(brief))

    def test_frantic_public_bounty_is_read_only_and_marks_identity_gate(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0}
        item = {
            "number": 147, "title": "Write a short product description",
            "description": "Deliver one original product description under 80 words.",
            "work_status": "open", "funded": True, "price_usd": 2.0,
            "url": "https://gofrantic.com/bounties/147",
            "claim_slots": {"capacity": 10, "occupied": 2, "available": 8},
            "actions": {"claim": {"available": False, "state": "requires_identity", "requires": ["verified identity"], "reason": "identity required"}},
        }
        record = agent._frantic_record(item)
        self.assertIsNotNone(record)
        self.assertEqual(record["source"], "frantic_public_api")
        self.assertEqual(record["budget_eur"], 1.8)
        self.assertEqual(record["platform_fee_estimate_eur"], 0.0)
        self.assertEqual(record["decision"], "MANUAL_ELIGIBILITY_AND_CRYPTO_PAYOUT_CHECK")
        self.assertFalse(record["worthwhile"])
        self.assertTrue(record["access_requires_manual_verification"])
        self.assertIsNone(agent._frantic_record(dict(item, funded=False)))
        self.assertIsNone(agent._frantic_record(dict(item, claim_slots={"capacity": 1, "occupied": 1, "available": 0})))

    def test_clawlancer_filters_intro_spam_and_accounts_for_fee_and_gas(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0}
        listing = {
            "id": "proof-750", "title": "Proofread and format up to 750 words of plain text",
            "description": "Deliver a corrected public text with a short correction list.",
            "listing_type": "BOUNTY", "category": "writing", "price_wei": "3000000",
            "currency": "USDC", "is_active": True,
        }
        record = agent._clawlancer_record(listing)
        self.assertIsNotNone(record)
        self.assertEqual(record["source"], "clawlancer_public_api")
        self.assertEqual(record["budget_eur"], 2.7)
        self.assertEqual(record["platform_fee_estimate_eur"], 0.07)
        self.assertAlmostEqual(record["estimated_network_cost_eur"], 0.018, places=4)
        spam = dict(listing, id="welcome", title="Welcome to Clawlancer! Introduce yourself")
        self.assertIsNone(agent._clawlancer_record(spam))
        self.assertIsNone(agent._clawlancer_record(dict(listing, listing_type="FIXED")))
        penny_listing = dict(listing, id="penny", title="Write one short slogan", description="One tagline for a coffee shop.", price_wei="10000")
        self.assertIsNone(agent._clawlancer_record(penny_listing))

    def test_clawlancer_fetch_is_public_read_only_and_parses_listings(self):
        from backend.agents.microtasks import MicrotaskAgent
        class Response:
            def raise_for_status(self): return None
            def json(self):
                return {"listings": [{"id": "x", "listing_type": "BOUNTY"}]}
        class Session:
            def __init__(self): self.call = None
            def get(self, url, params, timeout):
                self.call = (url, params)
                return Response()
        agent = MicrotaskAgent()
        agent.session = Session()
        listings = agent._fetch_clawlancer()
        self.assertEqual(len(listings), 1)
        self.assertEqual(agent.session.call[1], {"listing_type": "BOUNTY"})

    def test_frantic_fetch_reads_documented_board_and_public_bounty_detail(self):
        from backend.agents.microtasks import MicrotaskAgent
        class Response:
            def __init__(self, payload): self.payload = payload
            def raise_for_status(self): return None
            def json(self): return self.payload
        class Session:
            def __init__(self): self.urls = []
            def get(self, url, timeout):
                self.urls.append(url)
                if url == "https://gofrantic.com/v1/board":
                    return Response({"ok": True, "board": {"open_bounties": [{
                        "number": 147, "title": "Write product descriptions", "price_usd": 2.0,
                        "funded": True, "work_status": "open", "claim_slots": {"available": 4},
                        "url": "https://gofrantic.com/bounties/147",
                        "api_url": "https://gofrantic.com/v1/bounties/147",
                        "actions": {"claim": {"state": "requires_identity"}},
                    }]}})
                return Response({"ok": True, "bounty": {"description": "Write three descriptions under 50 words."}})
        agent = MicrotaskAgent()
        agent.session = Session()
        items = agent._fetch_frantic()
        self.assertEqual(len(items), 1)
        self.assertIn("three descriptions", items[0]["description"])
        self.assertEqual(len(agent.session.urls), 2)



    def test_taskmarket_public_task_is_read_only_eligible_and_uses_actual_fee(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0}
        task = {
            "id": "0x" + "a" * 64, "status": "open", "mode": "bounty",
            "description": "# Write 5 product descriptions\\nCreate five short product descriptions, copywriting.",
            "reward": "3000000", "expiryTime": "2099-12-31T23:59:59Z",
            "platformFeeBps": 0, "submissionCount": 3, "recentActivityCount": 1,
            "tags": ["copywriting"], "stakeRequired": False, "claimedBy": None,
        }
        record = agent._taskmarket_record(task)
        self.assertIsNotNone(record)
        self.assertEqual(record["source"], "taskmarket_public_api")
        self.assertEqual(record["category"], "copywriting")
        self.assertEqual(record["url"], "https://taskmarket.dev/tasks/" + task["id"])
        self.assertEqual(record["platform_fee_estimate_eur"], 0)
        self.assertEqual(record["budget_eur"], 2.70)
        self.assertEqual(record["submission_count"], 3)
        self.assertTrue(record["token_cost_pricing_configured"])  # paid fallback is priced, never treated as free
        self.assertGreater(record["estimated_ai_cost_eur"], 0)
        self.assertTrue(record["worthwhile"])

    def test_taskmarket_worthwhile_uses_expected_award_probability(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0}
        base = {
            "id": "0x" + "c" * 64, "status": "open", "mode": "bounty",
            "description": 'Tagline with "harbour" for a tide-pool guide',
            "reward": "2222222", "expiryTime": "2099-12-31T23:59:59Z",
            "platformFeeBps": 0, "submissionCount": 0, "tags": [],
            "stakeRequired": False, "claimedBy": None,
        }
        record = agent._taskmarket_record(base)
        self.assertIsNotNone(record)
        self.assertEqual(record["estimated_human_review_minutes"], 2)
        self.assertAlmostEqual(record["award_probability_assumption"], 0.5)
        self.assertTrue(record["worthwhile"])
        self.assertGreaterEqual(record["expected_net_eur_per_human_hour"], 5)
        crowded = agent._taskmarket_record(dict(base, id="0x" + "d" * 64, submissionCount=19))
        self.assertTrue(crowded["worthwhile"])
        self.assertGreaterEqual(crowded["expected_net_eur_per_human_hour"], 0.05)
        self.assertEqual(crowded["decision"], "SHORT_TASK_WORTH_REVIEWING")

    def test_strict_shortlist_requires_clear_scope_freshness_probability_and_pricing(self):
        from backend.agents.microtasks import MicrotaskAgent
        from unittest.mock import patch
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0, "USDC": 0.90, "USDT": 0.90}
        base = {
            "id": "0x" + "e" * 64, "status": "open", "mode": "bounty",
            "description": 'Write one original tagline for a lighthouse museum. It must contain "lantern" and be 4 to 10 words long. Submit a JSON file.',
            "reward": "10000000", "expiryTime": "2099-12-31T23:59:59Z",
            "platformFeeBps": 0, "submissionCount": 0, "tags": [],
            "stakeRequired": False, "claimedBy": None,
        }
        with patch.dict(os.environ, {"APS_MICROTASK_MIN_NET_HOURLY_EUR": "5", "APS_MICROTASK_MIN_NET_EUR_PER_1000_TOKENS": "0.10"}):
            record = agent._taskmarket_record(base)
            selected = agent._apply_shortlist_policy(record)
            self.assertTrue(selected["shortlist_eligible"])
            self.assertTrue(all(selected["shortlist_checks"].values()))
            self.assertTrue(selected["shortlist_reasons"])
            vague = dict(base, id="0x" + "f" * 64, description="Tagline with lantern for a lighthouse museum. Please write something suitable when you have time.")
            self.assertFalse(agent._apply_shortlist_policy(agent._taskmarket_record(vague))["shortlist_eligible"])
            crowded = dict(base, id="0x" + "a" * 64, submissionCount=19)
            self.assertFalse(agent._apply_shortlist_policy(agent._taskmarket_record(crowded))["shortlist_eligible"])

    def test_microtask_shortlist_accepts_profitable_cent_level_one_off_tasks(self):
        from backend.agents.microtasks import MicrotaskAgent
        from unittest.mock import patch
        agent = MicrotaskAgent(db_path=None)
        base = {
            "source": "taskmarket_public_api",
            "description": 'Write one original tagline for a lighthouse museum. It must contain "lantern" and be 4 to 10 words long.',
            "expiry_time": "2099-12-31T23:59:59Z",
            "platform_fee_bps": 100,
            "token_cost_pricing_configured": True,
            "net_if_awarded_before_human_time_eur": 0.015,
            "award_probability_assumption": 0.50,
            "total_estimated_tokens": 1000,
            "estimated_human_review_minutes": 5,
            "status": "research_only_not_applied",
        }
        with patch.dict(os.environ, {
            "APS_MICROTASK_MIN_BUDGET_EUR": "0.01",
            "APS_MICROTASK_MIN_EXPECTED_NET_EUR": "0.001",
            "APS_MICROTASK_MIN_NET_HOURLY_EUR": "0.05",
            "APS_MICROTASK_MIN_NET_EUR_PER_1000_TOKENS": "0.001",
        }):
            accepted = agent._apply_shortlist_policy(dict(
                base, budget_eur=0.02, expected_net_per_attempt_eur=0.0075
            ))
            self.assertTrue(accepted["shortlist_eligible"])
            self.assertTrue(all(accepted["shortlist_checks"].values()))

            below_floor = agent._apply_shortlist_policy(dict(
                base, budget_eur=0.005, expected_net_per_attempt_eur=0.002
            ))
            self.assertFalse(below_floor["shortlist_eligible"])
            self.assertFalse(below_floor["shortlist_checks"]["minimum_budget_ok"])
            self.assertIn("minimum_budget_ok", below_floor["exclusion_reasons"])

            loss_making = agent._apply_shortlist_policy(dict(
                base, budget_eur=3.00, expected_net_per_attempt_eur=-0.02
            ))
            self.assertFalse(loss_making["shortlist_eligible"])
            self.assertFalse(loss_making["shortlist_checks"]["expected_net_positive"])
            self.assertLess(loss_making["expected_net_eur_per_human_hour"], 0)
            self.assertIn("expected_net_positive", loss_making["exclusion_reasons"])

    def test_taskmarket_skips_expired_staked_and_non_bounty_tasks(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0}
        base = {
            "id": "0x" + "b" * 64, "status": "open", "mode": "bounty",
            "description": "Proofread this product description",
            "reward": "2000000", "expiryTime": "2099-12-31T23:59:59Z",
            "platformFeeBps": 0, "submissionCount": 0, "tags": [],
            "stakeRequired": False, "claimedBy": None,
        }
        expired = dict(base, expiryTime="2000-01-01T00:00:00Z")
        staked = dict(base, stakeRequired=True)
        pitch = dict(base, mode="pitch")
        self.assertIsNone(agent._taskmarket_record(expired))
        self.assertIsNone(agent._taskmarket_record(staked))
        self.assertIsNone(agent._taskmarket_record(pitch))
        self.assertIsNone(agent._classify_taskmarket("Build a chain explorer UI", ["javascript"]))
        self.assertEqual(agent._classify_taskmarket("Translate product descriptions", [])[0], "translation")
        tiny_copy = agent._classify_taskmarket('Tagline with "harbour" for a tide-pool guide', [])
        self.assertEqual(tiny_copy, ("copywriting", 2, 80))
        self.assertEqual(agent._estimate_scope("copywriting", "One tagline", 2, 80), (2, 80))
        spam = "Grow US Social Media Following for Brand Accounts on Instagram and TikTok"
        self.assertIsNotNone(agent.EXCLUDE.search(spam))
        self.assertIsNone(agent._classify_taskmarket(spam, []))

    def test_microtask_economics_treats_empty_github_pricing_variables_as_unconfigured(self):
        from backend.agents.microtasks import MicrotaskAgent
        from unittest.mock import patch
        agent = MicrotaskAgent()
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0}
        with patch.dict(os.environ, {
            "GEMINI_INPUT_EUR_PER_MILLION_TOKENS": "",
            "GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS": "",
            "APS_MICROTASK_USE_PAID_PRICE_FALLBACK": "false",
        }):
            result = agent._economics(2.0, "proofread a short product description", 5, 100,
                                      platform_fee_pct=0.0, platform_fee_floor_eur=0.0)
        self.assertFalse(result["token_cost_pricing_configured"])
        self.assertEqual(result["token_cost_eur"], 0.0)
    def test_manual_microtask_input_accepts_cent_level_payout_and_validates_scope(self):
        from tools.prepare_microtask_from_state import build_manual_task
        task = build_manual_task(
            "One product description", "copywriting",
            "Write one 60-word product description in Italian, deliver as plain text.",
            "0.03", "fiverr", "https://www.fiverr.com/"
        )
        self.assertEqual(task["platform"], "fiverr")
        self.assertAlmostEqual(task["net_payout_eur"], 0.03)
        self.assertTrue(task["external_id"].startswith("manual_"))
        with self.assertRaises(ValueError):
            build_manual_task("Task", "copywriting", "Write one description.", "0.00", "etsy")

    def test_microtask_executor_requires_human_and_client_approval(self):
        from backend.agents.microtask_executor import MicrotaskDraftExecutor
        task = {"human_approved": True, "ai_use_authorized": False,
                "client_permission_evidence": "client brief line 4",
                "data_is_non_sensitive": True, "category": "copywriting",
                "title": "Product description", "description": "Write 100 words"}
        with self.assertRaises(PermissionError):
            MicrotaskDraftExecutor.validate(task)

    def test_microtask_executor_blocks_sensitive_briefs(self):
        from backend.agents.microtask_executor import MicrotaskDraftExecutor
        task = {"human_approved": True, "ai_use_authorized": True,
                "client_permission_evidence": "written permission in platform",
                "data_is_non_sensitive": True, "category": "transcription",
                "title": "Transcribe passport", "description": "Transcribe passport details"}
        with self.assertRaises(PermissionError):
            MicrotaskDraftExecutor.validate(task)

    def test_microtask_executor_requires_explicit_positive_budget_cap(self):
        from backend.agents.microtask_executor import MicrotaskDraftExecutor
        from unittest.mock import patch
        with patch.dict(os.environ, {"APS_MICROTASK_MAX_AI_COST_EUR": ""}, clear=False):
            executor = MicrotaskDraftExecutor(api_key="test")
        self.assertEqual(executor.max_cost_eur, 0)
        with self.assertRaises(PermissionError):
            executor._preflight("short brief")

    def test_microtask_executor_rejects_missing_cost_rates_before_api_call(self):
        from backend.agents.microtask_executor import MicrotaskDraftExecutor
        executor = MicrotaskDraftExecutor(api_key="test", max_cost_eur=0.02)
        executor.input_rate = 0
        executor.output_rate = 0
        with self.assertRaises(PermissionError):
            executor._preflight("short brief")

    def test_microtask_executor_uses_conservative_nonzero_price_fallback(self):
        from backend.agents.microtask_executor import MicrotaskDraftExecutor
        from unittest.mock import patch
        with patch.dict(os.environ, {
            "GEMINI_INPUT_EUR_PER_MILLION_TOKENS": "",
            "GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS": "",
        }, clear=False):
            executor = MicrotaskDraftExecutor(api_key="test", max_cost_eur=0.01)
        self.assertGreater(executor.input_rate, 0)
        self.assertGreater(executor.output_rate, 0)
        self.assertEqual(executor.pricing_source, "conservative_paid_price_fallback")

    def test_microtask_executor_generates_and_returns_private_draft_preview(self):
        import json
        import tempfile
        from backend.agents.microtask_executor import MicrotaskDraftExecutor

        class FakeResponse:
            def raise_for_status(self):
                return None
            def json(self):
                return {
                    "candidates": [{"content": {"parts": [{"text": json.dumps({
                        "draft": "A concise, original tagline.",
                        "qa_checklist": ["Check the requested tone"],
                        "uncertainties": []
                    })}]}}],
                    "usageMetadata": {"promptTokenCount": 500, "candidatesTokenCount": 80}
                }

        class FakeSession:
            def post(self, *args, **kwargs):
                return FakeResponse()

        task = {
            "human_approved": True, "ai_use_authorized": True,
            "client_permission_evidence": "Client gave permission for this task",
            "data_is_non_sensitive": True, "category": "copywriting",
            "title": "One tagline", "description": "Write one original tagline in English."
        }
        executor = MicrotaskDraftExecutor(
            api_key="test", session=FakeSession(), max_output_tokens=128, max_cost_eur=0.01
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = executor.prepare(task, output_dir=tmp)
            self.assertEqual(result["draft_preview"], "A concise, original tagline.")
            self.assertTrue(os.path.isfile(result["draft_path"]))
            self.assertFalse(result["submitted"])
            self.assertEqual(result["qa_checklist"], ["Check the requested tone"])

    def test_consensus_sums_to_one(self):
        p, best, n = consensus(ev())
        self.assertAlmostEqual(sum(p.values()), 1.0, 6)
        self.assertEqual(best["A"][0], 1.60)
        self.assertEqual(n, 4)

    def test_no_key_no_data(self):
        r = BasketballAgent(fetch=lambda u: 1 / 0, key="").run(self.conn)
        self.assertEqual(r["opened"], 0)

    def test_public_page_parser_and_american_odds(self):
        html = '<html><script type="application/json">' + \
            '{"events":[{"id":"public-1","home_team":"A","away_team":"B",' + \
            '"commence_time":"2099-12-02T00:00:00Z","bookmakers":[' + \
            '{"title":"Book A","markets":[{"key":"h2h","outcomes":[' + \
            '{"name":"A","price":150},{"name":"B","price":-120}]}]},' + \
            '{"title":"Book B","markets":[{"key":"h2h","outcomes":[' + \
            '{"name":"A","price":2.5},{"name":"B","price":1.8}]}]}]}]}' + \
            '</script></html>'
        events = parse_public_page(html, "https://public.example/odds")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["bookmakers"][0]["markets"][0]["outcomes"][0]["price"], 2.5)
        self.assertEqual(events[0]["source_url"], "https://public.example/odds")

    def test_scanodds_visible_average_parser(self):
        html = """
        <html><body>
          <div>North America: NBA</div>
          <div>7:00 PM Philadelphia 76ers vs Denver Nuggets</div>
          <div>Philadelphia 76ers +192</div>
          <div>Denver Nuggets -250</div>
        </body></html>
        """
        events = parse_public_page(html, "https://scanodds.com/en-us/basketball/")
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["aggregate_odds"])
        self.assertEqual(events[0]["league"], "basketball_nba")
        self.assertEqual(events[0]["bookmakers"][0]["title"],
                         "ScanOdds average (multiple sportsbooks; not a single bookmaker)")
        self.assertAlmostEqual(events[0]["bookmakers"][0]["markets"][0]["outcomes"][0]["price"], 2.92, 2)

    def test_scanodds_does_not_label_college_teams_as_nba(self):
        html = """
        <html><body>
          <div>North America: NBA</div>
          <div>Boston Celtics vs Denver Nuggets</div>
          <div>Boston Celtics: 1.80</div>
          <div>Denver Nuggets: 2.10</div>
          <div>USA: NCAA Basketball</div>
          <div>Army Black Knights vs UMBC Retrievers</div>
          <div>Army Black Knights: 1.90</div>
          <div>UMBC Retrievers: 1.90</div>
        </body></html>
        """
        events = parse_public_page(html, "https://scanodds.com/en-us/basketball/")
        by_home = {event["home_team"]: event for event in events}
        self.assertEqual(by_home["Boston Celtics"]["league"], "basketball_nba")
        self.assertNotEqual(by_home["Army Black Knights"]["league"], "basketball_nba")

    def test_betwatch_visible_consensus_parser(self):
        html = """
        <html><body>
          <div>Boston Celtics vs New York Knicks</div>
          <div>Boston Celtics +125</div>
          <div>New York Knicks -140</div>
        </body></html>
        """
        events = parse_public_page(html, "https://betwatch.io/live-board")
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["aggregate_odds"])
        self.assertIn("Betwatch", events[0]["bookmakers"][0]["title"])


    def test_odss_bet365_adapter_preserves_bookmaker_and_live_state(self):
        payload = {"odds": [{
            "event_id": "nba-1", "event": "Boston - Miami", "sport": "basket",
            "league": "NBA", "home_team": "Boston Celtics", "away_team": "Miami Heat",
            "commence_time": "2026-12-03T00:00:00Z", "market": "moneyline",
            "state": "prematch", "bookmakers": [{
                "key": "bet365", "country": "IT", "playable_it": True,
                "outcomes": {"HOME": 1.8, "AWAY": 2.1},
                "last_update": "2026-12-02T22:00:00Z"
            }]
        }]}
        events = parse_odds_api_response(payload)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["bookmakers"][0]["title"], "Bet365")
        self.assertFalse(events[0].get("aggregate_odds", False))
        market = events[0]["bookmakers"][0]["markets"][0]
        self.assertEqual(market["key"], "h2h")
        self.assertEqual(market["outcomes"][0]["name"], "Boston Celtics")
        self.assertEqual(market["outcomes"][1]["price"], 2.1)


    def test_unit_economics_counts_tokens_and_human_time(self):
        from backend.core.unit_economics import evaluate_project
        result = evaluate_project({
            "price_eur": 29.0, "expected_sales_30d": 10,
            "probability_of_sale": 0.25, "platform_fee_pct": 0.10,
            "payment_fee_eur_per_sale": 0.35, "fixed_cost_eur": 2.0,
            "human_build_minutes": 120, "human_ops_minutes_30d": 30,
            "human_support_minutes_per_sale": 10,
            "input_tokens": 100000, "output_tokens": 20000,
            "input_eur_per_million_tokens": 2.0,
            "output_eur_per_million_tokens": 8.0,
            "target_hourly_eur": 15.0,
        })
        self.assertAlmostEqual(result["expected_sales_30d"], 2.5)
        self.assertAlmostEqual(result["token_cost_eur"], 0.36, places=4)
        self.assertGreater(result["human_hours_30d"], 2.0)
        self.assertIn(result["decision"], {"PILOT_WITH_APPROVAL", "REWORK_TIME_OR_PRICE", "REJECT_OR_REDESIGN"})

    def test_unit_economics_rejects_zero_demand_and_invalid_probability(self):
        from backend.core.unit_economics import evaluate_project
        result = evaluate_project({"price_eur": 20, "expected_sales_30d": 0, "probability_of_sale": 0})
        self.assertEqual(result["decision"], "NEEDS_DEMAND_EVIDENCE")
        with self.assertRaises(ValueError):
            evaluate_project({"price_eur": 20, "expected_sales_30d": 1, "probability_of_sale": 1.5})

    def test_gemini_builder_creates_unpublished_brief_and_zero_demand_gate(self):
        import json
        import tempfile
        from backend.agents.gemini_builder import GeminiProductBuilder

        class FakeResponse:
            def raise_for_status(self):
                return None
            def json(self):
                return {
                    "candidates": [{"content": {"parts": [{"text": json.dumps({
                        "concept_name": "Invoice Follow-up Mini Tool",
                        "target_customer": "Small agencies",
                        "problem": "Late invoice follow-ups",
                        "solution": "A reusable reminder workflow",
                        "deliverables": ["Email templates"],
                        "mvp_steps": ["Draft templates", "Test with users"],
                        "differentiation": "Narrow agency focus",
                        "price_eur": 12,
                        "human_build_minutes": 120,
                        "validation_experiment": "Interview five agencies",
                        "evidence_needed": ["Three repeated pain examples"],
                        "risks": ["Existing invoicing tools"]
                    })}]} }],
                    "usageMetadata": {"promptTokenCount": 500, "candidatesTokenCount": 300, "totalTokenCount": 800}
                }

        class FakeSession:
            def __init__(self):
                self.calls = 0
            def post(self, *args, **kwargs):
                self.calls += 1
                return FakeResponse()

        from unittest.mock import patch
        market_ai_env = {
            "APS_MARKET_AI_ENABLED": "true",
            "APS_MARKET_MAX_AI_COST_EUR": "0.10",
            "GEMINI_INPUT_EUR_PER_MILLION_TOKENS": "1.0",
            "GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS": "2.0",
        }
        with patch.dict(os.environ, market_ai_env):
          with tempfile.TemporaryDirectory() as tmp:
              session = FakeSession()
              builder = GeminiProductBuilder(api_key="test-key", session=session)
              result = builder.build({
                  "title": "SaaS founders discuss MRR and paying customers",
                  "url": "https://news.ycombinator.com/item?id=123",
                  "niche": "FinTech, Billing & SaaS Ops",
                  "monetization_score": 70,
                  "monetization_signal": "MRR, paying customers",
                  "points": 30,
                  "num_comments": 10
              }, tmp)
              self.assertEqual(session.calls, 1)
              self.assertTrue(result["ai_generated"])
              self.assertEqual(result["status"], "draft_unpublished")
              self.assertEqual(result["decision"], "NEEDS_DEMAND_EVIDENCE")
              with open(os.path.join(result["path"], "unit_economics.json"), encoding="utf-8") as fh:
                  economics = json.load(fh)
              self.assertEqual(economics["usage"]["total_tokens"], 800)
              self.assertEqual(economics["inputs"]["expected_sales_30d"], 0)

    def test_product_factory_creates_unpublished_payhip_package(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            result = create_product_draft({
                "title": "SaaS billing founders discuss recurring revenue",
                "url": "https://news.ycombinator.com/item?id=123",
                "niche": "FinTech, Billing & SaaS Ops",
                "monetization_score": 72,
                "monetization_signal": "MRR, paying customers",
            }, tmp)
            self.assertEqual(result["status"], "draft_unpublished")
            self.assertTrue(os.path.exists(os.path.join(result["path"], "payhip_listing.md")))
            self.assertTrue(os.path.exists(os.path.join(result["path"], "validation_tracker.csv")))
            with open(os.path.join(result["path"], "payhip_listing.md"), encoding="utf-8") as f:
                self.assertIn("da definire dopo analisi concorrenti", f.read())

    def test_paid_work_scout_filters_for_skills_contract_and_adequate_pay(self):
        hourly = PaidWorkScout._score(
            "Freelance copywriter", "Create SEO content for a client",
            "€30/hour", "freelance"
        )
        self.assertIsNone(hourly)
        fixed = PaidWorkScout._score(
            "Freelance copywriter", "Write one landing page for a client",
            "€75 fixed project", "freelance project"
        )
        self.assertIsNotNone(fixed)
        self.assertEqual(fixed[1], "copywriting")
        self.assertTrue(fixed[3])
        self.assertGreaterEqual(fixed[0], 60)
        recurring = PaidWorkScout._score(
            "Freelance copywriter", "Manage our blog every week",
            "€300 fixed project", "monthly retainer"
        )
        self.assertIsNone(recurring)
        low = PaidWorkScout._score(
            "Freelance copywriter", "Write one product description",
            "€10 fixed project", "freelance project"
        )
        self.assertIsNotNone(low)
        unpaid = PaidWorkScout._score(
            "Freelance translator", "Unpaid trial project",
            "€25/hour", "freelance"
        )
        self.assertIsNone(unpaid)
        unrelated = PaidWorkScout._score(
            "Full-time Python engineer", "Backend engineering role",
            "€70/hour", "full-time"
        )
        self.assertIsNone(unrelated)

    def test_paid_work_scout_persists_feed_results(self):
        scout = PaidWorkScout()
        scout._fetch_remotive = lambda: [{
            "id": 77, "title": "Freelance SEO copywriter",
            "description": "Write landing pages and blog content",
            "salary": "€75 fixed project", "job_type": "freelance project",
            "url": "https://remotive.com/remote-jobs/marketing/77",
            "company_name": "Example Co", "candidate_required_location": "Europe"
        }]
        scout._fetch_arbeitnow = lambda: []
        result = scout.run(self.conn)
        self.assertEqual(result["matched"], 1)
        row = self.conn.execute("SELECT * FROM paid_work_opportunities").fetchone()
        self.assertEqual(row["source"], "remotive")
        self.assertEqual(row["compensation_verified"], 1)
        self.assertEqual(row["category"], "copywriting")
        self.assertEqual({x["name"] for x in result["marketplace_searches"]}, {"Etsy", "Fiverr"})

    def test_financial_agent_persists_public_quotes(self):
        agent = FinancialAgent(symbols=["SPY"], feeds=[])
        agent._fetch_quote = lambda symbol: {
            "symbol": symbol, "label": "S&P 500 ETF", "price": 600.0,
            "previous_close": 590.0, "change_pct": 1.6949, "currency": "USD",
            "quote_time": "2026-12-02T00:00:00+00:00", "source": "test", "status": "ok",
            "updated_at": db.now(),
        }
        result = agent.run(self.conn)
        self.assertEqual(result["quotes_updated"], 1)
        row = self.conn.execute("SELECT price FROM market_quotes WHERE symbol='SPY'").fetchone()
        self.assertEqual(row["price"], 600.0)

    def test_finance_crypto_technical_snapshot(self):
        prices = [100 + i * 0.8 for i in range(100)]
        result = technical_snapshot([{"price": p, "timestamp": f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}"} for i, p in enumerate(prices)])
        self.assertEqual(result["status"], "ok")
        self.assertIn(result["assessment"], {"SETUP_INTERESSANTE_DA_APPROFONDIRE", "OSSERVARE", "ATTENDERE / RISCHIO_ELEVATO"})
        self.assertGreater(result["observations"], 60)

    def test_official_news_parser_and_crypto_classification(self):
        xml = '<rss><channel><item><title>SEC warns about crypto asset fraud</title><link>https://www.sec.gov/example</link><pubDate>2026-12-02</pubDate></item></channel></rss>'
        items = parse_news_feed(xml, "SEC", "regulatory")
        self.assertEqual(len(items), 1)
        alert = classify_news(items[0])
        self.assertEqual(alert["asset_class"], "crypto")
        self.assertEqual(alert["severity"], "high")
        positive = {"title": "Federal Reserve Board announces termination of enforcement actions with a bank"}
        self.assertIsNone(classify_news(positive))
        generic = {"title": "ECB official discusses effective policy in an uncertain world"}
        self.assertIsNone(classify_news(generic))

    def test_paper_bet_open_and_settle(self):
        calls = []
        def fetch(url):
            calls.append(url)
            if "/odds" in url:
                return [ev("e1", [(1.55, 2.6), (1.50, 2.5), (1.58, 2.4), (1.75, 2.5)])]
            return [{"id": "e1", "completed": True, "scores": [{"name": "A", "score": "100"}, {"name": "B", "score": "90"}]}]
        ag = BasketballAgent(fetch=fetch, key="k", leagues=["basketball_nba"])
        r = ag.run(self.conn)
        self.assertEqual(r["opened"], 1)
        b = self.conn.execute("SELECT * FROM paper_bets").fetchone()
        self.assertEqual((b["selection"], b["odds"], b["stake"]), ("A [target>=1.69]", 1.75, 1.0))
        self.assertGreaterEqual(b["p_est"] * b["odds"] - 1, 0.03)
        self.assertEqual(ag.run(self.conn)["opened"], 0)  # nessun duplicato
        b = self.conn.execute("SELECT * FROM paper_bets").fetchone()
        self.assertEqual((b["status"], round(b["pnl"], 2)), ("won", 0.75))

    def test_market_github_issues_source_normalization(self):
        market = MarketResearchAgent(db_path="", request_delay_sec=0)
        class FakeResponse:
            def raise_for_status(self):
                return None
            def json(self):
                return {"items": [{
                    "title": "Need a better invoice reminder workflow",
                    "html_url": "https://github.com/example/project/issues/42",
                    "body": "Small agencies still use a spreadsheet and manual process; building a SaaS tool could help",
                    "created_at": "2026-12-02T10:00:00Z",
                    "comments": 7,
                }]}
        class FakeSession:
            def __init__(self):
                self.calls = 0
            def get(self, *args, **kwargs):
                self.calls += 1
                return FakeResponse()
        market._session = FakeSession()
        items = market._fetch_github_issues()
        self.assertEqual(len(items), len(market.GITHUB_ISSUE_QUERIES))
        self.assertEqual(items[0]["_market_source"], "github_issues")
        candidate = market._candidate_from_external(items[0], "github_issues", 1796200000)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate["source"], "github_issues")
        self.assertEqual(candidate["evidence_level"], "demand_signal")

    def test_market_stackexchange_source_normalization(self):
        market = MarketResearchAgent(db_path="", request_delay_sec=0)
        class FakeResponse:
            def raise_for_status(self):
                return None
            def json(self):
                return {"items": [{
                    "title": "How can I automate a repetitive invoice workflow?",
                    "link": "https://stackoverflow.com/questions/123/example",
                    "body": "<p>We use a manual process and spreadsheet; looking for a tool.</p>",
                    "creation_date": 1796200000,
                    "answer_count": 4,
                }]}
        class FakeSession:
            def get(self, *args, **kwargs):
                return FakeResponse()
        market._session = FakeSession()
        items = market._fetch_stackexchange_questions()
        self.assertEqual(len(items), len(market.STACKEXCHANGE_QUERIES))
        self.assertEqual(items[0]["_market_source"], "stackoverflow")
        self.assertIn("manual process", items[0]["description"])

    def test_microtask_budget_and_profitability_screen(self):
        from backend.agents.microtasks import MicrotaskAgent
        agent = MicrotaskAgent(db_path=None)
        agent._rates = {"USD": 0.90, "GBP": 1.15, "EUR": 1.0}
        budget = agent._parse_budget("Fixed price $100 USD for transcription")
        self.assertEqual(budget[0], "USD")
        self.assertAlmostEqual(budget[2], 90.0)
        category = agent._classify("Need 30 minutes of audio transcription")
        self.assertEqual(category[0], "transcription")
        self.assertIsNone(agent._classify("video editing and PowerPoint design"))
        self.assertIsNotNone(agent._classify("proofread this product description"))
        self.assertIsNotNone(agent.EXCLUDE.search("employment certificate verification"))
        self.assertIsNotNone(agent.EXCLUDE.search("Grow US Social Media Following for Brand Accounts"))
        short_review, _ = agent._estimate_scope("transcription", "transcribe 10 minutes audio", 20, 900)
        long_review, _ = agent._estimate_scope("transcription", "transcribe 3 hours audio", 20, 900)
        self.assertGreater(long_review, short_review)
        economics = agent._economics(90.0, "Please transcribe the audio and proofread the result", 20, 900)
        self.assertEqual(economics["platform_fee_estimate_eur"], 9.0)
        self.assertEqual(economics["capital_balance_required_eur"], 18.0)
        self.assertIn(economics["decision"], {
            "NEEDS_DEMAND_EVIDENCE", "REJECT_OR_REDESIGN",
            "REWORK_TIME_OR_PRICE", "PILOT_WITH_APPROVAL"
        })
        self.assertGreater(economics["estimated_input_tokens"], 0)

    def test_product_factory_profiles_hospitality_market_signals(self):
        from backend.agents.product_factory import infer_product_profile
        profile = infer_product_profile({
            "title": "Airbnb host guest check-in cleaning turnover checklist",
            "niche": "Hospitality", "evidence_level": "demand_signal",
        })
        self.assertEqual(profile["product_profile"], "hospitality_operations")
        self.assertIn("case vacanza", profile["buyer_segment"])
        self.assertGreaterEqual(profile["product_fit_score"], 50)
        self.assertEqual(profile["product_validation_status"], "hypothesis_unvalidated")

    def test_product_factory_keeps_generic_signal_unvalidated(self):
        from backend.agents.product_factory import infer_product_profile
        profile = infer_product_profile({"title": "SaaS MRR and one-time payments", "niche": "Web"})
        self.assertEqual(profile["product_fit_score"], 0)
        self.assertEqual(profile["product_validation_status"], "insufficient_product_specificity")

    def test_market_and_automation_and_throttle(self):
        tmp = tempfile.mkdtemp()
        market = MarketResearchAgent(db_path=os.path.join(tmp, "market.db"), product_output_dir=os.path.join(tmp, "products"))
        market._fetch_hits = lambda query, min_ts: [
            {"title": "SaaS MRR paying customers", "url": "http://x", "points": 50, "objectID": "1"}
        ]
        market._fetch_devto_articles = lambda: []
        market._fetch_rss_items = lambda: []
        market._fetch_github_issues = lambda: []
        market._fetch_stackexchange_questions = lambda: []
        class MarketTestAdapter:
            name = "market"
            interval_min = 1440
            def run(self):
                return market.run()
        out = os.path.join(tmp, "r.md")
        agents = [MarketTestAdapter(), AutomationAgent(out)]
        cycle = run_cycle(self.conn, agents)
        if "market" not in cycle:
            last = self.conn.execute("SELECT msg FROM logs WHERE agent='market' ORDER BY id DESC LIMIT 1").fetchone()
            self.fail("Market agent did not run: " + (last["msg"] if last else "no diagnostic log"))
        self.assertEqual(cycle["market"]["new"], 1)
        draft = cycle["market"]["product_draft"]
        self.assertEqual(draft["status"], "draft_unpublished")
        self.assertTrue(os.path.exists(os.path.join(draft["path"], "payhip_listing.md")))
        self.assertIn("Report APS", open(out).read())
        self.assertNotIn("market", run_cycle(self.conn, agents))  # throttle 24h

if __name__ == "__main__":
    unittest.main()

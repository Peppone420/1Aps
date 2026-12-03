import os
import unittest
from unittest.mock import patch
from backend.agents.gemini_builder import GeminiProductBuilder


class GeminiMarketBudgetTests(unittest.TestCase):
    def test_api_key_alone_does_not_enable_market_ai(self):
        with patch.dict(os.environ, {}, clear=True):
            builder = GeminiProductBuilder(api_key="test-key")
            self.assertFalse(builder.enabled)

    def test_market_ai_requires_explicit_opt_in_and_budget_rates(self):
        env = {
            "APS_MARKET_AI_ENABLED": "true",
            "APS_MARKET_MAX_AI_COST_EUR": "0.02",
            "GEMINI_INPUT_EUR_PER_MILLION_TOKENS": "0.1",
            "GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS": "0.4",
        }
        with patch.dict(os.environ, env, clear=True):
            self.assertTrue(GeminiProductBuilder(api_key="test-key").enabled)

    def test_preflight_cost_uses_full_output_allowance(self):
        cost = GeminiProductBuilder.estimate_preflight_cost(
            "x" * 400, 1000, 1.0, 2.0
        )
        self.assertAlmostEqual(cost, (100 * 1.0 + 1000 * 2.0) / 1_000_000)

    def test_non_positive_budget_or_unpriced_tokens_disables_ai(self):
        env = {
            "APS_MARKET_AI_ENABLED": "true",
            "APS_MARKET_MAX_AI_COST_EUR": "0.02",
            "GEMINI_INPUT_EUR_PER_MILLION_TOKENS": "0",
            "GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS": "0.4",
        }
        with patch.dict(os.environ, env, clear=True):
            self.assertFalse(GeminiProductBuilder(api_key="test-key").enabled)


if __name__ == "__main__":
    unittest.main()

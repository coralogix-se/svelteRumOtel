from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from agents.topology import COORDINATOR_PROMPT
from demo_insights import (
    FLAG_LARGE_PROMPTS,
    FLAG_LONG_CONVERSATIONS,
    FLAG_TRUNCATED_RESPONSES,
    TRUNCATION_MAX_OUTPUT_TOKENS,
    coordinator_system_prompt,
    insight_enabled,
    max_output_tokens,
    normalize_demo_insight_flags,
    normalize_finish_reason_for_insights,
)


class DemoInsightsTests(unittest.TestCase):
    def test_normalize_demo_insight_flags(self):
        self.assertEqual(
            normalize_demo_insight_flags(
                ["large-prompts", "LONG_CONVERSATIONS", "nope", "truncated_responses"]
            ),
            frozenset(
                {
                    FLAG_LARGE_PROMPTS,
                    FLAG_LONG_CONVERSATIONS,
                    FLAG_TRUNCATED_RESPONSES,
                }
            ),
        )

    def test_insight_enabled_from_request_flags(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DEMO_INSIGHT_LARGE_PROMPTS", None)
            self.assertTrue(
                insight_enabled(FLAG_LARGE_PROMPTS, [FLAG_LARGE_PROMPTS])
            )
            self.assertFalse(insight_enabled(FLAG_LARGE_PROMPTS, []))

    def test_insight_enabled_from_env(self):
        with patch.dict(os.environ, {"DEMO_INSIGHT_LARGE_PROMPTS": "true"}):
            self.assertTrue(insight_enabled(FLAG_LARGE_PROMPTS, []))

    def test_large_prompt_appendix(self):
        with patch.dict(os.environ, {"DEMO_INSIGHT_LARGE_PROMPTS": "true"}):
            padded = coordinator_system_prompt(COORDINATOR_PROMPT)
            self.assertGreater(len(padded), len(COORDINATOR_PROMPT))
            self.assertIn("Operating notes", padded)

    def test_max_output_tokens_truncation_demo(self):
        with patch.dict(os.environ, {"DEMO_INSIGHT_TRUNCATED_RESPONSES": "1"}):
            self.assertEqual(max_output_tokens(1024), TRUNCATION_MAX_OUTPUT_TOKENS)

    def test_finish_reason_maps_max_tokens_to_length(self):
        with patch.dict(os.environ, {"DEMO_INSIGHT_TRUNCATED_RESPONSES": "yes"}):
            self.assertEqual(
                normalize_finish_reason_for_insights("max_tokens"), "length"
            )
        with patch.dict(os.environ, {"DEMO_INSIGHT_TRUNCATED_RESPONSES": ""}, clear=False):
            os.environ.pop("DEMO_INSIGHT_TRUNCATED_RESPONSES", None)
            self.assertEqual(
                normalize_finish_reason_for_insights("max_tokens", request_flags=[]),
                "max_tokens",
            )
            self.assertEqual(
                normalize_finish_reason_for_insights(
                    "max_tokens", request_flags=[FLAG_TRUNCATED_RESPONSES]
                ),
                "length",
            )


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock

from genai_telemetry import (
    enrich_genai_span_attributes,
    extract_user_id_from_headers,
    stamp_finish_reason_on_span,
    stamp_genai_user,
)


class GenAiTelemetryTests(unittest.TestCase):
    def test_extract_user_id_from_headers(self):
        headers = {"x-cx-user-id": "demo-vega-k7", "content-type": "application/json"}
        self.assertEqual(extract_user_id_from_headers(headers), "demo-vega-k7")

    def test_stamp_genai_user_sets_dashboard_keys(self):
        span = MagicMock()
        span.is_recording.return_value = True
        stamp_genai_user(span, "demo-orion-m3")
        span.set_attribute.assert_any_call("gen_ai.request.user", "demo-orion-m3")
        span.set_attribute.assert_any_call("enduser.id", "demo-orion-m3")
        span.set_attribute.assert_any_call("user.id", "demo-orion-m3")

    def test_stamp_finish_reason_on_span(self):
        span = MagicMock()
        span.is_recording.return_value = True
        stamp_finish_reason_on_span(span, "tool_use")
        span.set_attribute.assert_any_call("gen_ai.completion.0.finish_reason", "tool_use")
        span.set_attribute.assert_any_call("gen_ai.response.finish_reasons", "tool_use")

    def test_enrich_genai_span_attributes_from_output_messages(self):
        output = json.dumps(
            [
                {
                    "role": "assistant",
                    "parts": [{"type": "tool_call", "name": "calculator"}],
                    "finish_reason": "tool_use",
                }
            ]
        )
        enriched = enrich_genai_span_attributes({"gen_ai.output.messages": output})
        self.assertEqual(enriched["gen_ai.completion.0.finish_reason"], "tool_use")
        self.assertEqual(enriched["gen_ai.response.finish_reasons"], "tool_use")

    def test_enrich_tool_definitions_adds_parameters_per_tool(self):
        definitions = [
            {
                "name": "calculator",
                "description": "Evaluate a precise arithmetic expression.",
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "expression": {
                                "type": "string",
                                "description": 'Arithmetic expression such as "19 * 23 + 7".',
                            }
                        },
                        "required": ["expression"],
                    }
                },
            },
            {
                "name": "convert_units",
                "description": "Convert length, mass, or temperature between common units.",
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "value": {"type": "number", "description": "Numeric quantity."},
                            "from_unit": {"type": "string", "description": "Source unit."},
                            "to_unit": {"type": "string", "description": "Destination unit."},
                        },
                        "required": ["value", "from_unit", "to_unit"],
                    }
                },
            },
        ]
        enriched = enrich_genai_span_attributes(
            {"gen_ai.tool.definitions": json.dumps(definitions)}
        )
        parsed = json.loads(enriched["gen_ai.tool.definitions"])
        calc_params = json.loads(parsed[0]["parameters"])
        convert_params = json.loads(parsed[1]["parameters"])
        self.assertIn("expression", calc_params["properties"])
        self.assertNotIn("value", calc_params["properties"])
        self.assertIn("value", convert_params["properties"])
        self.assertIn("from_unit", convert_params["properties"])
        self.assertIn("to_unit", convert_params["properties"])

        request_tools = json.loads(enriched["gen_ai.request.tools"])
        self.assertEqual(len(request_tools), 2)
        self.assertEqual(request_tools[0]["function"]["name"], "calculator")
        self.assertIn("expression", request_tools[0]["function"]["parameters"]["properties"])

    def test_enrich_execute_tool_parameters_from_json_schema(self):
        schema = {
            "type": "object",
            "properties": {
                "timezone_name": {
                    "type": "string",
                    "description": "IANA timezone (default UTC).",
                }
            },
        }
        enriched = enrich_genai_span_attributes(
            {
                "gen_ai.operation.name": "execute_tool",
                "gen_ai.tool.name": "get_current_time",
                "gen_ai.tool.json_schema": json.dumps(schema),
            }
        )
        params = json.loads(enriched["gen_ai.tool.parameters"])
        self.assertIn("timezone_name", params["properties"])


if __name__ == "__main__":
    unittest.main()

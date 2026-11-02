from __future__ import annotations

import os
import unittest

os.environ.setdefault("OTEL_SDK_DISABLED", "true")

from agents.utility_tools import (
    UTILITY_TOOLS,
    convert_measurement,
    evaluate_expression,
    get_current_time,
)


def _tool_name(tool) -> str:
    name = getattr(tool, "tool_name", None)
    if name:
        return name
    spec = getattr(tool, "tool_spec", None)
    if isinstance(spec, dict) and spec.get("name"):
        return spec["name"]
    return getattr(tool, "__name__", str(tool))


def _invoke_tool(tool, *args, **kwargs) -> str:
    """Call a Strands @tool function whether or not the wrapper needs keywords."""
    wrapped = getattr(tool, "__wrapped__", None)
    if callable(wrapped):
        result = wrapped(*args, **kwargs)
    else:
        try:
            result = tool(*args, **kwargs)
        except TypeError:
            result = tool(**kwargs)
    if isinstance(result, dict):
        content = result.get("content") or []
        if content and isinstance(content[0], dict) and "text" in content[0]:
            return str(content[0]["text"])
        return str(result)
    return str(result)


class UtilityMathTests(unittest.TestCase):
    def test_evaluate_expression_basic(self):
        self.assertEqual(evaluate_expression("19 * 23 + 7"), 444.0)
        self.assertEqual(evaluate_expression("144 / 12"), 12.0)
        self.assertEqual(evaluate_expression("sqrt(144)"), 12.0)

    def test_evaluate_expression_rejects_names(self):
        with self.assertRaises(ValueError):
            evaluate_expression("__import__('os').system('id')")


class UtilityConvertTests(unittest.TestCase):
    def test_temperature(self):
        self.assertAlmostEqual(convert_measurement(72, "F", "C"), 22.222222, places=4)

    def test_length(self):
        self.assertAlmostEqual(convert_measurement(5, "kilometers", "miles"), 3.106855, places=4)

    def test_mass(self):
        self.assertAlmostEqual(convert_measurement(1, "kg", "lb"), 2.2046226, places=4)


class UtilityToolRegistryTests(unittest.TestCase):
    def test_utility_tools_exported(self):
        names = {_tool_name(t) for t in UTILITY_TOOLS}
        self.assertEqual(names, {"calculator", "get_current_time", "convert_units"})


class UtilityTimeTests(unittest.TestCase):
    def test_get_current_time_utc_format(self):
        text = _invoke_tool(get_current_time, timezone_name="UTC")
        self.assertIn("UTC", text)
        self.assertRegex(text, r"\d{4}-\d{2}-\d{2}T")


if __name__ == "__main__":
    unittest.main()

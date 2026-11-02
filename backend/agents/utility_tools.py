"""Deterministic utility tools for multi-tool Strands demos.

These are ordinary function tools (not specialist agents). They mirror the
pattern real apps use: a coordinator that can call calculators, clocks, and
unit converters alongside higher-level specialists.
"""

from __future__ import annotations

import ast
import math
import operator
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from strands import tool

_SAFE_BINOPS: dict[type, object] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_SAFE_UNARY: dict[type, object] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_SAFE_FUNCS: dict[str, object] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "ceil": math.ceil,
    "floor": math.floor,
}

# Canonical unit → (family, factor_to_base). Temperatures handled separately.
_LENGTH = {
    "m": 1.0,
    "meter": 1.0,
    "meters": 1.0,
    "km": 1000.0,
    "kilometer": 1000.0,
    "kilometers": 1000.0,
    "cm": 0.01,
    "centimeter": 0.01,
    "centimeters": 0.01,
    "mm": 0.001,
    "mi": 1609.344,
    "mile": 1609.344,
    "miles": 1609.344,
    "ft": 0.3048,
    "foot": 0.3048,
    "feet": 0.3048,
    "in": 0.0254,
    "inch": 0.0254,
    "inches": 0.0254,
}
_MASS = {
    "kg": 1.0,
    "kilogram": 1.0,
    "kilograms": 1.0,
    "g": 0.001,
    "gram": 0.001,
    "grams": 0.001,
    "lb": 0.45359237,
    "lbs": 0.45359237,
    "pound": 0.45359237,
    "pounds": 0.45359237,
    "oz": 0.028349523125,
    "ounce": 0.028349523125,
    "ounces": 0.028349523125,
}
_TEMP = {"c", "celsius", "f", "fahrenheit", "k", "kelvin"}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp):
        op = _SAFE_BINOPS.get(type(node.op))
        if op is None:
            raise ValueError("unsupported operator")
        return float(op(_eval_node(node.left), _eval_node(node.right)))  # type: ignore[operator]
    if isinstance(node, ast.UnaryOp):
        op = _SAFE_UNARY.get(type(node.op))
        if op is None:
            raise ValueError("unsupported unary operator")
        return float(op(_eval_node(node.operand)))  # type: ignore[operator]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = _SAFE_FUNCS.get(node.func.id)
        if fn is None or node.keywords:
            raise ValueError("unsupported function")
        args = [_eval_node(a) for a in node.args]
        return float(fn(*args))  # type: ignore[operator]
    raise ValueError("unsupported expression")


def evaluate_expression(expression: str) -> float:
    """Safely evaluate a numeric expression (no names / attributes / imports)."""
    tree = ast.parse(expression.strip(), mode="eval")
    return _eval_node(tree.body)


def _normalize_unit(unit: str) -> str:
    return unit.strip().lower().replace("°", "").replace("degrees ", "").replace("degree ", "")


def _temp_to_c(value: float, unit: str) -> float:
    u = _normalize_unit(unit)
    if u in {"c", "celsius"}:
        return value
    if u in {"f", "fahrenheit"}:
        return (value - 32.0) * 5.0 / 9.0
    if u in {"k", "kelvin"}:
        return value - 273.15
    raise ValueError(f"unsupported temperature unit: {unit}")


def _temp_from_c(value_c: float, unit: str) -> float:
    u = _normalize_unit(unit)
    if u in {"c", "celsius"}:
        return value_c
    if u in {"f", "fahrenheit"}:
        return value_c * 9.0 / 5.0 + 32.0
    if u in {"k", "kelvin"}:
        return value_c + 273.15
    raise ValueError(f"unsupported temperature unit: {unit}")


def convert_measurement(value: float, from_unit: str, to_unit: str) -> float:
    """Convert length, mass, or temperature between supported units."""
    src = _normalize_unit(from_unit)
    dst = _normalize_unit(to_unit)
    if src in _TEMP or dst in _TEMP:
        if src not in _TEMP or dst not in _TEMP:
            raise ValueError("temperature conversions require both units to be C/F/K")
        return _temp_from_c(_temp_to_c(value, src), dst)
    if src in _LENGTH and dst in _LENGTH:
        return value * _LENGTH[src] / _LENGTH[dst]
    if src in _MASS and dst in _MASS:
        return value * _MASS[src] / _MASS[dst]
    raise ValueError(f"cannot convert {from_unit} to {to_unit}")


@tool(name="calculator", description="Evaluate a precise arithmetic expression.")
def calculator(expression: str) -> str:
    """Evaluate a math expression using +, -, *, /, //, %, **, and sqrt/abs/round/min/max/ceil/floor.

    Args:
        expression: Arithmetic expression such as "19 * 23 + 7" or "sqrt(144)".
    """
    try:
        result = evaluate_expression(expression)
    except Exception as exc:  # noqa: BLE001 — surface clean tool errors to the model
        return f"calculator error: {exc}"
    if result == int(result):
        return str(int(result))
    return f"{result:.10g}"


@tool(name="get_current_time", description="Return the current date and time for a timezone.")
def get_current_time(timezone_name: str = "UTC") -> str:
    """Return the current wall-clock time.

    Args:
        timezone_name: IANA timezone (default UTC). Examples: UTC, America/Los_Angeles, Europe/London.
    """
    name = (timezone_name or "UTC").strip() or "UTC"
    try:
        tz = timezone.utc if name.upper() == "UTC" else ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return f"get_current_time error: unknown timezone '{name}'"
    now = datetime.now(tz)
    return now.strftime("%Y-%m-%dT%H:%M:%S%z") + f" ({name})"


@tool(name="convert_units", description="Convert length, mass, or temperature between common units.")
def convert_units(value: float, from_unit: str, to_unit: str) -> str:
    """Convert a measurement between units.

    Args:
        value: Numeric quantity to convert.
        from_unit: Source unit (e.g. miles, km, lb, kg, F, C).
        to_unit: Destination unit.
    """
    try:
        result = convert_measurement(float(value), from_unit, to_unit)
    except Exception as exc:  # noqa: BLE001
        return f"convert_units error: {exc}"
    if abs(result - round(result)) < 1e-9:
        pretty = str(int(round(result)))
    else:
        pretty = f"{result:.6g}"
    return f"{value} {from_unit} = {pretty} {to_unit}"


UTILITY_TOOLS = [calculator, get_current_time, convert_units]

"""Promptfoo custom Python assertion for executing generated SQL against SQLite.

Implemented with Python standard library only so it works consistently whether
Promptfoo invokes the project .venv or the system Python interpreter.
"""

from __future__ import annotations

import math
import re
import sqlite3
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "saas_metrics.db"

_FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|VACUUM|PRAGMA)\b",
    flags=re.IGNORECASE,
)


def _strip_sql_fences(text: str) -> str:
    cleaned = (text or "").strip()
    fence_match = re.match(
        r"^```(?:sql|sqlite)?\s*\n(.*?)\n```$",
        cleaned,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if fence_match:
        cleaned = fence_match.group(1).strip()
    return cleaned


def _strip_leading_comments(sql: str) -> str:
    s = sql.lstrip()
    while True:
        if s.startswith("--"):
            newline = s.find("\n")
            s = "" if newline == -1 else s[newline + 1 :].lstrip()
        elif s.startswith("/*"):
            end = s.find("*/")
            if end == -1:
                break
            s = s[end + 2 :].lstrip()
        else:
            break
    return s


def _validate_read_only_sql(sql: str) -> tuple[bool, str]:
    if not sql:
        return False, "Model returned empty SQL output."

    trimmed = _strip_leading_comments(sql).rstrip(";").strip()
    if not trimmed:
        return False, "SQL contained only comments or whitespace."

    if ";" in trimmed:
        return False, "Multiple SQL statements are not allowed."

    upper_start = trimmed.split(None, 1)[0].upper()
    if upper_start not in {"SELECT", "WITH"}:
        return False, f"Only read-only SELECT/WITH queries are allowed (got {upper_start!r})."

    forbidden = _FORBIDDEN_SQL_PATTERN.search(trimmed)
    if forbidden:
        return False, f"Forbidden SQL keyword detected: {forbidden.group(1).upper()}."

    return True, trimmed


def _values_match(actual: Any, expected: Any, tolerance: float) -> bool:
    if expected is None:
        return actual is None
    if actual is None:
        return False

    if isinstance(expected, bool) or isinstance(actual, bool):
        return bool(actual) is bool(expected)

    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return math.isclose(
            float(actual),
            float(expected),
            rel_tol=1e-6,
            abs_tol=tolerance,
        )

    if isinstance(expected, str):
        return str(actual).strip() == expected.strip()

    if isinstance(expected, (list, tuple)) and isinstance(actual, (list, tuple)):
        if len(actual) != len(expected):
            return False
        return all(
            _values_match(a_item, e_item, tolerance)
            for a_item, e_item in zip(actual, expected)
        )

    return actual == expected


def get_assert(output: str, context: dict[str, Any]) -> dict[str, Any]:
    """Execute generated SQL against SQLite and compare against expected_value."""
    vars_dict = (context or {}).get("vars", {}) or {}
    if "expected_value" not in vars_dict:
        return {
            "pass": False,
            "score": 0.0,
            "reason": "Test case is missing required var 'expected_value'.",
        }

    expected = vars_dict["expected_value"]
    tolerance = float(vars_dict.get("tolerance", 0.01))
    db_path = Path(vars_dict.get("db_path") or DEFAULT_DB_PATH).resolve()

    raw_sql = _strip_sql_fences(output)
    is_valid, sql_or_error = _validate_read_only_sql(raw_sql)
    if not is_valid:
        return {
            "pass": False,
            "score": 0.0,
            "reason": f"{sql_or_error} | Output: {output!r}",
        }

    if not db_path.exists():
        return {
            "pass": False,
            "score": 0.0,
            "reason": f"SQLite database not found at {db_path}.",
        }

    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute(sql_or_error).fetchall()
    except sqlite3.Error as exc:
        return {
            "pass": False,
            "score": 0.0,
            "reason": f"SQLite execution error: {exc} | SQL: {sql_or_error}",
        }
    finally:
        conn.close()

    # Multi-row / list expected value handling
    if isinstance(expected, list):
        if expected and not isinstance(expected[0], (list, tuple)):
            if any(len(r) != 1 for r in rows):
                return {
                    "pass": False,
                    "score": 0.0,
                    "reason": (
                        f"Expected 1-column list {expected!r}, got multi-column rows "
                        f"{rows[:5]!r} | SQL: {sql_or_error}"
                    ),
                }
            actual_val: Any = [r[0] for r in rows]
        else:
            actual_val = [list(r) for r in rows]

        passed = _values_match(actual_val, expected, tolerance)
        return {
            "pass": passed,
            "score": 1.0 if passed else 0.0,
            "reason": (
                f"Matched expected list ({len(expected)} items)."
                if passed
                else f"Expected {expected!r}, got {actual_val!r} | SQL: {sql_or_error}"
            ),
        }

    # Scalar expected value handling (1 row x 1 column)
    if len(rows) == 0:
        return {
            "pass": False,
            "score": 0.0,
            "reason": f"Expected scalar {expected!r}, but query returned 0 rows | SQL: {sql_or_error}",
        }

    if len(rows) != 1 or len(rows[0]) != 1:
        return {
            "pass": False,
            "score": 0.0,
            "reason": (
                f"Expected a single scalar value ({expected!r}), but query returned "
                f"{len(rows)} rows x {len(rows[0])} cols (preview: {rows[:3]!r}) "
                f"| SQL: {sql_or_error}"
            ),
        }

    actual = rows[0][0]
    passed = _values_match(actual, expected, tolerance)
    return {
        "pass": passed,
        "score": 1.0 if passed else 0.0,
        "reason": (
            f"Exact match: got {actual!r} (expected {expected!r})."
            if passed
            else f"Mismatch: expected {expected!r}, got {actual!r} | SQL: {sql_or_error}"
        ),
    }

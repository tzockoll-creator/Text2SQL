"""Promptfoo custom Python provider wrapping the baseline raw-schema NL2SQL agent."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.agent import DEFAULT_DB_PATH, generate_sql


def call_api(
    prompt: str,
    options: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Promptfoo provider entrypoint returning generated raw SQL and token usage."""
    config = (options or {}).get("config", {}) or {}
    model = config.get("model")
    db_path = config.get("db_path") or DEFAULT_DB_PATH

    try:
        result = generate_sql(
            question=prompt,
            db_path=db_path,
            model=model,
        )
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}

    usage = result["token_usage"]
    return {
        "output": result["sql"],
        "tokenUsage": {
            "prompt": usage["prompt"],
            "completion": usage["completion"],
            "total": usage["total"],
        },
    }

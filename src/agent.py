"""Minimal baseline NL2SQL agent using raw SQLite table schemas and Gemini."""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = REPO_ROOT / "data" / "saas_metrics.db"
DEFAULT_MODEL = "gemini-2.5-flash"

# Load environment variables from repository root .env (even when invoked from evals/)
load_dotenv(REPO_ROOT / ".env")

SYSTEM_PROMPT = (
    "You are a SQLite SQL expert. Given the raw SQLite table schemas below and a "
    "natural-language business question, write a single valid SQLite SELECT query "
    "that answers the question.\n"
    "Rules:\n"
    "- Return ONLY the raw SQL query with no markdown fences, no commentary, and no explanation.\n"
    "- Use only tables and columns present in the provided schema.\n"
    "- Return a single column and single row when the question asks for a single metric or entity."
)


def get_raw_schema(db_path: str | Path = DEFAULT_DB_PATH) -> str:
    """Extract raw CREATE TABLE DDL statements directly from SQLite sqlite_master."""
    path = Path(db_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"SQLite database not found: {path}")

    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT sql
            FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()
    finally:
        conn.close()

    return "\n\n".join(f"{row[0].strip()};" for row in rows if row[0])


def strip_sql_fences(text: str) -> str:
    """Remove accidental markdown code fences around a generated SQL query."""
    cleaned = text.strip()
    fence_match = re.match(
        r"^```(?:sql|sqlite)?\s*\n(.*?)\n```$",
        cleaned,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if fence_match:
        cleaned = fence_match.group(1).strip()
    return cleaned


def generate_sql(
    question: str,
    db_path: str | Path = DEFAULT_DB_PATH,
    model: str | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Generate raw SQL for a natural-language question using raw SQLite schemas.

    Returns:
        {
            "sql": str,
            "token_usage": {"prompt": int, "completion": int, "total": int},
            "model": str,
        }
    """
    schema_ddl = get_raw_schema(db_path)
    model_name = model or os.getenv("GEMINI_MODEL", DEFAULT_MODEL)

    if client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise EnvironmentError(
                "GEMINI_API_KEY is not set. Add it to your environment or .env file."
            )
        client = genai.Client(api_key=api_key)

    user_prompt = (
        f"Database Schema:\n{schema_ddl}\n\n"
        f"Question:\n{question.strip()}\n\n"
        "SQL:"
    )

    response = client.models.generate_content(
        model=model_name,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.0,
        ),
    )

    raw_text = response.text or ""
    sql = strip_sql_fences(raw_text)

    usage = getattr(response, "usage_metadata", None)
    prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
    completion_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
    total_tokens = int(
        getattr(usage, "total_token_count", 0) or (prompt_tokens + completion_tokens)
    )

    return {
        "sql": sql,
        "token_usage": {
            "prompt": prompt_tokens,
            "completion": completion_tokens,
            "total": total_tokens,
        },
        "model": model_name,
    }


def main() -> None:
    if len(sys.argv) < 2:
        print('Usage: python -m src.agent "Your natural-language question"')
        sys.exit(1)

    question = " ".join(sys.argv[1:])
    result = generate_sql(question)
    print(result["sql"])
    print(f"\n-- token_usage: {result['token_usage']} (model={result['model']})")


if __name__ == "__main__":
    main()

# Text2SQL (`semantic-nl2sql-evals`)

An end-to-end Natural Language to SQL (NL2SQL) evaluation harness built on **SQLite**, **Google Gemini (`google-genai`)**, and **Promptfoo**.

This repository establishes a reproducible **raw-schema baseline** against a realistic B2B SaaS database packed with enterprise analytics edge cases—making it easy to benchmark raw DDL prompting against semantic layers, business-metric definitions, and improved agents.

---

## Project Structure

```text
.
├── data/
│   ├── seed_db.py             # Deterministic generator for saas_metrics.db (seed=42)
│   └── saas_metrics.db        # Pre-seeded SQLite database (4 tables, 100% synthetic)
├── src/
│   ├── __init__.py
│   └── agent.py               # Minimal NL2SQL agent (raw SQLite DDL + Gemini + token usage)
├── evals/
│   ├── promptfooconfig.yaml   # Promptfoo config wiring provider, assertion, and tests
│   ├── provider.py            # Custom Python provider exposing call_api()
│   ├── assert_sql.py          # Read-only SQLite execution assertion (get_assert)
│   └── tests.yaml             # 10 starter test cases verified against saas_metrics.db
├── .env.example               # Template for GEMINI_API_KEY and GEMINI_MODEL
├── .gitignore
└── requirements.txt
```

---

## SaaS Database & Enterprise Edge Cases

`data/seed_db.py` deterministically builds `data/saas_metrics.db` with **4 relational tables**:

| Table | Rows | Key Columns |
| --- | ---: | --- |
| `accounts` | 40 | `account_id`, `company_name`, `industry`, `segment`, `region`, `status`, `created_at`, `churned_at` |
| `subscriptions` | 46 | `subscription_id`, `account_id`, `plan_name`, `billing_cycle`, `seat_count`, `mrr_amount`, `currency`, `status`, `started_at`, `ended_at` |
| `invoices` | 269 | `invoice_id`, `account_id`, `subscription_id`, `invoice_date`, `due_date`, `subtotal_amount`, `discount_amount`, `tax_amount`, `currency`, `usd_exchange_rate`, `status` |
| `usage_events` | 1,325 | `event_id`, `account_id`, `event_date`, `feature_name`, `event_count`, `compute_credits` |

### Baked-In Analytics Edge Cases
- **Churned, paused, and trial accounts**: 8 churned accounts (with historical subscriptions, invoices, and usage events), 3 paused, and 3 trial accounts alongside 26 active accounts. Active accounts also retain historical `cancelled` subscriptions from plan upgrades.
- **Refunded, voided, open, and uncollectible invoices**: 48 `refunded`/`void` invoices plus `open` and `uncollectible` rows mixed with `paid` invoices.
- **`NULL` discount values**: 162 invoices have `discount_amount IS NULL` (distinct from explicit `0.0` discounts). Naive `SUM(subtotal_amount - discount_amount)` silently drops NULL rows unless `COALESCE(discount_amount, 0)` is used.
- **Multi-currency rows**: Subscriptions and invoices span `USD` (`1.00`), `EUR` (`1.10`), and `GBP` (`1.25`), with 101 non-USD invoices requiring currency isolation or `usd_exchange_rate` normalization.

---

## Quick Start

### Prerequisites
- Python 3.11+
- Node.js 18+ (`npx` for running Promptfoo)
- A Google Gemini API key (`GEMINI_API_KEY`)

### 1. Create the Virtual Environment & Install Dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```
> Note: On macOS/Linux, update `pythonExecutable` in `evals/promptfooconfig.yaml` to `../.venv/bin/python` (or export `PROMPTFOO_PYTHON=../.venv/bin/python`).

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and add your Gemini API key:

```powershell
Copy-Item .env.example .env
```

```dotenv
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-2.5-flash
```

### 3. (Optional) Re-Seed the SQLite Database
`data/saas_metrics.db` is already included and deterministic. To regenerate it at any time:

```powershell
.\.venv\Scripts\python.exe data/seed_db.py
```

### 4. Test the Baseline Agent via CLI
```powershell
.\.venv\Scripts\python.exe -m src.agent "How many accounts currently have an active status?"
```

---

## Running Promptfoo Evaluations

Run the 10-case starter suite from the `evals/` directory:

```powershell
cd evals
npx promptfoo@latest eval
npx promptfoo@latest view
```

### How Evaluation Works
1. **Provider (`evals/provider.py`)** calls `src/agent.py:generate_sql()`, which injects only raw SQLite `CREATE TABLE` DDL into Gemini and returns raw SQL plus `tokenUsage` (`prompt`, `completion`, `total`).
2. **Assertion (`evals/assert_sql.py`)** strips any markdown fences, validates that the output is a single read-only `SELECT`/`WITH` query, executes it against `data/saas_metrics.db` in SQLite read-only URI mode (`mode=ro`), and compares the result against `expected_value` from `evals/tests.yaml` (with `0.01` float tolerance for numeric metrics).

### Starter Test Suite (`evals/tests.yaml`)
1. Active account count (`accounts`)
2. Churned Enterprise account count (`accounts`)
3. Active USD Monthly Recurring Revenue (`subscriptions`)
4. Active EUR MRR for EMEA active accounts (`accounts` + `subscriptions`)
5. Net paid USD invoice revenue with `NULL` discount handling (`invoices`)
6. Total net paid revenue normalized to USD across all currencies (`invoices`)
7. Gross subtotal (USD-normalized) of refunded and voided invoices (`invoices`)
8. Paid invoice count with `discount_amount IS NULL` (`invoices`)
9. Total `ai_copilot` usage events across currently active accounts (`usage_events` + `accounts`)
10. Top revenue-generating account by net paid USD revenue (`accounts` + `invoices`)

---

## Safety Notes
- Never commit `.env` or API keys (`.gitignore` excludes `.env`, `.env.*`, `*.pem`, `*.key`, `.venv/`, and `.promptfoo/`).
- `evals/assert_sql.py` enforces both static read-only query checks and SQLite read-only URI mode so model-generated SQL cannot modify the database.

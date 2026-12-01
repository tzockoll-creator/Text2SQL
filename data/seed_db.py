"""Deterministic generator for the SaaS metrics SQLite database (data/saas_metrics.db).

Creates 4 relational tables:
  - accounts
  - subscriptions
  - invoices
  - usage_events

Deliberately bakes in enterprise analytics edge cases:
  1. Churned, paused, and trial accounts (with historical subscriptions, invoices, and usage)
  2. Refunded, void, open, and uncollectible invoices alongside paid invoices
  3. NULL discount_amount values (distinct from 0.0) to catch missing COALESCE() bugs
  4. Multi-currency rows (USD, EUR, GBP) with explicit usd_exchange_rate values
"""

from __future__ import annotations

import datetime as dt
import random
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "saas_metrics.db"

FX_RATES: dict[str, float] = {
    "USD": 1.00,
    "EUR": 1.10,
    "GBP": 1.25,
}

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE accounts (
    account_id INTEGER PRIMARY KEY,
    company_name TEXT NOT NULL,
    industry TEXT NOT NULL,
    segment TEXT NOT NULL CHECK (segment IN ('Enterprise', 'Mid-Market', 'SMB')),
    region TEXT NOT NULL CHECK (region IN ('NA', 'EMEA', 'APAC')),
    status TEXT NOT NULL CHECK (status IN ('active', 'churned', 'paused', 'trial')),
    created_at TEXT NOT NULL,
    churned_at TEXT
);

CREATE TABLE subscriptions (
    subscription_id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    plan_name TEXT NOT NULL CHECK (plan_name IN ('Starter', 'Growth', 'Enterprise')),
    billing_cycle TEXT NOT NULL CHECK (billing_cycle IN ('monthly', 'annual')),
    seat_count INTEGER NOT NULL,
    mrr_amount REAL NOT NULL,
    currency TEXT NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    status TEXT NOT NULL CHECK (status IN ('active', 'cancelled', 'past_due', 'trialing')),
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE invoices (
    invoice_id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    subscription_id INTEGER NOT NULL REFERENCES subscriptions(subscription_id),
    invoice_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    subtotal_amount REAL NOT NULL,
    discount_amount REAL,
    tax_amount REAL NOT NULL,
    currency TEXT NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP')),
    usd_exchange_rate REAL NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('paid', 'refunded', 'void', 'open', 'uncollectible'))
);

CREATE TABLE usage_events (
    event_id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    event_date TEXT NOT NULL,
    feature_name TEXT NOT NULL CHECK (
        feature_name IN ('api_call', 'report_export', 'ai_copilot', 'sso_login', 'webhook_delivery')
    ),
    event_count INTEGER NOT NULL,
    compute_credits REAL NOT NULL
);

CREATE INDEX idx_accounts_status ON accounts(status);
CREATE INDEX idx_subscriptions_account ON subscriptions(account_id);
CREATE INDEX idx_subscriptions_status ON subscriptions(status);
CREATE INDEX idx_invoices_account ON invoices(account_id);
CREATE INDEX idx_invoices_status ON invoices(status);
CREATE INDEX idx_invoices_date ON invoices(invoice_date);
CREATE INDEX idx_usage_account ON usage_events(account_id);
CREATE INDEX idx_usage_feature ON usage_events(feature_name);
"""

# 40 deterministic realistic B2B SaaS accounts:
# (company_name, industry, segment, region, status, created_at, churned_at, currency)
ACCOUNT_SPECS: list[tuple[str, str, str, str, str, str, str | None, str]] = [
    # Anchor Enterprise active accounts (NA / USD)
    ("Apex Global Systems", "FinTech", "Enterprise", "NA", "active", "2024-02-10", None, "USD"),
    ("Vanguard Cloud Corp", "SaaS", "Enterprise", "NA", "active", "2024-03-15", None, "USD"),
    ("Summit Health Analytics", "HealthTech", "Enterprise", "NA", "active", "2024-04-01", None, "USD"),
    ("Meridian Logistics Group", "Logistics", "Enterprise", "NA", "active", "2024-05-20", None, "USD"),
    ("Ironclad Cyber Defense", "Security", "Enterprise", "NA", "active", "2024-06-11", None, "USD"),
    ("Northstar Retail Holdings", "Retail", "Enterprise", "NA", "active", "2024-07-08", None, "USD"),
    # Enterprise active accounts (EMEA / EUR & GBP)
    ("NordicPay AB", "FinTech", "Enterprise", "EMEA", "active", "2024-03-22", None, "EUR"),
    ("RheinTech Manufacturing", "Logistics", "Enterprise", "EMEA", "active", "2024-05-03", None, "EUR"),
    ("Thames Capital Partners", "FinTech", "Enterprise", "EMEA", "active", "2024-06-19", None, "GBP"),
    ("Alba BioLabs Ltd", "HealthTech", "Enterprise", "EMEA", "active", "2024-08-14", None, "GBP"),
    # Enterprise active accounts (APAC / USD)
    ("Pacific Quant AI", "AI", "Enterprise", "APAC", "active", "2024-04-28", None, "USD"),
    ("Sakura Commerce Group", "Retail", "Enterprise", "APAC", "active", "2024-09-05", None, "USD"),
    # Mid-Market active accounts (mixed regions & currencies)
    ("BluePeak Data Labs", "AI", "Mid-Market", "NA", "active", "2024-06-02", None, "USD"),
    ("Harborline Freight", "Logistics", "Mid-Market", "NA", "active", "2024-07-17", None, "USD"),
    ("Clearview MedTech", "HealthTech", "Mid-Market", "NA", "active", "2024-08-21", None, "USD"),
    ("Beacon Commerce Co", "Retail", "Mid-Market", "NA", "active", "2024-10-04", None, "USD"),
    ("Veridian Workflow", "SaaS", "Mid-Market", "EMEA", "active", "2024-07-30", None, "EUR"),
    ("Solstice Energy Tech", "SaaS", "Mid-Market", "EMEA", "active", "2024-09-12", None, "EUR"),
    ("Crownbridge Insurance", "FinTech", "Mid-Market", "EMEA", "active", "2024-10-18", None, "GBP"),
    ("Kestrel Cloud APAC", "SaaS", "Mid-Market", "APAC", "active", "2024-11-01", None, "USD"),
    # SMB active accounts
    ("Brightleaf Studios", "SaaS", "SMB", "NA", "active", "2024-11-15", None, "USD"),
    ("Cinder AI Tools", "AI", "SMB", "NA", "active", "2025-01-09", None, "USD"),
    ("Atlas Berlin GmbH", "SaaS", "SMB", "EMEA", "active", "2024-12-03", None, "EUR"),
    ("Lumen Works UK", "Retail", "SMB", "EMEA", "active", "2025-01-20", None, "GBP"),
    ("Orbit Metrics SG", "AI", "SMB", "APAC", "active", "2025-02-02", None, "USD"),
    ("DeltaPulse Labs", "HealthTech", "SMB", "NA", "active", "2025-02-14", None, "USD"),
    # Churned accounts (Enterprise, Mid-Market, SMB across regions)
    ("Obsidian Financial", "FinTech", "Enterprise", "NA", "churned", "2024-01-12", "2025-08-31", "USD"),
    ("EuroFreight Dynamics", "Logistics", "Enterprise", "EMEA", "churned", "2024-02-18", "2025-10-15", "EUR"),
    ("Sterling Health Systems", "HealthTech", "Enterprise", "EMEA", "churned", "2024-04-09", "2025-11-30", "GBP"),
    ("Redwood Analytics", "AI", "Mid-Market", "NA", "churned", "2024-05-11", "2025-09-20", "USD"),
    ("Cobalt Retail EU", "Retail", "Mid-Market", "EMEA", "churned", "2024-06-25", "2025-07-31", "EUR"),
    ("Driftwood SaaS", "SaaS", "SMB", "NA", "churned", "2024-08-04", "2025-06-30", "USD"),
    ("Zenith Apps AU", "SaaS", "SMB", "APAC", "churned", "2024-09-19", "2025-12-10", "USD"),
    ("Copperline Digital", "Retail", "SMB", "EMEA", "churned", "2024-10-08", "2025-10-31", "GBP"),
    # Paused accounts
    ("Silverlake Biotech", "HealthTech", "Mid-Market", "NA", "paused", "2024-07-14", None, "USD"),
    ("Fjord Robotics AS", "AI", "Mid-Market", "EMEA", "paused", "2024-08-29", None, "EUR"),
    ("Pinecrest Retail", "Retail", "SMB", "NA", "paused", "2024-11-22", None, "USD"),
    # Trial accounts
    ("Helios Quantum AI", "AI", "Enterprise", "NA", "trial", "2026-02-18", None, "USD"),
    ("Bavaria Mobility GmbH", "Logistics", "Mid-Market", "EMEA", "trial", "2026-02-25", None, "EUR"),
    ("Nimbus DevTools", "SaaS", "SMB", "APAC", "trial", "2026-03-01", None, "USD"),
]

FEATURES = [
    ("api_call", 0.02),
    ("report_export", 0.15),
    ("ai_copilot", 0.50),
    ("sso_login", 0.01),
    ("webhook_delivery", 0.03),
]


def _add_months(date_str: str, months: int) -> str:
    year, month, day = map(int, date_str.split("-"))
    total_months = (year * 12 + (month - 1)) + months
    new_year = total_months // 12
    new_month = (total_months % 12) + 1
    # Keep day within 1..28 for clean monthly billing dates
    new_day = min(day, 28)
    return f"{new_year:04d}-{new_month:02d}-{new_day:02d}"


def _add_days(date_str: str, days: int) -> str:
    d = dt.date.fromisoformat(date_str) + dt.timedelta(days=days)
    return d.isoformat()


def seed_database(db_path: Path = DB_PATH) -> dict[str, int]:
    """Create and populate the deterministic SaaS SQLite database."""
    rng = random.Random(42)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        cur = conn.cursor()

        # 1. Insert accounts
        account_meta: dict[int, dict[str, object]] = {}
        for idx, spec in enumerate(ACCOUNT_SPECS, start=1):
            company, industry, segment, region, status, created_at, churned_at, currency = spec
            cur.execute(
                """
                INSERT INTO accounts (
                    account_id, company_name, industry, segment, region,
                    status, created_at, churned_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (idx, company, industry, segment, region, status, created_at, churned_at),
            )
            account_meta[idx] = {
                "company_name": company,
                "segment": segment,
                "region": region,
                "status": status,
                "created_at": created_at,
                "churned_at": churned_at,
                "currency": currency,
            }

        # 2. Insert subscriptions (including upgrade history & edge statuses)
        sub_id = 0
        subscriptions_meta: list[dict[str, object]] = []

        for acc_id, meta in account_meta.items():
            segment = str(meta["segment"])
            status = str(meta["status"])
            currency = str(meta["currency"])
            created_at = str(meta["created_at"])
            churned_at = meta["churned_at"]

            # Give select active Enterprise/Mid-Market accounts a historical cancelled subscription
            # (simulating a plan upgrade from Growth -> Enterprise or Starter -> Growth)
            if status == "active" and acc_id in {1, 2, 7, 9, 13, 17}:
                sub_id += 1
                old_plan = "Growth" if segment == "Enterprise" else "Starter"
                old_seats = 40 if segment == "Enterprise" else 15
                old_mrr = 2400.00 if segment == "Enterprise" else 450.00
                upgrade_date = _add_months(created_at, 6)
                cur.execute(
                    """
                    INSERT INTO subscriptions (
                        subscription_id, account_id, plan_name, billing_cycle,
                        seat_count, mrr_amount, currency, status, started_at, ended_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sub_id,
                        acc_id,
                        old_plan,
                        "monthly",
                        old_seats,
                        old_mrr,
                        currency,
                        "cancelled",
                        created_at,
                        upgrade_date,
                    ),
                )
                subscriptions_meta.append(
                    {
                        "subscription_id": sub_id,
                        "account_id": acc_id,
                        "mrr_amount": old_mrr,
                        "currency": currency,
                        "status": "cancelled",
                        "started_at": created_at,
                        "ended_at": upgrade_date,
                        "billing_cycle": "monthly",
                    }
                )
                current_start = upgrade_date
            else:
                current_start = created_at

            # Primary/current subscription
            sub_id += 1
            if segment == "Enterprise":
                plan_name = "Enterprise"
                seats = 220 if acc_id == 1 else rng.choice([80, 100, 120, 150, 180])
                # Make Apex Global Systems clearly #1 in revenue
                mrr_amount = 18500.00 if acc_id == 1 else float(rng.choice([6500, 8000, 9500, 11000, 12500]))
                billing_cycle = rng.choice(["annual", "monthly"])
            elif segment == "Mid-Market":
                plan_name = "Growth"
                seats = rng.choice([25, 35, 45, 60])
                mrr_amount = float(rng.choice([1800, 2200, 2800, 3400]))
                billing_cycle = rng.choice(["monthly", "annual"])
            else:
                plan_name = "Starter"
                seats = rng.choice([5, 10, 15, 20])
                mrr_amount = float(rng.choice([290, 450, 600, 850]))
                billing_cycle = "monthly"

            if status == "active":
                # Make one active SMB account past_due to test subscriptions.status = 'active'
                sub_status = "past_due" if acc_id == 26 else "active"
                ended_at = None
            elif status == "churned":
                sub_status = "cancelled"
                ended_at = str(churned_at)
            elif status == "paused":
                sub_status = "past_due"
                ended_at = None
            else:  # trial
                sub_status = "trialing"
                ended_at = None

            cur.execute(
                """
                INSERT INTO subscriptions (
                    subscription_id, account_id, plan_name, billing_cycle,
                    seat_count, mrr_amount, currency, status, started_at, ended_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sub_id,
                    acc_id,
                    plan_name,
                    billing_cycle,
                    seats,
                    mrr_amount,
                    currency,
                    sub_status,
                    current_start,
                    ended_at,
                ),
            )
            subscriptions_meta.append(
                {
                    "subscription_id": sub_id,
                    "account_id": acc_id,
                    "mrr_amount": mrr_amount,
                    "currency": currency,
                    "status": sub_status,
                    "started_at": current_start,
                    "ended_at": ended_at,
                    "billing_cycle": billing_cycle,
                }
            )

        # 3. Insert invoices (spanning 2025-01 through 2026-03)
        #    Edge cases: NULL discount_amount (~60%), explicit 0.0 discount (~10%),
        #    positive discount (~30%), refunded/void/open/uncollectible statuses, multi-currency.
        invoice_id = 0
        billing_months = [
            "2025-01-01",
            "2025-02-01",
            "2025-03-01",
            "2025-04-01",
            "2025-05-01",
            "2025-06-01",
            "2025-07-01",
            "2025-08-01",
            "2025-09-01",
            "2025-10-01",
            "2025-11-01",
            "2025-12-01",
            "2026-01-01",
            "2026-02-01",
            "2026-03-01",
        ]

        for sub in subscriptions_meta:
            if sub["status"] == "trialing":
                continue

            acc_id = int(sub["account_id"])
            s_id = int(sub["subscription_id"])
            mrr = float(sub["mrr_amount"])
            currency = str(sub["currency"])
            fx_rate = FX_RATES[currency]
            started_at = str(sub["started_at"])
            ended_at = sub["ended_at"]
            acc_status = str(account_meta[acc_id]["status"])

            # Pick ~6-8 invoice dates within subscription active window so DB stays ~300 rows
            eligible_months = [
                m
                for m in billing_months
                if m >= started_at[:7] + "-01"
                and (ended_at is None or m <= str(ended_at))
            ]
            # Sample every other month (always keeping recent months) to land ~280-330 realistic invoices
            selected_months = eligible_months[::2]
            if not selected_months and eligible_months:
                selected_months = [eligible_months[0]]

            for inv_date in selected_months:
                invoice_id += 1
                due_date = _add_days(inv_date, 30)
                subtotal = round(mrr, 2)

                # Discount distribution: 60% NULL, 10% explicit 0.0, 30% positive discount
                roll = rng.random()
                if roll < 0.60:
                    discount: float | None = None
                elif roll < 0.70:
                    discount = 0.0
                else:
                    pct = rng.choice([0.05, 0.10, 0.15])
                    discount = round(subtotal * pct, 2)

                net_for_tax = subtotal - (discount or 0.0)
                tax_rate = 0.08 if currency == "USD" else (0.19 if currency == "EUR" else 0.20)
                tax_amount = round(net_for_tax * tax_rate, 2)

                # Invoice status distribution with realistic enterprise edge cases
                status_roll = rng.random()
                if inv_date == "2026-03-01" and status_roll < 0.45:
                    inv_status = "open"
                elif acc_status == "paused" and status_roll < 0.35:
                    inv_status = "uncollectible"
                elif acc_id == 1:
                    # Keep Apex Global mostly paid (with 1 refunded invoice for realism)
                    inv_status = "refunded" if inv_date == "2025-07-01" else "paid"
                else:
                    if status_roll < 0.74:
                        inv_status = "paid"
                    elif status_roll < 0.84:
                        inv_status = "refunded"
                    elif status_roll < 0.92:
                        inv_status = "void"
                    elif status_roll < 0.96:
                        inv_status = "open"
                    else:
                        inv_status = "uncollectible"

                cur.execute(
                    """
                    INSERT INTO invoices (
                        invoice_id, account_id, subscription_id, invoice_date, due_date,
                        subtotal_amount, discount_amount, tax_amount,
                        currency, usd_exchange_rate, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        invoice_id,
                        acc_id,
                        s_id,
                        inv_date,
                        due_date,
                        subtotal,
                        discount,
                        tax_amount,
                        currency,
                        fx_rate,
                        inv_status,
                    ),
                )

        # 4. Insert usage_events (~1,200 rows across active, churned, paused, and trial accounts)
        event_id = 0
        usage_dates = [
            "2025-03-15",
            "2025-05-15",
            "2025-07-15",
            "2025-09-15",
            "2025-11-15",
            "2026-01-15",
            "2026-02-15",
            "2026-03-10",
        ]

        for acc_id, meta in account_meta.items():
            segment = str(meta["segment"])
            created_at = str(meta["created_at"])
            churned_at = meta["churned_at"]

            scale = 5 if segment == "Enterprise" else (2 if segment == "Mid-Market" else 1)

            for u_date in usage_dates:
                if u_date < created_at:
                    continue
                if churned_at is not None and u_date > str(churned_at):
                    continue

                for feature_name, credit_per_event in FEATURES:
                    event_id += 1
                    base_count = rng.randint(20, 150) * scale
                    credits = round(base_count * credit_per_event, 2)
                    cur.execute(
                        """
                        INSERT INTO usage_events (
                            event_id, account_id, event_date, feature_name,
                            event_count, compute_credits
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (event_id, acc_id, u_date, feature_name, base_count, credits),
                    )

        conn.commit()

        counts = {
            "accounts": cur.execute("SELECT COUNT(*) FROM accounts").fetchone()[0],
            "subscriptions": cur.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0],
            "invoices": cur.execute("SELECT COUNT(*) FROM invoices").fetchone()[0],
            "usage_events": cur.execute("SELECT COUNT(*) FROM usage_events").fetchone()[0],
            "churned_accounts": cur.execute(
                "SELECT COUNT(*) FROM accounts WHERE status = 'churned'"
            ).fetchone()[0],
            "refunded_or_void_invoices": cur.execute(
                "SELECT COUNT(*) FROM invoices WHERE status IN ('refunded', 'void')"
            ).fetchone()[0],
            "null_discount_invoices": cur.execute(
                "SELECT COUNT(*) FROM invoices WHERE discount_amount IS NULL"
            ).fetchone()[0],
            "non_usd_invoices": cur.execute(
                "SELECT COUNT(*) FROM invoices WHERE currency != 'USD'"
            ).fetchone()[0],
        }
        return counts
    finally:
        conn.close()


if __name__ == "__main__":
    summary = seed_database()
    print(f"Seeded {DB_PATH}")
    for key, value in summary.items():
        print(f"  {key}: {value}")

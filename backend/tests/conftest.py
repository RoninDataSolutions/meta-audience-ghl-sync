"""
Test env + DB fixtures.

Env vars are set first (before any backend imports) so config.py loads
cleanly. DB fixtures rely on a separate test database:

    postgresql://syncuser:syncpass@ghl-meta-postgres:5432/ghl_meta_sync_test

You can override with TEST_DATABASE_URL. The DB is truncated between
DB-backed tests; tables are created on first use.
"""
import os

# ── env (must precede any backend import) ──────────────────────────────────
os.environ.setdefault("GHL_API_KEY", "test-ghl-key")
os.environ.setdefault("GHL_LOCATION_ID", "test-location-id")
os.environ.setdefault("GHL_LOCATION_NAME", "Test Location")
os.environ.setdefault("META_ACCESS_TOKEN", "test-meta-token")
os.environ.setdefault("META_AD_ACCOUNT_ID", "123456789")
os.environ.setdefault("META_BUSINESS_ID", "987654321")
os.environ.setdefault("CLAUDE_API_KEY", "test-claude-key")
os.environ.setdefault("POSTGRES_HOST", "localhost")
os.environ.setdefault("POSTGRES_USER", "test")
os.environ.setdefault("POSTGRES_PASSWORD", "test")

# DB-backed tests: override POSTGRES_DB so config.Settings.DATABASE_URL
# (a @property composed from POSTGRES_*) points at the test database.
# Setting DATABASE_URL directly does NOT work — pydantic doesn't bind env
# vars to @property values, so the override is silently ignored and tests
# run against production. Learned the hard way 2026-05-17.
os.environ["POSTGRES_DB"] = os.environ.get("TEST_POSTGRES_DB", "ghl_meta_sync_test")

# ── fixtures ────────────────────────────────────────────────────────────────
import pytest


@pytest.fixture(scope="session")
def engine():
    """Session-wide engine pointed at the test DB; create_all once."""
    from database import engine as test_engine, Base
    import models  # noqa: F401 — registers models with Base.metadata

    # SAFETY: hard-fail if the engine is pointing at anything that doesn't
    # look like a test database. Per the 2026-05-17 incident, an env var
    # misconfiguration silently routed truncates to production.
    db_name = test_engine.url.database or ""
    if "test" not in db_name.lower():
        raise RuntimeError(
            f"Refusing to run DB-backed tests: engine database is {db_name!r}, "
            f"which doesn't contain 'test'. Set TEST_POSTGRES_DB or check conftest."
        )

    Base.metadata.create_all(bind=test_engine)
    yield test_engine


# Tables we touch in tests. Truncated together to keep ordering simple.
_TRUNCATE_TABLES = [
    "stripe_transactions",
    "contact_ltv",
    "matched_conversions",
    "contact_identity_map",
    "campaign_performance",
    "ad_creatives",
    "adset_audiences",
    "ltv_cohort_snapshots",
    "sync_contacts",
    "sync_runs",
    "sync_configs",
]


@pytest.fixture
def db(engine):
    """
    Function-scoped session. Truncates affected tables before the test so
    each test starts from a clean slate.
    """
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy import text

    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = SessionLocal()

    # truncate (cascade in case fkeys are added later)
    table_list = ", ".join(_TRUNCATE_TABLES)
    session.execute(text(f"TRUNCATE TABLE {table_list} RESTART IDENTITY CASCADE"))
    session.commit()

    try:
        yield session
    finally:
        session.rollback()
        session.close()

"""Test-wide configuration.

Pins the suite to a local database regardless of what ``.env`` holds. Once
``.env`` points at Supabase — which it does as soon as anyone sets up
deployment — an unpinned suite runs every assertion over the network against
the production database. That is slow enough to stop being run and dangerous
enough that it should not be possible by accident.

This must happen before ``lighthouse.core.db`` is imported, since the engine is
created at module import from the cached settings. pytest loads conftest first,
so setting the environment here is early enough.

**The suite runs against its own database, `lighthouse_test`, not the real one.**
It used to default to `lighthouse` -- the same database holding every ingested
posting. Isolation then rested on each test remembering to roll back, request-
level tests committed real rows, and tests that queried postings globally kept
asserting against 30,000 live rows. Only three tests genuinely needed market
data, and they now seed their own.

The test database provisions itself: created if missing, pgvector enabled, and
migrated to head at the start of every run. The upgrade is a no-op when current,
and it is what stops the next migration from breaking the suite with a missing
column on a database nobody remembered to upgrade.
"""

import os

TEST_DATABASE_URL = os.environ.get(
    "LIGHTHOUSE_TEST_DATABASE_URL", "postgresql+psycopg://localhost/lighthouse_test"
)
os.environ["LIGHTHOUSE_DATABASE_URL"] = TEST_DATABASE_URL


def _provision_test_database(url: str) -> None:
    """Create and migrate the test database. Refuses to touch anything else."""
    from pathlib import Path

    import psycopg
    from sqlalchemy.engine import make_url

    parsed = make_url(url)
    name = parsed.database or ""
    if "test" not in name:
        # The whole point is not to run against real data. A misconfigured
        # override pointing the suite at a real database stops here, loudly.
        raise RuntimeError(
            f"refusing to run the test suite against {name!r}: the database name "
            "must contain 'test'. Set LIGHTHOUSE_TEST_DATABASE_URL to a scratch database."
        )

    admin = parsed.set(database="postgres").render_as_string(hide_password=False)
    admin = admin.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(admin, autocommit=True) as conn:
        exists = conn.execute("select 1 from pg_database where datname = %s", (name,)).fetchone()
        if not exists:
            conn.execute(f'create database "{name}"')

    target = url.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(target, autocommit=True) as conn:
        conn.execute("create extension if not exists vector")

    from alembic.config import Config

    from alembic import command

    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(config, "head")


_provision_test_database(TEST_DATABASE_URL)

import uuid  # noqa: E402

import pytest  # noqa: E402

from lighthouse.core.config import get_settings  # noqa: E402

get_settings.cache_clear()


_SCRATCH_OPERATORS: list[uuid.UUID] = []


@pytest.fixture
def scratch_operator(monkeypatch):
    """Send this test's writes to an operator that exists nowhere else.

    Tests that go through the app rather than the service layer cannot be
    wrapped in a transaction the test controls — the request handler owns it and
    commits. So isolation has to be by identity instead: a throwaway ``user_id``
    nothing else can see.

    Handing out the id is all this does. The delete happens once for the whole
    run (below), because sweeping eleven tables after every request-level test
    took the suite from five seconds to thirty, and a suite that is slow enough
    to skip protects nothing.
    """
    settings = get_settings()
    scratch = uuid.uuid4()
    _SCRATCH_OPERATORS.append(scratch)
    monkeypatch.setattr(settings, "operator_id", scratch, raising=False)
    return scratch


@pytest.fixture(scope="session", autouse=True)
def _sweep_scratch_operators():
    """Delete everything the scratch operators wrote, once, at the end.

    Every personal table is swept rather than the ones today's tests happen to
    touch, so a table added next month is covered the day it is added rather
    than the day someone notices the orphans. Children before parents, so a
    foreign key never blocks it.

    Until this existed each suite run left one committed row per write endpoint
    behind in whatever database the suite was pointed at — invisible,
    individually harmless, and unbounded.
    """
    yield

    if not _SCRATCH_OPERATORS:
        return

    from sqlalchemy import delete

    from lighthouse.core.db import SessionLocal
    from lighthouse.core.models import Base

    with SessionLocal() as session:
        for table in reversed(Base.metadata.sorted_tables):
            if "user_id" in table.c:
                session.execute(
                    delete(table).where(table.c.user_id.in_(_SCRATCH_OPERATORS))
                )
        session.commit()

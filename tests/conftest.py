"""Two databases for the tests: a small one built from fixtures, and the full one when it is on disk."""

import json
import sqlite3

import pytest

from engine.config import DB_PATH, DIST_DIR
from engine.rebuild import FIXTURES, load_demo, reconcile


@pytest.fixture(scope="session")
def demo():
    """Eighteen companies cut from real filings. No network and no dependence on facts.db."""
    conn = sqlite3.connect(":memory:")
    load_demo(conn)
    reconcile(conn, FIXTURES / "face_anchor.csv")
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def full():
    if not DB_PATH.exists():
        pytest.skip("facts.db is not here. Run make build to include the full-sample tests.")
    conn = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def site():
    return json.loads((DIST_DIR / "site.json").read_text(encoding="utf-8"))


def pytest_sessionstart(session):
    from engine.snapshot import restore
    restore()

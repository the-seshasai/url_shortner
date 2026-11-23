import pytest

from shortener.core import db, repo


@pytest.fixture(scope="module", autouse=True)
def pool():
    db.open_pool()
    yield
    with db.pool.connection() as conn:
        conn.execute("DELETE FROM url_mappings WHERE short_code LIKE 'zz-test-%'")
    db.close_pool()


def test_next_id_increases():
    assert repo.next_id() < repo.next_id()


def test_insert_then_duplicate_rejected():
    assert repo.insert_mapping("zz-test-dup", "https://example.com", None, True) is True
    assert repo.insert_mapping("zz-test-dup", "https://example.com/2", None, True) is False


def test_get_stats_returns_row():
    repo.insert_mapping("zz-test-stats", "https://example.com/x", None, True)
    row = repo.get_stats("zz-test-stats")
    assert row["long_url"] == "https://example.com/x"
    assert row["click_count"] == 0


def test_missing_code_returns_none():
    assert repo.get_stats("zz-test-nope") is None
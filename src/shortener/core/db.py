from psycopg_pool import ConnectionPool

from shortener.core.config import get_settings

SCHEMA = """
CREATE SEQUENCE IF NOT EXISTS url_id_seq START 1;

CREATE TABLE IF NOT EXISTS url_mappings (
    short_code  TEXT PRIMARY KEY,
    long_url    TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ,
    click_count BIGINT NOT NULL DEFAULT 0,
    is_custom   BOOLEAN NOT NULL DEFAULT FALSE
);
"""

pool: ConnectionPool | None = None


def open_pool() -> None:
    global pool
    pool = ConnectionPool(get_settings().database_url, min_size=1, max_size=10, open=True)
    pool.wait()
    with pool.connection() as conn:
        conn.execute(SCHEMA)


def close_pool() -> None:
    global pool
    if pool is not None:
        pool.close()
        pool = None
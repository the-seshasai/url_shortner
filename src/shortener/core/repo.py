from datetime import datetime

from psycopg.rows import dict_row

from shortener.core import db


def next_id() -> int:
    with db.pool.connection() as conn:
        return conn.execute("SELECT nextval('url_id_seq')").fetchone()[0]


def insert_mapping(
    code: str, long_url: str, expires_at: datetime | None, is_custom: bool
) -> bool:
    """Insert a row. Returns False if the code already exists."""
    with db.pool.connection() as conn:
        row = conn.execute(
            """
            INSERT INTO url_mappings (short_code, long_url, expires_at, is_custom)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (short_code) DO NOTHING
            RETURNING short_code
            """,
            (code, long_url, expires_at, is_custom),
        ).fetchone()
        return row is not None


def get_stats(code: str) -> dict | None:
    with db.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT short_code, long_url, created_at, expires_at, click_count, is_custom
            FROM url_mappings WHERE short_code = %s
            """,
            (code,),
        )
        return cur.fetchone()
    
def get_target(code: str) -> dict | None:
    with db.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT long_url, expires_at FROM url_mappings WHERE short_code = %s",
            (code,),
        )
        return cur.fetchone()

def add_clicks(code: str, n: int) -> None:
    with db.pool.connection() as conn:
        conn.execute(
            "UPDATE url_mappings SET click_count = click_count + %s WHERE short_code = %s",
            (n, code),
        )
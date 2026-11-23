from datetime import UTC, datetime

from shortener.core import cache, repo

CACHE_TTL = 24 * 3600   # seconds


class NotFound(Exception):
    pass


class Expired(Exception):
    pass


def resolve(code: str) -> str:
    """Return the long URL for a code, and count the click."""
    key = f"url:{code}"
    url = cache.client.get(key)

    if url is None:                                   # cache miss → ask Postgres
        row = repo.get_target(code)
        if row is None:
            raise NotFound(code)

        now = datetime.now(UTC)
        expires_at = row["expires_at"]
        if expires_at is not None and expires_at <= now:
            raise Expired(code)

        url = row["long_url"]
        ttl = CACHE_TTL
        if expires_at is not None:
            ttl = min(ttl, int((expires_at - now).total_seconds()))
        if ttl > 0:
            cache.client.set(key, url, ex=ttl)

    cache.client.incr(f"clicks:{code}")               # buffered click count
    return url
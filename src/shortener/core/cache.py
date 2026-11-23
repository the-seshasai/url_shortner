import redis

from shortener.core.config import get_settings

client: redis.Redis | None = None


def open_cache() -> None:
    global client
    client = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)
    client.ping()   # fail at startup if Redis is unreachable


def close_cache() -> None:
    global client
    if client is not None:
        client.close()
        client = None
from shortener.core import cache, db, repo


def flush() -> int:
    total = 0
    for key in cache.client.scan_iter(match="clicks:*", count=100):
        n = cache.client.getdel(key)      # read + delete atomically
        if n is None:                     # another run got it first
            continue
        repo.add_clicks(key.removeprefix("clicks:"), int(n))
        total += int(n)
    return total


def main() -> None:
    db.open_pool()
    cache.open_cache()
    try:
        print(f"flushed {flush()} clicks")
    finally:
        cache.close_cache()
        db.close_pool()


if __name__ == "__main__":
    main()
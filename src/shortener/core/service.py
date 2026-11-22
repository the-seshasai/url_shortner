from datetime import datetime

from ffx import FF1

from shortener.core import repo
from shortener.core.codegen import make_code

MAX_ATTEMPTS = 5


class AliasTaken(Exception):
    """The requested custom alias already exists."""


class CodeGenerationFailed(Exception):
    """Could not find a free generated code after MAX_ATTEMPTS tries."""


def create_short_url(
    long_url: str,
    cipher: FF1,
    alias: str | None = None,
    expires_at: datetime | None = None,
) -> str:
    """Store the mapping and return the short code."""
    if alias is not None:
        if not repo.insert_mapping(alias, long_url, expires_at, is_custom=True):
            raise AliasTaken(alias)
        return alias

    for _ in range(MAX_ATTEMPTS):
        code = make_code(repo.next_id(), cipher)
        if repo.insert_mapping(code, long_url, expires_at, is_custom=False):
            return code

    raise CodeGenerationFailed()
import pytest

from shortener.core import db, repo, service
from shortener.core.codegen import make_cipher

CIPHER = make_cipher("2b7e151628aed2a6abf7158809cf4f3c")


@pytest.fixture(scope="module", autouse=True)
def pool():
    db.open_pool()
    yield
    db.close_pool()


def test_generated_code_is_7_chars_and_stored():
    code = service.create_short_url("https://example.com/a", CIPHER)
    assert len(code) == 7
    assert repo.get_stats(code) is not None


def test_two_submissions_get_different_codes():
    a = service.create_short_url("https://example.com/same", CIPHER)
    b = service.create_short_url("https://example.com/same", CIPHER)
    assert a != b


def test_custom_alias_works_then_conflicts():
    alias = "zz-test-service-alias"
    assert service.create_short_url("https://example.com/b", CIPHER, alias=alias) == alias
    with pytest.raises(service.AliasTaken):
        service.create_short_url("https://example.com/c", CIPHER, alias=alias)
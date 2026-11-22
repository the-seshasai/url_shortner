import pytest
from shortener.core.codegen import (
    ALPHABET, CODE_LEN, DOMAIN, counter_from_code, decode, encode, make_cipher, make_code,
)

KEY = "2b7e151628aed2a6abf7158809cf4f3c"
cipher = make_cipher(KEY)


def test_encode_and_decode_known_values():
    assert encode(0) == "0"
    assert encode(61) == "Z"
    assert encode(62) == "10"
    assert decode("10") == 62


def test_roundtrip_counter_to_code_and_back():
    for n in [0, 1, 2, 12345, 10**9, DOMAIN - 1]:
        assert counter_from_code(make_code(n, cipher), cipher) == n


def test_code_is_7_chars_from_alphabet():
    for n in range(1, 200):
        code = make_code(n, cipher)
        assert len(code) == CODE_LEN and set(code) <= set(ALPHABET)


def test_no_collisions_over_5000():
    assert len({make_code(n, cipher) for n in range(1, 5001)}) == 5000


def test_different_key_gives_different_code():
    other = make_cipher("00112233445566778899aabbccddeeff")
    assert make_code(1, cipher) != make_code(1, other)


def test_out_of_range_counter_is_rejected():
    with pytest.raises(ValueError):
        make_code(DOMAIN, cipher)
from ffx import FF1

ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
CODE_LEN = 7
DOMAIN = 62 ** CODE_LEN          # 3,521,614,606,208 possible codes


def encode(n: int) -> str:
    if n == 0:
        return ALPHABET[0]
    out = []
    while n:
        n, r = divmod(n, 62)
        out.append(ALPHABET[r])
    return "".join(reversed(out))


def decode(s: str) -> int:
    n = 0
    for ch in s:
        n = n * 62 + ALPHABET.index(ch)
    return n


def make_cipher(key_hex: str) -> FF1:
    return FF1(bytes.fromhex(key_hex))


def make_code(counter: int, cipher: FF1) -> str:
    scrambled = cipher.encrypt_int(counter, domain=DOMAIN)
    return encode(scrambled).rjust(CODE_LEN, "0")


def counter_from_code(code: str, cipher: FF1) -> int:     # for tests and debugging only
    return cipher.decrypt_int(decode(code), domain=DOMAIN)
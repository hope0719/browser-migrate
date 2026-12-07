"""纯标准库实现的 AES-128/256-CBC + PKCS#7。

Chromium 系浏览器在 macOS / Linux 上把密码库（Login Data）里的
``password_value`` 存成 ``v10`` + AES-CBC(PKCS#7) 的密文：

    key = PBKDF2-HMAC-SHA1(keychain_secret, b"saltysalt", 1003, 16)
    iv  = b" " * 16

这里不依赖 pycryptodome / cryptography，AES 由纯 Python 实现，
保证在任何一台只有 python3 的机器上都能跑。
"""

from __future__ import annotations

import hashlib
import secrets

__all__ = [
    "derive_key",
    "aes_cbc_encrypt",
    "aes_cbc_decrypt",
    "chromium_encrypt",
    "chromium_decrypt",
]

# ---------------------------------------------------------------- AES 表生成

def _init_sbox() -> tuple[list[int], list[int]]:
    """按定义生成 S-box（先求 GF(2^8) 乘法逆元，再做仿射变换）。"""
    sbox = [0] * 256
    p = q = 1
    while True:
        p = (p ^ (p << 1) ^ (0x1B if p & 0x80 else 0)) & 0xFF
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        q &= 0xFF
        rot = lambda n: ((q << n) | (q >> (8 - n))) & 0xFF
        sbox[p] = (q ^ rot(1) ^ rot(2) ^ rot(3) ^ rot(4) ^ 0x63) & 0xFF
        if p == 1:
            break
    sbox[0] = 0x63
    inv = [0] * 256
    for i, v in enumerate(sbox):
        inv[v] = i
    return sbox, inv


SBOX, INV_SBOX = _init_sbox()
RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36, 0x6C, 0xD8)


def _xtime(a: int) -> int:
    a <<= 1
    if a & 0x100:
        a ^= 0x11B
    return a & 0xFF


def _mul(a: int, b: int) -> int:
    out = 0
    for _ in range(8):
        if b & 1:
            out ^= a
        a = _xtime(a)
        b >>= 1
    return out


# ---------------------------------------------------------------- 密钥扩展

def _expand_key(key: bytes) -> tuple[list[list[int]], int]:
    nk = len(key) // 4
    if len(key) not in (16, 32):
        raise ValueError("只支持 AES-128 / AES-256 密钥")
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        temp = list(w[i - 1])
        if i % nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [SBOX[b] for b in temp]
            temp[0] ^= RCON[i // nk - 1]
        elif nk > 6 and i % nk == 4:
            temp = [SBOX[b] for b in temp]
        w.append([w[i - nk][j] ^ temp[j] for j in range(4)])
    return w, nr


def _add_round_key(s: list[int], w: list[list[int]], rnd: int) -> None:
    for c in range(4):
        for r in range(4):
            s[r + 4 * c] ^= w[rnd * 4 + c][r]


def _shift_rows(s: list[int]) -> None:
    for r in range(1, 4):
        row = [s[r + 4 * c] for c in range(4)]
        row = row[r:] + row[:r]
        for c in range(4):
            s[r + 4 * c] = row[c]


def _inv_shift_rows(s: list[int]) -> None:
    for r in range(1, 4):
        row = [s[r + 4 * c] for c in range(4)]
        row = row[-r:] + row[:-r]
        for c in range(4):
            s[r + 4 * c] = row[c]


def _mix_columns(s: list[int]) -> None:
    for c in range(4):
        a0, a1, a2, a3 = s[4 * c:4 * c + 4]
        s[4 * c + 0] = _mul(a0, 2) ^ _mul(a1, 3) ^ a2 ^ a3
        s[4 * c + 1] = a0 ^ _mul(a1, 2) ^ _mul(a2, 3) ^ a3
        s[4 * c + 2] = a0 ^ a1 ^ _mul(a2, 2) ^ _mul(a3, 3)
        s[4 * c + 3] = _mul(a0, 3) ^ a1 ^ a2 ^ _mul(a3, 2)


def _inv_mix_columns(s: list[int]) -> None:
    for c in range(4):
        a0, a1, a2, a3 = s[4 * c:4 * c + 4]
        s[4 * c + 0] = _mul(a0, 14) ^ _mul(a1, 11) ^ _mul(a2, 13) ^ _mul(a3, 9)
        s[4 * c + 1] = _mul(a0, 9) ^ _mul(a1, 14) ^ _mul(a2, 11) ^ _mul(a3, 13)
        s[4 * c + 2] = _mul(a0, 13) ^ _mul(a1, 9) ^ _mul(a2, 14) ^ _mul(a3, 11)
        s[4 * c + 3] = _mul(a0, 11) ^ _mul(a1, 13) ^ _mul(a2, 9) ^ _mul(a3, 14)


def _encrypt_block(block: bytes, w: list[list[int]], nr: int) -> bytes:
    s = list(block)
    _add_round_key(s, w, 0)
    for rnd in range(1, nr):
        s = [SBOX[b] for b in s]
        _shift_rows(s)
        _mix_columns(s)
        _add_round_key(s, w, rnd)
    s = [SBOX[b] for b in s]
    _shift_rows(s)
    _add_round_key(s, w, nr)
    return bytes(s)


def _decrypt_block(block: bytes, w: list[list[int]], nr: int) -> bytes:
    s = list(block)
    _add_round_key(s, w, nr)
    for rnd in range(nr - 1, 0, -1):
        _inv_shift_rows(s)
        s = [INV_SBOX[b] for b in s]
        _add_round_key(s, w, rnd)
        _inv_mix_columns(s)
    _inv_shift_rows(s)
    s = [INV_SBOX[b] for b in s]
    _add_round_key(s, w, 0)
    return bytes(s)


# ---------------------------------------------------------------- CBC + PKCS7

def _pkcs7_pad(data: bytes) -> bytes:
    pad = 16 - len(data) % 16
    return data + bytes([pad]) * pad


def _pkcs7_unpad(data: bytes) -> bytes:
    if not data or len(data) % 16:
        raise ValueError("密文长度不是 16 的整数倍")
    pad = data[-1]
    if not 1 <= pad <= 16 or data[-pad:] != bytes([pad]) * pad:
        raise ValueError("PKCS#7 填充损坏，密钥可能不匹配")
    return data[:-pad]


def aes_cbc_encrypt(key: bytes, data: bytes, iv: bytes) -> bytes:
    w, nr = _expand_key(key)
    data = _pkcs7_pad(data)
    out = bytearray()
    prev = iv
    for i in range(0, len(data), 16):
        block = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        prev = _encrypt_block(block, w, nr)
        out += prev
    return bytes(out)


def aes_cbc_decrypt(key: bytes, data: bytes, iv: bytes) -> bytes:
    w, nr = _expand_key(key)
    out = bytearray()
    prev = iv
    for i in range(0, len(data), 16):
        block = data[i:i + 16]
        plain = _decrypt_block(block, w, nr)
        out += bytes(a ^ b for a, b in zip(plain, prev))
        prev = block
    return _pkcs7_unpad(bytes(out))


# ---------------------------------------------------------------- Chromium 封装

_IV = b" " * 16
_SALT = b"saltysalt"
_ITERATIONS = 1003


def derive_key(secret: str | bytes, iterations: int = _ITERATIONS, length: int = 16) -> bytes:
    """由钥匙串里的 Safe Storage 口令派生 AES 密钥。"""
    if isinstance(secret, str):
        secret = secret.encode()
    return hashlib.pbkdf2_hmac("sha1", secret, _SALT, iterations, length)


def chromium_encrypt(key: bytes, plaintext: bytes) -> bytes:
    """产出 Chromium 可直接读取的 ``v10`` 密文。"""
    return b"v10" + aes_cbc_encrypt(key, plaintext, _IV)


def chromium_decrypt(key: bytes, blob: bytes) -> bytes:
    if not blob.startswith(b"v10"):
        raise ValueError(f"不支持的密文前缀: {blob[:3]!r}")
    return aes_cbc_decrypt(key, blob[3:], _IV)


def random_bytes(n: int) -> bytes:
    return secrets.token_bytes(n)

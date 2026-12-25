# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""AES-128-CBC, decrypting only, from the standard (FIPS 197): the printer
hands out its login that way, and Python has no AES of its own. For a few
hundred bytes at a time; not for keeping anything secret."""

from __future__ import annotations

from typing import List


def _times(a: int, b: int) -> int:
    """Multiplication in AES's field."""
    out = 0
    while b:
        if b & 1:
            out ^= a
        a = a << 1 ^ (0x11B if a & 0x80 else 0)
        b >>= 1
    return out


def _boxes() -> "tuple[List[int], List[int]]":
    # Each byte's inverse in the field, then the standard's bit mixing
    power, exp, log = 1, [0] * 255, [0] * 256
    for i in range(255):
        exp[i], log[power] = power, i
        power = _times(power, 3)
    box, back = [0] * 256, [0] * 256
    for x in range(256):
        inv = exp[-log[x] % 255] if x else 0
        s = 0x63
        for turn in range(5):
            s ^= (inv << turn | inv >> 8 - turn) & 0xFF
        box[x], back[s] = s, x
    return box, back


SBOX, BACK = _boxes()
BY = {k: [_times(x, k) for x in range(256)] for k in (9, 11, 13, 14)}


def _round_keys(key: bytes) -> List[bytes]:
    words = [key[i:i + 4] for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        w = words[-1]
        if i % 4 == 0:
            w = bytes(SBOX[b] for b in w[1:] + w[:1])
            w = bytes([w[0] ^ rcon]) + w[1:]
            rcon = _times(rcon, 2)
        words.append(bytes(a ^ b for a, b in zip(words[i - 4], w)))
    return [b"".join(words[i:i + 4]) for i in range(0, 44, 4)]


def _block(data: bytes, keys: List[bytes]) -> bytes:
    s = [a ^ b for a, b in zip(data, keys[10])]
    for n in range(9, -1, -1):
        # (the rows shifted back, the bytes put back)
        s = [BACK[s[(i - 4 * (i % 4)) % 16]] ^ keys[n][i]
             for i in range(16)]
        if n:
            s = [BY[14][s[c + r]] ^ BY[11][s[c + (r + 1) % 4]]
                 ^ BY[13][s[c + (r + 2) % 4]] ^ BY[9][s[c + (r + 3) % 4]]
                 for c in range(0, 16, 4) for r in range(4)]
    return bytes(s)


def decrypt_cbc(data: bytes, key: bytes, iv: bytes) -> bytes:
    """The text, its padding (PKCS #7) taken off. ValueError when it can't
    have been written with this key."""
    if len(key) != 16 or len(iv) != 16 or not data or len(data) % 16:
        raise ValueError("not AES-128-CBC")
    keys, out, last = _round_keys(key), bytearray(), iv
    for i in range(0, len(data), 16):
        block = data[i:i + 16]
        out += bytes(a ^ b for a, b in zip(_block(block, keys), last))
        last = block
    pad = out[-1]
    if not 1 <= pad <= 16 or out[-pad:] != bytes([pad]) * pad:
        raise ValueError("wrong key")
    return bytes(out[:-pad])

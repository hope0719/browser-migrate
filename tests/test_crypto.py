from __future__ import annotations

import unittest

from bmigrate import crypto


class CryptoTest(unittest.TestCase):
    def test_fips197_vector(self):
        """FIPS-197 附录 C.1 的 AES-128 标准向量。"""
        key = bytes(range(16))
        w, nr = crypto._expand_key(key)
        plain = bytes.fromhex("00112233445566778899aabbccddeeff")
        cipher = crypto._encrypt_block(plain, w, nr)
        self.assertEqual(cipher.hex(), "69c4e0d86a7b0430d8cdb78070b4c55a")
        self.assertEqual(crypto._decrypt_block(cipher, w, nr), plain)

    def test_sbox_anomaly(self):
        self.assertEqual(crypto.SBOX[0x00], 0x63)
        self.assertEqual(crypto.SBOX[0x53], 0xED)

    def test_cbc_roundtrip(self):
        key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
        iv = bytes(16)
        for length in (0, 1, 15, 16, 17, 100):
            data = bytes((i * 7) % 256 for i in range(length))
            self.assertEqual(crypto.aes_cbc_decrypt(key, crypto.aes_cbc_encrypt(key, data, iv), iv), data)

    def test_chromium_prefix_and_roundtrip(self):
        key = crypto.derive_key("some-safe-storage-secret")
        blob = crypto.chromium_encrypt(key, "p@ssw0rd 中文".encode())
        self.assertTrue(blob.startswith(b"v10"))
        self.assertEqual(crypto.chromium_decrypt(key, blob), "p@ssw0rd 中文".encode())

    def test_wrong_key_raises(self):
        blob = crypto.chromium_encrypt(crypto.derive_key("key-a"), b"secret")
        with self.assertRaises(ValueError):
            crypto.chromium_decrypt(crypto.derive_key("key-b"), blob)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest

from bmigrate import crypto, passwords

from . import helpers

SRC_SECRET = "quark-like-secret"
DST_SECRET = "tabbit-like-secret"


class PasswordsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = os.path.join(self.tmp.name, "src_logins")
        self.dst = os.path.join(self.tmp.name, "dst_logins")
        self.src_key = crypto.derive_key(SRC_SECRET)
        self.dst_key = crypto.derive_key(DST_SECRET)

    def tearDown(self):
        self.tmp.cleanup()

    def test_reencrypt_and_dedupe(self):
        helpers.make_logins(
            self.src,
            [("https://a.com/", "u1", "pa"), ("https://b.com/", "u2", "pb"), ("https://a.com/", "u1", "pa")],
            self.src_key,
        )
        helpers.make_logins(self.dst, [("https://a.com/", "u1", "pa")], self.dst_key)

        stats = passwords.merge(self.src, self.dst, self.src_key, self.dst_key)
        self.assertEqual(stats.added, 1)              # b.com
        self.assertEqual(stats.skipped_duplicate, 2)  # a.com + 源内重复
        self.assertEqual(stats.decrypt_failed, 0)

        # 目标库必须能用“目标自己的密钥”解开新条目
        entries = {(o, u): p for o, u, p in passwords.decrypt_all(self.dst, self.dst_key)}
        self.assertEqual(entries[("https://b.com/", "u2")], b"pb")

        # 用源密钥解目标库应当失败（说明确实重新加密了）
        with self.assertRaises(ValueError):
            crypto.chromium_decrypt(self.src_key, self._blob(self.dst, "https://b.com/"))

    def test_blacklisted_and_empty_are_skipped(self):
        helpers.make_logins(self.src, [], self.src_key)
        con = sqlite3.connect(self.src)
        con.execute(
            "insert into logins (origin_url, signon_realm, date_created, blacklisted_by_user,"
            " scheme, password_value) values ('https://never.com/', 'https://never.com/', 0, 1, 0, '')"
        )
        con.commit()
        con.close()

        helpers.make_logins(self.dst, [], self.dst_key)
        stats = passwords.merge(self.src, self.dst, self.src_key, self.dst_key)
        self.assertEqual(stats.added, 0)
        self.assertEqual(stats.skipped_empty, 1)

    def test_dry_run_writes_nothing(self):
        helpers.make_logins(self.src, [("https://a.com/", "u", "p")], self.src_key)
        helpers.make_logins(self.dst, [], self.dst_key)
        stats = passwords.merge(self.src, self.dst, self.src_key, self.dst_key, dry_run=True)
        self.assertEqual(stats.added, 1)
        self.assertEqual(passwords.decrypt_all(self.dst, self.dst_key), [])

    def test_count_encrypted_ignores_empty(self):
        helpers.make_logins(self.src, [("https://a.com/", "u", "p")], self.src_key)
        con = sqlite3.connect(self.src)
        try:
            con.execute(
                "insert into logins (origin_url, signon_realm, date_created, blacklisted_by_user,"
                " scheme, password_value)"
                " values ('https://never.com/', 'https://never.com/', 0, 1, 0, '')"
            )
            con.commit()
        finally:
            con.close()
        self.assertEqual(passwords.count_encrypted(self.src), 1)

    # ------------------------------------------------------------------
    def _blob(self, path: str, realm: str) -> bytes:
        con = sqlite3.connect(path)
        try:
            return con.execute(
                "select password_value from logins where signon_realm=?", (realm,)
            ).fetchone()[0]
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()

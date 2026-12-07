"""密码库（Login Data）跨浏览器搬运。

Chromium 的密码是“每个浏览器一把钥匙”的对称加密，不能直接复制文件，必须：
源库解密 → 目标库重新加密 → 按目标库的列结构写回。

- 密文格式：``v10`` + AES-128-CBC(PKCS#7)，IV 是 16 个空格
- 密钥：PBKDF2-HMAC-SHA1(Safe Storage 口令, b"saltysalt", 1003, 16)
- 去重键：``(signon_realm 小写, username_value)``
- “永不保存”条目（blacklisted_by_user=1）和空密码不搬

浏览器运行时会独占这个库，所以源库一律读副本；dry-run 时目标库也只在副本上操作。
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from dataclasses import dataclass, field

from . import crypto
from .dbutil import connect_ro, copy_db, safe_scalar

__all__ = ["PasswordStats", "merge", "decrypt_all"]

_SKIP_COLUMNS = {"id"}


@dataclass
class PasswordStats:
    added: int = 0
    skipped_duplicate: int = 0
    skipped_empty: int = 0
    decrypt_failed: int = 0
    total_after: int = 0
    failures: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "added": self.added,
            "skipped_duplicate": self.skipped_duplicate,
            "skipped_empty": self.skipped_empty,
            "decrypt_failed": self.decrypt_failed,
            "total_after": self.total_after,
            "failures": self.failures[:10],
        }


def _columns(con: sqlite3.Connection, table: str) -> list[tuple[str, int, object]]:
    return [(row[1], row[3], row[4]) for row in con.execute(f"pragma table_info({table})")]


def decrypt_all(path: str, key: bytes) -> list[tuple[str, str, bytes]]:
    """把整个密码库解成 (origin_url, username, 明文)；用于导出或迁移后自查。"""
    try:
        return _decrypt_all(path, key)
    except sqlite3.Error:  # 浏览器占用中，改用副本
        copy = copy_db(path, prefix="bmigrate-logins-")
        try:
            return _decrypt_all(copy, key)
        finally:
            shutil.rmtree(os.path.dirname(copy), ignore_errors=True)


def count_encrypted(path: str) -> int:
    """有密文的条目数；黑名单/空密码条目不参与解密校验。"""
    try:
        return safe_scalar(path, "select count(*) from logins where password_value is not null and length(password_value) > 0") or 0
    except sqlite3.Error:
        copy = copy_db(path, prefix="bmigrate-logins-")
        try:
            return safe_scalar(copy, "select count(*) from logins where password_value is not null and length(password_value) > 0") or 0
        finally:
            shutil.rmtree(os.path.dirname(copy), ignore_errors=True)


def _decrypt_all(path: str, key: bytes) -> list[tuple[str, str, bytes]]:
    con = connect_ro(path)
    try:
        out = []
        for origin, username, blob in con.execute(
            "select origin_url, username_value, password_value from logins"
        ):
            if not blob:
                continue
            try:
                out.append((origin or "", username or "", crypto.chromium_decrypt(key, blob)))
            except ValueError:
                continue
        return out
    finally:
        con.close()


def merge(
    src_path: str,
    dst_path: str,
    src_key: bytes,
    dst_key: bytes,
    dry_run: bool = False,
) -> PasswordStats:
    src_copy = copy_db(src_path, prefix="bmigrate-src-logins-")
    dst_dir = None
    try:
        if dry_run:
            dst_copy = copy_db(dst_path, prefix="bmigrate-dst-logins-")
            dst_dir = os.path.dirname(dst_copy)
            target = dst_copy
        else:
            target = dst_path
        return _merge(src_copy, target, src_key, dst_key, dry_run)
    finally:
        shutil.rmtree(os.path.dirname(src_copy), ignore_errors=True)
        if dst_dir:
            shutil.rmtree(dst_dir, ignore_errors=True)


def _merge(
    src_path: str,
    dst_path: str,
    src_key: bytes,
    dst_key: bytes,
    dry_run: bool,
) -> PasswordStats:
    stats = PasswordStats()
    src = connect_ro(src_path)
    dst = sqlite3.connect(dst_path)
    try:
        src_cols = [name for name, _, _ in _columns(src, "logins")]
        dst_cols = _columns(dst, "logins")
        dst_names = [name for name, _, _ in dst_cols]
        shared = [c for c in src_cols if c in dst_names and c not in _SKIP_COLUMNS]
        required = {name for name, notnull, default in dst_cols if notnull and default is None}

        existing = {
            ((realm or "").lower(), user or "")
            for realm, user in dst.execute("select signon_realm, username_value from logins")
        }
        statement = f"insert into logins ({', '.join(shared)}) values ({', '.join('?' * len(shared))})"

        for row in src.execute("select * from logins"):
            record = dict(zip(src_cols, row))
            blob = record.get("password_value") or b""
            if not blob or record.get("blacklisted_by_user") == 1:
                stats.skipped_empty += 1
                continue
            identity = ((record.get("signon_realm") or "").lower(), record.get("username_value") or "")
            if identity in existing:
                stats.skipped_duplicate += 1
                continue
            try:
                plain = crypto.chromium_decrypt(src_key, blob)
            except ValueError:
                stats.decrypt_failed += 1
                if len(stats.failures) < 10:
                    stats.failures.append(record.get("origin_url") or "?")
                continue

            record["password_value"] = crypto.chromium_encrypt(dst_key, plain)
            record["keychain_identifier"] = b""

            values = []
            for column in shared:
                value = record.get(column)
                if value is None and column in required:
                    value = "" if column in ("origin_url", "signon_realm") else 0
                values.append(value)
            dst.execute(statement, values)
            existing.add(identity)
            stats.added += 1

        stats.total_after = dst.execute("select count(*) from logins").fetchone()[0]
        if dry_run:
            dst.rollback()
        else:
            dst.commit()
    finally:
        src.close()
        dst.close()
    return stats

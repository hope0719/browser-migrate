"""SQLite 只读访问工具。

两个坑：
1. 浏览器数据目录里全是空格（``Application Support``、``Tabbit Browser``），
   直接拼 ``file:`` URI 会被 SQLite 截断，必须用 ``Path.as_uri()`` 编码；
2. 浏览器运行时会独占 History / Login Data，直接连会 ``database is locked``，
   这时退化成“复制一份（连同 -journal/-wal）再读”。
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

__all__ = ["ro_uri", "connect_ro", "safe_scalar", "copy_db"]


def ro_uri(path: str) -> str:
    return Path(path).expanduser().absolute().as_uri() + "?mode=ro"


def connect_ro(path: str) -> sqlite3.Connection:
    return sqlite3.connect(ro_uri(path), uri=True)


def copy_db(path: str, prefix: str = "bmigrate-copy-") -> str:
    """复制数据库到临时目录（连同 journal 一起），返回副本路径。"""
    tmpdir = tempfile.mkdtemp(prefix=prefix)
    target = os.path.join(tmpdir, os.path.basename(path))
    shutil.copy2(path, target)
    for suffix in ("-journal", "-wal", "-shm"):
        src = path + suffix
        if os.path.exists(src):
            shutil.copy2(src, target + suffix)
    return target


def safe_scalar(path: str, sql: str) -> int | None:
    """读一个标量；库被占用时自动改用副本。读不到返回 None。"""
    if not os.path.exists(path):
        return None
    try:
        con = connect_ro(path)
        try:
            return con.execute(sql).fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error:
        pass
    tmp = None
    try:
        tmp = copy_db(path)
        con = sqlite3.connect(tmp)
        try:
            return con.execute(sql).fetchone()[0]
        finally:
            con.close()
    except (sqlite3.Error, OSError):
        return None
    finally:
        if tmp:
            shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)

"""测试用的最小 Chromium 数据库构造器。"""

from __future__ import annotations

import sqlite3

from bmigrate import crypto

HISTORY_SCHEMA = """
create table meta(key LONGVARCHAR NOT NULL UNIQUE PRIMARY KEY, value LONGVARCHAR);
create table urls(
  id INTEGER PRIMARY KEY AUTOINCREMENT, url LONGVARCHAR, title LONGVARCHAR,
  visit_count INTEGER DEFAULT 0 NOT NULL, typed_count INTEGER DEFAULT 0 NOT NULL,
  last_visit_time INTEGER NOT NULL, hidden INTEGER DEFAULT 0 NOT NULL);
create table visits(
  id INTEGER PRIMARY KEY AUTOINCREMENT, url INTEGER NOT NULL, visit_time INTEGER NOT NULL,
  from_visit INTEGER, external_referrer_url TEXT, transition INTEGER DEFAULT 0 NOT NULL,
  segment_id INTEGER, visit_duration INTEGER DEFAULT 0 NOT NULL,
  incremented_omnibox_typed_score BOOLEAN DEFAULT FALSE NOT NULL, opener_visit INTEGER,
  originator_cache_guid TEXT, originator_visit_id INTEGER, originator_from_visit INTEGER,
  originator_opener_visit INTEGER, is_known_to_sync BOOLEAN DEFAULT FALSE NOT NULL,
  consider_for_ntp_most_visited BOOLEAN DEFAULT FALSE NOT NULL,
  visited_link_id INTEGER DEFAULT 0 NOT NULL, app_id TEXT);
"""

LOGINS_SCHEMA = """
create table logins(
  origin_url VARCHAR NOT NULL, action_url VARCHAR, username_element VARCHAR,
  username_value VARCHAR, password_element VARCHAR, password_value BLOB,
  submit_element VARCHAR, signon_realm VARCHAR NOT NULL, date_created INTEGER NOT NULL,
  blacklisted_by_user INTEGER NOT NULL, scheme INTEGER NOT NULL, password_type INTEGER,
  times_used INTEGER, form_data BLOB, display_name VARCHAR, icon_url VARCHAR,
  federation_url VARCHAR, skip_zero_click INTEGER, generation_upload_status INTEGER,
  possible_username_pairs BLOB, id INTEGER PRIMARY KEY AUTOINCREMENT,
  date_last_used INTEGER NOT NULL DEFAULT 0, moving_blocked_for BLOB,
  date_password_modified INTEGER NOT NULL DEFAULT 0, keychain_identifier BLOB);
"""


def make_history(path: str, entries: list[tuple[str, str, int]]) -> None:
    """entries: [(url, title, visit_time), ...]，每个 URL 一条访问记录。"""
    con = sqlite3.connect(path)
    con.executescript(HISTORY_SCHEMA)
    con.execute("insert into meta (key, value) values ('version', '70')")
    for url, title, visit_time in entries:
        cur = con.execute(
            "insert into urls (url, title, visit_count, typed_count, last_visit_time, hidden)"
            " values (?, ?, 1, 1, ?, 0)",
            (url, title, visit_time),
        )
        con.execute(
            "insert into visits (url, visit_time, from_visit, transition, visit_duration,"
            " incremented_omnibox_typed_score) values (?, ?, 0, 805306368, 0, 0)",
            (cur.lastrowid, visit_time),
        )
    con.commit()
    con.close()


def make_logins(path: str, entries: list[tuple[str, str, str]], key: bytes) -> None:
    """entries: [(signon_realm, username, password), ...]"""
    con = sqlite3.connect(path)
    con.executescript(LOGINS_SCHEMA)
    for realm, username, password in entries:
        con.execute(
            "insert into logins (origin_url, action_url, username_element, username_value,"
            " password_element, password_value, submit_element, signon_realm, date_created,"
            " blacklisted_by_user, scheme, password_type, times_used, keychain_identifier)"
            " values (?, '', '', ?, '', ?, '', ?, 0, 0, 0, 0, 1, '')",
            (realm, username, crypto.chromium_encrypt(key, password.encode()), realm),
        )
    con.commit()
    con.close()


def read_urls(path: str) -> dict[str, int]:
    con = sqlite3.connect(path)
    try:
        return dict(con.execute("select url, visit_count from urls"))
    finally:
        con.close()


def read_visit_count(path: str) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("select count(*) from visits").fetchone()[0]
    finally:
        con.close()

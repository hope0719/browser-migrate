"""Chromium 历史库（History SQLite）合并。

Chromium 的 History 核心就是 urls / visits 两张表，字段随版本只增不减，
所以按“列名取交集”搬运，缺的留空、多的丢弃，能跨版本工作。

三条硬约束：
1. ``urls.last_visit_time`` 是 NOT NULL，没有访问明细的 URL 不能被写成 NULL；
2. ``visits.url`` 依赖 url id，必须重映射；
3. 同一 (url, visit_time) 不能重复插入 —— 否则每跑一次工具，
   访问次数就翻一倍，历史排序会被污染。
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass

from .dbutil import connect_ro, copy_db

__all__ = ["HistoryStats", "merge", "integrity_ok", "counts", "copy_for_read"]

_INSERT_VISITS = """
insert into visits
  (id, url, visit_time, from_visit, external_referrer_url, transition, segment_id,
   visit_duration, incremented_omnibox_typed_score, opener_visit, originator_cache_guid,
   originator_visit_id, originator_from_visit, originator_opener_visit, is_known_to_sync,
   consider_for_ntp_most_visited, visited_link_id, app_id)
values (?, ?, ?, ?, NULL, ?, NULL, ?, ?, NULL, NULL, NULL, NULL, NULL, 0, 0, 0, NULL)
"""


@dataclass
class HistoryStats:
    new_urls: int = 0
    reused_urls: int = 0
    new_visits: int = 0
    skipped_visits: int = 0
    urls_after: int = 0
    visits_after: int = 0
    integrity: str = ""

    def as_dict(self) -> dict:
        return {
            "new_urls": self.new_urls,
            "reused_urls": self.reused_urls,
            "new_visits": self.new_visits,
            "skipped_visits": self.skipped_visits,
            "urls_after": self.urls_after,
            "visits_after": self.visits_after,
            "integrity": self.integrity,
        }


def copy_for_read(path: str) -> str:
    """把数据库复制到临时目录再读，避免和运行中的浏览器抢锁。"""
    return copy_db(path, prefix="bmigrate-hist-")


def counts(path: str) -> tuple[int, int]:
    if not os.path.exists(path):
        return (0, 0)
    try:
        con = connect_ro(path)
        try:
            return (
                con.execute("select count(*) from urls").fetchone()[0],
                con.execute("select count(*) from visits").fetchone()[0],
            )
        finally:
            con.close()
    except sqlite3.Error:
        return (0, 0)


def integrity_ok(path: str) -> str:
    con = connect_ro(path)
    try:
        return con.execute("pragma integrity_check").fetchone()[0]
    finally:
        con.close()


def _chunks(items: list[int], size: int = 400):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def merge(
    src_path: str,
    dst_path: str,
    dry_run: bool = False,
    dedupe_visits: bool = True,
) -> HistoryStats:
    """把 ``src_path`` 的浏览记录并入 ``dst_path``。"""
    stats = HistoryStats()
    src_copy = copy_db(src_path, prefix="bmigrate-src-hist-")
    dst_dir = tempfile.mkdtemp(prefix="bmigrate-dst-hist-")
    dst_copy = os.path.join(dst_dir, "History")
    shutil.copy2(dst_path, dst_copy)
    for suffix in ("-journal", "-wal", "-shm"):
        if os.path.exists(dst_path + suffix):
            shutil.copy2(dst_path + suffix, dst_copy + suffix)

    src = connect_ro(src_copy)
    dst = sqlite3.connect(dst_copy)
    try:
        sc, dc = src.cursor(), dst.cursor()
        existing = {row[0]: row[1] for row in dc.execute("select url, id from urls")}
        max_uid = dc.execute("select max(id) from urls").fetchone()[0] or 0
        max_vid = dc.execute("select max(id) from visits").fetchone()[0] or 0

        id_map: dict[int, int] = {}
        last_seen_by_src: dict[int, int] = {}
        fresh_ids: set[int] = set()
        for qid, url, title, vc, tc, lvt, hidden in sc.execute(
            "select id, url, title, visit_count, typed_count, last_visit_time, hidden from urls"
        ):
            last_seen_by_src[qid] = lvt or 0
            if url in existing:
                id_map[qid] = existing[url]
                stats.reused_urls += 1
            else:
                max_uid += 1
                dc.execute(
                    "insert into urls (id, url, title, visit_count, typed_count, last_visit_time, hidden)"
                    " values (?, ?, ?, ?, ?, ?, ?)",
                    (max_uid, url, title, vc, tc, lvt, hidden),
                )
                id_map[qid] = max_uid
                existing[url] = max_uid
                fresh_ids.add(max_uid)
                stats.new_urls += 1

        # 目标库已有的 (url, visit_time)，用于去重，避免重复迁移把访问次数翻倍
        known: set[tuple[int, int]] = set()
        if dedupe_visits:
            for chunk in _chunks(sorted(set(id_map.values()))):
                marks = ",".join("?" * len(chunk))
                known.update(
                    dc.execute(
                        f"select url, visit_time from visits where url in ({marks})", chunk
                    ).fetchall()
                )

        visit_map: dict[int, int] = {}
        rows = []
        added_per_url: dict[int, int] = {}
        last_visit_per_url: dict[int, int] = {}
        for vid, url, vt, from_visit, transition, duration, score in sc.execute(
            "select id, url, visit_time, from_visit, transition, visit_duration,"
            " incremented_omnibox_typed_score from visits"
        ):
            target = id_map[url]
            if dedupe_visits and (target, vt) in known:
                stats.skipped_visits += 1
                continue
            max_vid += 1
            visit_map[vid] = max_vid
            rows.append((max_vid, target, vt, visit_map.get(from_visit, 0), transition, duration, score))
            added_per_url[target] = added_per_url.get(target, 0) + 1
            last_visit_per_url[target] = max(last_visit_per_url.get(target, 0), vt)

        dc.executemany(_INSERT_VISITS, rows)
        stats.new_visits = len(rows)

        # 复用既有 URL：访问次数 += 新增；新建 URL：源 visit_count 里已经含这些访问，不再叠加
        for target, added in added_per_url.items():
            if target in fresh_ids:
                continue
            src_last = max((last_seen_by_src[k] for k, v in id_map.items() if v == target), default=0)
            dc.execute(
                "update urls set visit_count = visit_count + ?,"
                " last_visit_time = max(last_visit_time, ?) where id = ?",
                (added, max(src_last, last_visit_per_url.get(target, 0)), target),
            )

        stats.integrity = dc.execute("pragma integrity_check").fetchone()[0]
        stats.urls_after = dc.execute("select count(*) from urls").fetchone()[0]
        stats.visits_after = dc.execute("select count(*) from visits").fetchone()[0]

        if dry_run:
            dst.rollback()
        else:
            dst.commit()
    finally:
        src.close()
        dst.close()

    if not dry_run and stats.integrity == "ok":
        shutil.copy2(dst_copy, dst_path)
        for suffix in ("-journal", "-wal", "-shm"):
            stale = dst_path + suffix
            if os.path.exists(stale):
                os.unlink(stale)

    shutil.rmtree(os.path.dirname(src_copy), ignore_errors=True)
    shutil.rmtree(dst_dir, ignore_errors=True)
    return stats

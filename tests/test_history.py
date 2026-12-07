from __future__ import annotations

import os
import tempfile
import unittest

from bmigrate import history

from . import helpers


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = os.path.join(self.tmp.name, "src_history")
        self.dst = os.path.join(self.tmp.name, "dst_history")

    def tearDown(self):
        self.tmp.cleanup()

    def test_merge_and_idempotent(self):
        helpers.make_history(self.src, [("https://a.com/", "A", 1000), ("https://b.com/", "B", 2000)])
        helpers.make_history(self.dst, [("https://a.com/", "A", 1000)])

        stats = history.merge(self.src, self.dst, dedupe_visits=True)
        self.assertEqual(stats.new_urls, 1)        # b.com
        self.assertEqual(stats.reused_urls, 1)     # a.com
        self.assertEqual(stats.new_visits, 1)      # a.com 的那次访问已存在，跳过
        self.assertEqual(stats.skipped_visits, 1)
        self.assertEqual(stats.integrity, "ok")

        urls = helpers.read_urls(self.dst)
        self.assertEqual(urls["https://a.com/"], 1)   # 不能被加成 2
        self.assertEqual(urls["https://b.com/"], 1)

        # 再跑一次，什么都不应该新增
        again = history.merge(self.src, self.dst, dedupe_visits=True)
        self.assertEqual(again.new_urls, 0)
        self.assertEqual(again.new_visits, 0)
        self.assertEqual(helpers.read_visit_count(self.dst), 2)

    def test_from_visit_remapped(self):
        con_entries = [("https://a.com/", "A", 1000)]
        helpers.make_history(self.src, con_entries)
        helpers.make_history(self.dst, [("https://z.com/", "Z", 500)])
        history.merge(self.src, self.dst)

        import sqlite3

        con = sqlite3.connect(self.dst)
        try:
            bad = con.execute("select count(*) from visits where url not in (select id from urls)").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(bad, 0)   # 没有悬空外键

    def test_url_without_visits_keeps_not_null(self):
        """源库里存在“有 URL 但没有访问明细”的记录时不能写 NULL。"""
        import sqlite3

        helpers.make_history(self.src, [])
        con = sqlite3.connect(self.src)
        con.execute(
            "insert into urls (url, title, visit_count, typed_count, last_visit_time, hidden)"
            " values ('https://only-url.com/', 'only', 3, 0, 123456789, 0)"
        )
        con.commit()
        con.close()

        helpers.make_history(self.dst, [])
        stats = history.merge(self.src, self.dst)
        self.assertEqual(stats.new_urls, 1)
        self.assertEqual(stats.integrity, "ok")

        con = sqlite3.connect(self.dst)
        try:
            value = con.execute("select last_visit_time from urls where url='https://only-url.com/'").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(value, 123456789)

    def test_dry_run_does_not_touch_target(self):
        helpers.make_history(self.src, [("https://a.com/", "A", 1000)])
        helpers.make_history(self.dst, [])
        before = os.path.getmtime(self.dst)
        stats = history.merge(self.src, self.dst, dry_run=True)
        self.assertEqual(stats.new_urls, 1)
        self.assertEqual(helpers.read_visit_count(self.dst), 0)  # 没有写盘
        self.assertEqual(os.path.getmtime(self.dst), before)


if __name__ == "__main__":
    unittest.main()

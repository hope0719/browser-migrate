"""首页快捷方式迁移的单元测试（不碰真实浏览器数据）。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace

from bmigrate import shortcuts


class _FakeProfile:
    """只需要 path 与 browser.key 的最小替身。"""

    def __init__(self, path: str, key: str):
        self.path = path
        self.name = "Default"
        self.browser = SimpleNamespace(key=key)


def make_quark_prefs(path: str) -> None:
    prefs = {
        "browser": {
            "user_homepage_navigator_list": {
                "a": {"index": 0, "title": "录音纪要", "url": "uccd://cloud.quark/recorder.html"},
                "b": {"index": 1, "title": "Gemini", "url": "https://gemini.google.com/app"},
                "c": {
                    "index": 2,
                    "title": "生财有术",
                    "url": "https://scys.com/",
                    "faviconBase64": "data:image/png;base64,AAA",
                },
                "d": {"title": "无 index 的项", "url": "https://last.example/"},
            },
            "cms_homepage_navigator_list": {
                "e": {"title": "网盘", "url": "electron://cloud/"},
                "f": {"title": "官方网页", "url": "https://official.example/"},
            },
        }
    }
    with open(os.path.join(path, "Preferences"), "w", encoding="utf-8") as fh:
        json.dump(prefs, fh, ensure_ascii=False)


def make_tabbit_prefs(path: str, entries: list[dict] | None = None) -> None:
    entries = entries or [{"id": "keep-me", "title": "已有", "url": "https://keep.example/"}]
    prefs = {
        "account_values": {
            "tab_user_prefs": {
                "pref_items": {
                    "newtab.shortcuts": [json.dumps(e, ensure_ascii=False) for e in entries]
                }
            }
        }
    }
    with open(os.path.join(path, "Preferences"), "w", encoding="utf-8") as fh:
        json.dump(prefs, fh, ensure_ascii=False)


class ShortcutsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.qdir = os.path.join(self.root, "q")
        self.tdir = os.path.join(self.root, "t")
        os.makedirs(self.qdir)
        os.makedirs(self.tdir)
        make_quark_prefs(self.qdir)
        make_tabbit_prefs(self.tdir)
        self.src = _FakeProfile(self.qdir, "quark")
        self.dst = _FakeProfile(self.tdir, "tabbit")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _written(self) -> list[dict]:
        with open(os.path.join(self.tdir, "Preferences"), encoding="utf-8") as fh:
            prefs = json.load(fh)
        return [
            json.loads(s)
            for s in prefs["account_values"]["tab_user_prefs"]["pref_items"]["newtab.shortcuts"]
        ]

    # ------------------------------------------------------------------
    def test_read_orders_by_index_and_flags_official(self):
        items = shortcuts.read(self.src)
        titles = [i.title for i in items]
        self.assertEqual(titles[0], "录音纪要")
        self.assertEqual(titles[1], "Gemini")
        # 没有 index 的排到最后（官方项之后仍按原顺序）
        self.assertEqual(titles[-1], "官方网页")
        official = {i.title for i in items if i.official}
        self.assertEqual(official, {"网盘", "官方网页"})
        self.assertEqual(items[2].favicon, "data:image/png;base64,AAA")

    def test_merge_skips_official_and_non_http(self):
        stats = shortcuts.merge(self.src, self.dst)
        urls = [i.url for i in stats.planned]
        self.assertEqual(urls, ["https://gemini.google.com/app", "https://scys.com/", "https://last.example/"])
        self.assertEqual(stats.skipped_official, 2)
        self.assertEqual(stats.skipped_scheme, 1)
        self.assertEqual(stats.total_after, 4)

    def test_merge_dedupes_existing_url(self):
        make_tabbit_prefs(self.tdir, [{"id": "x", "title": "已有", "url": "https://scys.com/"}])
        stats = shortcuts.merge(self.src, self.dst)
        self.assertEqual(stats.skipped_existing, 1)
        self.assertNotIn("https://scys.com/", [i.url for i in stats.planned])

    def test_dry_run_writes_nothing(self):
        stats = shortcuts.merge(self.src, self.dst, dry_run=True)
        self.assertEqual(stats.added, 3)
        self.assertEqual([e["url"] for e in self._written()], ["https://keep.example/"])

    def test_write_generates_unique_ids_and_keeps_existing(self):
        shortcuts.merge(self.src, self.dst)
        written = self._written()
        self.assertEqual(written[0]["id"], "keep-me")
        new_ids = [e["id"] for e in written[1:]]
        self.assertEqual(len(new_ids), 3)
        self.assertEqual(len(set(new_ids)), 3)
        for value in new_ids:
            uuid.UUID(value)  # 不抛异常即合法 UUID

    def test_rename_applies(self):
        stats = shortcuts.merge(
            self.src, self.dst, renames={"https://scys.com/": "生财有术（新版）"}
        )
        titles = {i.url: i.title for i in stats.planned}
        self.assertEqual(titles["https://scys.com/"], "生财有术（新版）")

    def test_skip_filter_matches_title_or_url(self):
        stats = shortcuts.merge(self.src, self.dst, skip=("Gemini", "last.example"))
        self.assertEqual(stats.skipped_filter, 2)
        self.assertEqual([i.url for i in stats.planned], ["https://scys.com/"])

    def test_include_official_keeps_http_ones(self):
        stats = shortcuts.merge(self.src, self.dst, include_official=True)
        self.assertEqual(stats.skipped_official, 0)
        self.assertIn("https://official.example/", [i.url for i in stats.planned])
        # electron:// 这类仍然过不了 scheme 检查
        self.assertNotIn("electron://cloud/", [i.url for i in stats.planned])

    def test_unknown_layout_raises(self):
        with open(os.path.join(self.qdir, "Preferences"), "w", encoding="utf-8") as fh:
            json.dump({"nothing": "here"}, fh)
        with self.assertRaises(ValueError):
            shortcuts.read(self.src)


if __name__ == "__main__":
    unittest.main()

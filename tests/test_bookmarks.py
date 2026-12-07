from __future__ import annotations

import json
import os
import tempfile
import unittest

from bmigrate import bookmarks


def doc(urls, root_name="书签栏"):
    children = [
        {"date_added": "13400000000000000", "date_last_used": "0", "guid": f"g{i}",
         "id": str(i + 10), "name": f"站点{i}", "type": "url", "url": u}
        for i, u in enumerate(urls)
    ]
    return {
        "checksum": "deadbeef",
        "roots": {
            "bookmark_bar": {"children": children, "date_added": "1", "date_modified": "1",
                             "guid": "root-bb", "id": "1", "name": root_name, "type": "folder"},
            "other": {"children": [], "date_added": "1", "date_modified": "1",
                      "guid": "root-ot", "id": "2", "name": "其他", "type": "folder"},
            "synced": {"children": [], "date_added": "1", "date_modified": "1",
                       "guid": "root-sy", "id": "3", "name": "移动设备", "type": "folder"},
        },
        "version": 1,
    }


class BookmarksTest(unittest.TestCase):
    def test_merge_into_folder_and_dedupe(self):
        src = doc(["https://a.com/", "https://b.com/", "https://b.com/"])
        dst = doc(["https://a.com/"])
        stats = bookmarks.merge_into(src, dst, folder_name="迁移")
        self.assertEqual(stats.added, 1)          # b.com 只进一次
        self.assertEqual(stats.skipped_existing, 1)  # a.com 已存在
        self.assertEqual(stats.skipped_duplicate, 1)  # 源里 b.com 出现了两次

        folder = dst["roots"]["bookmark_bar"]["children"][-1]
        self.assertEqual(folder["name"], "迁移")
        self.assertEqual(len(folder["children"]), 1)

    def test_ids_and_guids_are_unique(self):
        dst = doc(["https://a.com/"])
        before = {c["id"] for c in dst["roots"]["bookmark_bar"]["children"]}
        bookmarks.merge_into(doc(["https://x.com/", "https://y.com/"]), dst, folder_name="迁移")
        folder = dst["roots"]["bookmark_bar"]["children"][-1]
        ids = before | {folder["id"]} | {c["id"] for c in folder["children"]}
        self.assertEqual(len(ids), len(before) + 3)
        guids = [c["guid"] for c in folder["children"]]
        self.assertEqual(len(set(guids)), len(guids))

    def test_save_drops_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Bookmarks")
            d = doc(["https://a.com/"])
            d["checksum"] = "abc"
            bookmarks.save(d, path)
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertNotIn("checksum", saved)   # 关键：让浏览器自己重算
            self.assertEqual(oct(os.stat(path).st_mode)[-3:], "600")

    def test_html_export(self):
        html = bookmarks.to_html(doc(["https://a.com/"]))
        self.assertIn("https://a.com/", html)
        self.assertIn("NETSCAPE-Bookmark-file-1", html)

    def test_flat_merge(self):
        dst = doc(["https://a.com/"])
        stats = bookmarks.merge_into(doc(["https://b.com/"]), dst, folder_name="")
        self.assertEqual(stats.added, 1)
        self.assertEqual(len(dst["roots"]["bookmark_bar"]["children"]), 2)


if __name__ == "__main__":
    unittest.main()

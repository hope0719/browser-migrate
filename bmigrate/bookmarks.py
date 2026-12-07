"""Chromium 书签文件（Bookmarks JSON）的读取、合并与导出。

要点（从实战里踩出来的）：
1. 节点 id 是 int64 字符串，新节点必须用未占用的 id；
2. 新增节点要带 guid；
3. 写完**必须删掉 checksum**，让浏览器启动时自己重算并回写，
   否则会被判成外部改动而整份丢弃。
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from dataclasses import dataclass, field

__all__ = [
    "load",
    "save",
    "collect_urls",
    "merge_into",
    "to_html",
    "chromium_time_now",
]

ROOT_ORDER = ("bookmark_bar", "other", "synced")


@dataclass
class MergeStats:
    added: int = 0
    skipped_existing: int = 0
    skipped_duplicate: int = 0
    folders: int = 0
    total_after: int = 0
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "added": self.added,
            "skipped_existing": self.skipped_existing,
            "skipped_duplicate": self.skipped_duplicate,
            "folders_created": self.folders,
            "total_after": self.total_after,
        }


def chromium_time_now() -> str:
    """Chromium 的“微秒数 + 1601 纪元”时间戳，字符串形式。"""
    return str(int((time.time() + 11644473600) * 1_000_000))


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def save(doc: dict, path: str) -> None:
    """原子写入，并移除 checksum（交给浏览器重算）。"""
    doc = dict(doc)
    doc.pop("checksum", None)
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".bmigrate-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=3)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def collect_urls(doc: dict) -> list[tuple[str, str, str]]:
    """按 bookmark_bar → other → synced 的顺序返回 (标题, URL, date_added)。"""
    out: list[tuple[str, str, str]] = []

    def walk(node: dict) -> None:
        if node.get("type") == "url":
            out.append((node.get("name") or "", node.get("url") or "", node.get("date_added") or "0"))
        for child in node.get("children") or []:
            walk(child)

    for key in ROOT_ORDER:
        root = doc.get("roots", {}).get(key)
        if isinstance(root, dict):
            walk(root)
    return out


def _max_id(doc: dict) -> int:
    best = 0
    stack = list((doc.get("roots") or {}).values())

    def visit(node):
        nonlocal best
        if not isinstance(node, dict):
            return
        try:
            best = max(best, int(node.get("id", 0)))
        except (TypeError, ValueError):
            pass
        for child in node.get("children") or []:
            visit(child)

    for item in stack:
        visit(item)
    return best


def merge_into(
    src: dict,
    dst: dict,
    folder_name: str = "迁移的书签",
    target_root: str = "bookmark_bar",
    dedupe: bool = True,
) -> MergeStats:
    """把 ``src`` 的全部书签挂到 ``dst`` 的某个根节点下（保留原文件夹层级）。"""
    stats = MergeStats()
    existing = {url for _, url, _ in collect_urls(dst)}
    next_id = _max_id(dst) + 1
    now = chromium_time_now()

    def build(children: list[dict], out: list[dict]) -> None:
        nonlocal next_id
        for node in children:
            if node.get("type") == "url":
                url = node.get("url")
                if not url:
                    continue
                if dedupe and url in existing:
                    stats.skipped_existing += 1
                    continue
                if dedupe and url in {n.get("url") for n in out if n.get("type") == "url"}:
                    stats.skipped_duplicate += 1
                    continue
                out.append(
                    {
                        "date_added": node.get("date_added") or now,
                        "date_last_used": "0",
                        "guid": str(uuid.uuid4()),
                        "id": str(next_id),
                        "name": node.get("name") or url,
                        "type": "url",
                        "url": url,
                    }
                )
                next_id += 1
                stats.added += 1
            else:
                kids: list[dict] = []
                build(node.get("children") or [], kids)
                if not kids:
                    continue
                out.append(
                    {
                        "children": kids,
                        "date_added": node.get("date_added") or now,
                        "date_last_used": "0",
                        "date_modified": now,
                        "guid": str(uuid.uuid4()),
                        "id": str(next_id),
                        "name": node.get("name") or "未命名文件夹",
                        "type": "folder",
                    }
                )
                next_id += 1
                stats.folders += 1

    payload: list[dict] = []
    for key in ROOT_ORDER:
        root = src.get("roots", {}).get(key)
        if isinstance(root, dict):
            build(root.get("children") or [], payload)

    root = dst.setdefault("roots", {}).setdefault(
        target_root,
        {
            "children": [],
            "date_added": now,
            "date_modified": now,
            "guid": str(uuid.uuid4()),
            "id": "1",
            "name": "书签栏",
            "type": "folder",
        },
    )
    root.setdefault("children", [])
    root["date_modified"] = now
    if folder_name:
        root["children"].append(
            {
                "children": payload,
                "date_added": now,
                "date_last_used": "0",
                "date_modified": now,
                "guid": str(uuid.uuid4()),
                "id": str(next_id),
                "name": folder_name,
                "type": "folder",
            }
        )
    else:
        root["children"].extend(payload)

    stats.total_after = len(existing) + stats.added
    return stats


def to_html(doc: dict, title: str = "Bookmarks") -> str:
    """导出成 Netscape 书签格式，任何浏览器都能导入。"""
    import html as _html

    lines = [
        "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
        '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
        f"<TITLE>{_html.escape(title)}</TITLE>",
        f"<H1>{_html.escape(title)}</H1>",
        "<DL><p>",
    ]

    def when(node) -> int:
        try:
            return int(int(node.get("date_added") or 0) / 1_000_000) - 11644473600
        except (TypeError, ValueError):
            return int(time.time())

    def walk(node: dict, depth: int) -> None:
        pad = "    " * depth
        if node.get("type") == "url":
            url = node.get("url") or ""
            name = node.get("name") or url
            lines.append(
                f'{pad}<DT><A HREF="{_html.escape(url, quote=True)}" '
                f'ADD_DATE="{when(node)}">{_html.escape(name)}</A>'
            )
        else:
            lines.append(f'{pad}<DT><H3>{_html.escape(node.get("name") or "")}</H3>')
            lines.append(f"{pad}<DL><p>")
            for child in node.get("children") or []:
                walk(child, depth + 1)
            lines.append(f"{pad}</DL><p>")

    for key in ROOT_ORDER:
        root = doc.get("roots", {}).get(key)
        if not isinstance(root, dict):
            continue
        lines.append(f'    <DT><H3>{_html.escape(root.get("name") or key)}</H3>')
        lines.append("    <DL><p>")
        for child in root.get("children") or []:
            walk(child, 2)
        lines.append("    </DL><p>")
    lines.append("</DL><p>")
    return "\n".join(lines)

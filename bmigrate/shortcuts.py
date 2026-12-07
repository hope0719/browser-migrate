"""首页快捷方式（new tab page shortcuts）迁移。

同一个「首页九宫格」在不同浏览器里的落点完全不同，而且都不在 Chromium
标准的 ``Top Sites`` 库里，所以盘点和搬运都得单独做：

- 夸克：``Preferences → browser.user_homepage_navigator_list``（用户自己加的，dict）
  外加 ``cms_homepage_navigator_list``（运营推送的，dict）
- Tabbit：``Preferences → account_values.tab_user_prefs.pref_items["newtab.shortcuts"]``
  （JSON 字符串数组，每项 ``{id, title, url, faviconUrl}``）

三条约束都是实测踩出来的：

1. **必须在目标浏览器退出后写 Preferences**，否则它退出时用内存里的旧值整份覆盖；
2. **官方推送项多是自家内置页**（``electron://cloud/``、``uccd://…``、``kbot.quark.cn``），
   搬到别的浏览器打不开，默认跳过；
3. **目标端每条要带 UUID ``id``**，必须重新生成，不能沿用源端的。
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import dataclass, field

__all__ = ["Shortcut", "ShortcutStats", "read", "merge", "prefs_file", "layout_of"]

_HTTP_SCHEMES = ("http://", "https://")


@dataclass
class Shortcut:
    title: str
    url: str
    favicon: str = ""
    index: int | None = None
    official: bool = False


@dataclass
class ShortcutStats:
    added: int = 0
    skipped_existing: int = 0
    skipped_scheme: int = 0
    skipped_official: int = 0
    skipped_filter: int = 0
    total_after: int = 0
    planned: list[Shortcut] = field(default_factory=list)


def prefs_file(profile) -> str:
    return os.path.join(profile.path, "Preferences")


def layout_of(prefs: dict) -> str:
    """识别这份 Preferences 里的快捷方式结构，返回 quark / tabbit。"""
    browser = prefs.get("browser")
    if isinstance(browser, dict) and (
        "user_homepage_navigator_list" in browser or "cms_homepage_navigator_list" in browser
    ):
        return "quark"
    tp = prefs.get("account_values", {}).get("tab_user_prefs", {}).get("pref_items", {})
    if isinstance(tp, dict) and "newtab.shortcuts" in tp:
        return "tabbit"
    raise ValueError("这个浏览器的首页快捷方式结构暂不支持（已支持：夸克、Tabbit）")


def _load(path: str) -> dict:
    with open(path, encoding="utf-8", errors="ignore") as fh:
        return json.load(fh)


def _sort_key(item: Shortcut):
    # 有 index 的按 index；没有的（夸克里确实存在）排到最后，保持原顺序
    return (0, item.index) if item.index is not None else (1, 0)


def read(profile) -> list[Shortcut]:
    """读出某个浏览器首页上的全部快捷方式（含官方推送项）。"""
    prefs = _load(prefs_file(profile))
    kind = layout_of(prefs)
    out: list[Shortcut] = []

    if kind == "quark":
        browser = prefs.get("browser", {})
        for key in ("user_homepage_navigator_list", "cms_homepage_navigator_list"):
            official = key.startswith("cms_")
            for val in (browser.get(key) or {}).values():
                out.append(
                    Shortcut(
                        title=(val.get("title") or "").strip(),
                        url=(val.get("url") or "").strip(),
                        favicon=val.get("faviconBase64") or val.get("faviconUrl") or "",
                        index=val.get("index"),
                        official=official,
                    )
                )
        out.sort(key=_sort_key)
    else:
        tp = prefs["account_values"]["tab_user_prefs"]["pref_items"]
        for raw in tp["newtab.shortcuts"]:
            item = json.loads(raw) if isinstance(raw, str) else raw
            out.append(
                Shortcut(
                    title=(item.get("title") or "").strip(),
                    url=(item.get("url") or "").strip(),
                    favicon=item.get("faviconUrl") or "",
                )
            )
    return out


def _write_atomic(path: str, prefs: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix="Preferences.bmigrate-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(prefs, fh, ensure_ascii=False, separators=(",", ":"))
        os.chmod(tmp, os.stat(path).st_mode & 0o777)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def merge(
    src,
    dst,
    *,
    dry_run: bool = False,
    include_official: bool = False,
    renames: dict[str, str] | None = None,
    skip: tuple[str, ...] = (),
) -> ShortcutStats:
    """把 src 浏览器的首页快捷方式并进 dst；返回统计。"""
    renames = renames or {}
    stats = ShortcutStats()

    prefs = _load(prefs_file(dst))
    if layout_of(prefs) != "tabbit":
        raise ValueError("目前只支持写入 Tabbit 结构的首页快捷方式（夸克可作为源）")

    tp = prefs["account_values"]["tab_user_prefs"]["pref_items"]
    existing: list[str] = tp["newtab.shortcuts"]
    have = {json.loads(s).get("url") for s in existing}

    for item in read(src):
        if any(word and (word in item.title or word in item.url) for word in skip):
            stats.skipped_filter += 1
            continue
        if item.official and not include_official:
            stats.skipped_official += 1
            continue
        if not item.url.startswith(_HTTP_SCHEMES):
            stats.skipped_scheme += 1
            continue
        if item.url in have:
            stats.skipped_existing += 1
            continue
        title = renames.get(item.url, item.title)
        stats.planned.append(Shortcut(title=title, url=item.url, favicon=item.favicon))
        have.add(item.url)

    stats.added = len(stats.planned)
    stats.total_after = len(existing) + stats.added
    if dry_run:
        return stats

    for item in stats.planned:
        entry = {"id": str(uuid.uuid4()), "title": item.title, "url": item.url}
        if item.favicon:
            entry["faviconUrl"] = item.favicon
        existing.append(json.dumps(entry, ensure_ascii=False, separators=(",", ":")))
    tp["newtab.shortcuts"] = existing
    _write_atomic(prefs_file(dst), prefs)
    return stats

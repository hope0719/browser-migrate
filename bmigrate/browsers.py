"""浏览器注册表与 profile 发现。

新增一个浏览器只需要在 ``REGISTRY`` 里加一条：数据根目录、钥匙串 service 名、
进程特征串。夸克 / Tabbit 这类国产 Chromium 分支的目录名不标准，所以每个
平台允许配置多个候选路径，取第一个存在的。
"""

from __future__ import annotations

import glob
import os
import subprocess
import sys
from dataclasses import dataclass
from .dbutil import safe_scalar

__all__ = ["Browser", "Profile", "REGISTRY", "get", "list_browsers", "detect_running"]


def _expand(paths: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(os.path.expanduser(p) for p in paths)


@dataclass(frozen=True)
class Browser:
    key: str
    name: str
    darwin: tuple[str, ...] = ()
    linux: tuple[str, ...] = ()
    keychain_services: tuple[str, ...] = ()
    process_hints: tuple[str, ...] = ()
    # 有些浏览器的 profile 不在根目录，而在 "<root>/User Data" 下
    user_data_subdir: str = ""
    notes: str = ""

    # ------------------------------------------------------------- 路径
    def roots(self) -> tuple[str, ...]:
        if sys.platform == "darwin":
            return _expand(self.darwin)
        if sys.platform.startswith("linux"):
            return _expand(self.linux)
        return ()

    def data_root(self) -> str | None:
        for root in self.roots():
            candidate = os.path.join(root, self.user_data_subdir) if self.user_data_subdir else root
            if os.path.isdir(candidate):
                return candidate
        return None

    # ------------------------------------------------------------- profile
    def profiles(self) -> list["Profile"]:
        root = self.data_root()
        if not root:
            return []
        names = ["Default"]
        for path in sorted(glob.glob(os.path.join(root, "Profile *"))):
            names.append(os.path.basename(path))
        # 有些分支会自定义 profile 目录名，兜底扫一遍带 Bookmarks/History 的目录
        try:
            entries = os.listdir(root)
        except OSError:  # 目录存在但不可读（权限/残留）
            entries = []
        for entry in entries:
            full = os.path.join(root, entry)
            if not os.path.isdir(full) or entry in names or entry.startswith("."):
                continue
            if os.path.exists(os.path.join(full, "History")) or os.path.exists(
                os.path.join(full, "Bookmarks")
            ):
                names.append(entry)
        out = []
        for name in names:
            path = os.path.join(root, name)
            if os.path.isdir(path):
                out.append(Profile(browser=self, name=name, path=path))
        return out

    def default_profile(self) -> "Profile | None":
        profiles = self.profiles()
        if not profiles:
            return None
        for profile in profiles:
            if profile.name == "Default":
                return profile
        return profiles[0]


@dataclass
class Profile:
    browser: Browser
    name: str
    path: str

    # 关键数据文件
    @property
    def bookmarks(self) -> str:
        return os.path.join(self.path, "Bookmarks")

    @property
    def history(self) -> str:
        return os.path.join(self.path, "History")

    @property
    def logins(self) -> str:
        return os.path.join(self.path, "Login Data")

    def counts(self) -> dict[str, int | None]:
        return {
            "bookmarks": count_bookmarks(self.bookmarks),
            "history": sqlite_count(self.history, "urls"),
            "passwords": sqlite_count(self.logins, "logins"),
        }

    def __str__(self) -> str:  # pragma: no cover - 展示用
        return f"{self.browser.key}/{self.name}"


# ------------------------------------------------------------------ 注册表

REGISTRY: dict[str, Browser] = {
    b.key: b
    for b in [
        Browser(
            key="quark",
            name="夸克浏览器 Quark",
            darwin=("~/Library/Application Support/Quark",),
            linux=("~/.config/Quark", "~/.config/quark"),
            keychain_services=("Quark Safe Storage",),
            process_hints=("Quark.app",),
            notes="书签另有一份私有加密副本 EncryptedBookmarks2，改完明文 Bookmarks 后由浏览器自行重建",
        ),
        Browser(
            key="tabbit",
            name="Tabbit 浏览器",
            darwin=(
                "~/Library/Application Support/Tabbit Browser",
                "~/Library/Application Support/Tabbit",
            ),
            keychain_services=("Tabbit Browser Safe Storage", "Tabbit Safe Storage"),
            process_hints=("Tabbit Browser.app",),
        ),
        Browser(
            key="chrome",
            name="Google Chrome",
            darwin=("~/Library/Application Support/Google/Chrome",),
            linux=("~/.config/google-chrome",),
            keychain_services=("Chrome Safe Storage",),
            process_hints=("Google Chrome.app",),
        ),
        Browser(
            key="edge",
            name="Microsoft Edge",
            darwin=("~/Library/Application Support/Microsoft Edge",),
            linux=("~/.config/microsoft-edge",),
            keychain_services=("Microsoft Edge Safe Storage",),
            process_hints=("Microsoft Edge.app",),
        ),
        Browser(
            key="brave",
            name="Brave",
            darwin=("~/Library/Application Support/BraveSoftware/Brave-Browser",),
            linux=("~/.config/BraveSoftware/Brave-Browser",),
            keychain_services=("Brave Safe Storage",),
            process_hints=("Brave Browser.app",),
        ),
        Browser(
            key="chromium",
            name="Chromium",
            darwin=("~/Library/Application Support/Chromium",),
            linux=("~/.config/chromium",),
            keychain_services=("Chromium Safe Storage",),
            process_hints=("Chromium.app",),
        ),
        Browser(
            key="vivaldi",
            name="Vivaldi",
            darwin=("~/Library/Application Support/Vivaldi",),
            linux=("~/.config/vivaldi",),
            keychain_services=("Vivaldi Safe Storage",),
            process_hints=("Vivaldi.app",),
        ),
        Browser(
            key="arc",
            name="Arc",
            darwin=("~/Library/Application Support/Arc",),
            keychain_services=("Arc Safe Storage",),
            process_hints=("Arc.app",),
            user_data_subdir="User Data",
        ),
        Browser(
            key="opera",
            name="Opera",
            darwin=("~/Library/Application Support/com.operasoftware.Opera",),
            linux=("~/.config/opera",),
            keychain_services=("Opera Safe Storage",),
            process_hints=("Opera.app",),
        ),
    ]
}


def get(key: str) -> Browser:
    if key not in REGISTRY:
        known = ", ".join(sorted(REGISTRY))
        raise KeyError(f"未知浏览器 “{key}”，已支持：{known}")
    return REGISTRY[key]


def list_browsers() -> list[Browser]:
    return sorted(REGISTRY.values(), key=lambda b: (b.data_root() is None, b.key))


# ------------------------------------------------------------------ 工具函数

def detect_running(browser: Browser) -> bool:
    """判断浏览器是否在运行（进程名或安装路径特征匹配）。"""
    if not browser.process_hints:
        return False
    try:
        out = subprocess.run(["ps", "-Ao", "command"], capture_output=True, text=True).stdout
    except OSError:  # pragma: no cover
        return False
    return any(hint in out for hint in browser.process_hints)


def sqlite_count(path: str, table: str) -> int | None:
    """统计 SQLite 表行数；文件不存在或无权限时返回 None（表示“读不到”，不是 0）。"""
    return safe_scalar(path, f"select count(*) from {table}")


def count_bookmarks(path: str) -> int:
    """数 Bookmarks 文件里的 URL 条数。"""
    import json

    if not os.path.exists(path):
        return 0
    try:
        doc = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    total = 0

    def walk(node) -> None:
        nonlocal total
        if not isinstance(node, dict):
            return
        if node.get("type") == "url":
            total += 1
        for child in node.get("children") or []:
            walk(child)

    for root in (doc.get("roots") or {}).values():
        walk(root)
    return total

"""迁移前的备份与恢复。

任何写操作之前都会把目标浏览器的原始文件整份复制到
``~/.bmigrate/backups/<时间戳>/<浏览器>/<profile>/``，并写一份 manifest.json。
备份失败则整个迁移中止（不做“尽力而为”的写入）。
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

__all__ = ["BACKUP_ROOT", "make", "list_backups", "restore"]

BACKUP_ROOT = Path(os.environ.get("BMIGRATE_HOME", Path.home() / ".bmigrate")) / "backups"

_PROFILE_FILES = (
    "Bookmarks",
    "Bookmarks.bak",
    "History",
    "History-journal",
    "Login Data",
    "Login Data-journal",
    "EncryptedBookmarks2",
    "Preferences",
    "Secure Preferences",
    "Local State",
)


def make(profile, extra_files: tuple[str, ...] = ()) -> Path:
    """备份一个 profile 的关键文件，返回备份目录。"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = BACKUP_ROOT / stamp / profile.browser.key / profile.name
    target.mkdir(parents=True, exist_ok=True)

    copied = []
    for name in _PROFILE_FILES + tuple(extra_files):
        src = os.path.join(profile.path, name)
        if os.path.isfile(src):
            shutil.copy2(src, target / name)
            copied.append(name)
    if not copied:
        raise RuntimeError(f"{profile} 没有任何可备份的数据文件，中止")

    manifest = {
        "created": stamp,
        "browser": profile.browser.key,
        "profile": profile.name,
        "profile_path": profile.path,
        "files": copied,
    }
    (target / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return target


def list_backups() -> list[dict]:
    if not BACKUP_ROOT.exists():
        return []
    out = []
    for stamp_dir in sorted(BACKUP_ROOT.iterdir(), reverse=True):
        if not stamp_dir.is_dir():
            continue
        for browser_dir in stamp_dir.iterdir():
            if not browser_dir.is_dir():
                continue
            for profile_dir in browser_dir.iterdir():
                manifest = profile_dir / "manifest.json"
                if manifest.exists():
                    data = json.loads(manifest.read_text(encoding="utf-8"))
                    data["path"] = str(profile_dir)
                    out.append(data)
    return out


def restore(backup_path: str) -> dict:
    """把备份目录里的文件写回它原来的 profile。"""
    manifest = json.loads((Path(backup_path) / "manifest.json").read_text(encoding="utf-8"))
    profile_path = manifest["profile_path"]
    for name in manifest["files"]:
        src = Path(backup_path) / name
        if src.exists():
            shutil.copy2(src, os.path.join(profile_path, name))
    return manifest

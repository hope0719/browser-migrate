"""从系统钥匙串取 Chromium 的 "Safe Storage" 口令。

macOS 上 Chromium 系浏览器把主密钥放在登录钥匙串里，service 名形如
``"<Browser> Safe Storage"``。第一次读取时系统会弹窗要求授权，这是
操作系统的保护机制，不是本工具在索取权限。
"""

from __future__ import annotations

import os
import subprocess
import sys

__all__ = ["KeychainError", "mac_secret", "resolve_secret"]


class KeychainError(RuntimeError):
    """钥匙串读取失败（通常是用户点了“拒绝”）。"""


def mac_secret(service: str) -> str:
    """返回钥匙串条目的明文口令。"""
    if sys.platform != "darwin":
        raise KeychainError("mac_secret() 仅适用于 macOS")
    proc = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", service, "-w"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise KeychainError(
            f"读取钥匙串条目 “{service}” 失败：{proc.stderr.strip() or '未找到'}\n"
            "  · 如果弹出了授权窗口，请选择“允许”\n"
            f"  · 确认该浏览器确实在本机存过密码（security find-generic-password -s \"{service}\" 可自查）"
        )
    return proc.stdout.strip()


def resolve_secret(browser, override: str | None = None) -> str:
    """按 环境变量 → 命令行 → 钥匙串 的顺序取口令。

    环境变量名：``BMIGRATE_<KEY>_SECRET``，例如 ``BMIGRATE_QUARK_SECRET``。
    """
    env_key = f"BMIGRATE_{browser.key.upper()}_SECRET"
    if os.environ.get(env_key):
        return os.environ[env_key]
    if override:
        return override

    errors = []
    for service in browser.keychain_services:
        try:
            return mac_secret(service)
        except KeychainError as exc:  # 换下一个候选 service 名再试
            errors.append(str(exc))
    raise KeychainError(errors[0] if errors else f"{browser.name} 没有配置钥匙串条目")

"""命令行入口：bmigrate <command>"""

from __future__ import annotations

import argparse
import unicodedata
import os
import sys

from . import backup, bookmarks, browsers, crypto, history, keychain, passwords, shortcuts
from .browsers import Browser, Profile

__all__ = ["main"]

ALL_PARTS = ("bookmarks", "history", "passwords")


# ------------------------------------------------------------------ 辅助输出

def _rule(char: str = "─", width: int = 62) -> str:
    return char * width


def _show(value) -> str:
    return "-" if value is None else str(value)


def _width(text: str) -> int:
    """终端显示宽度：中日韩全角字符占两列。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def _fmt_row(cells: list[str], widths: list[int]) -> str:
    return "  ".join(_pad(str(c), w) for c, w in zip(cells, widths)).rstrip()


def _pick_profile(browser: Browser, name: str | None) -> Profile:
    if name:
        for profile in browser.profiles():
            if profile.name == name:
                return profile
        raise SystemExit(f"{browser.name} 下没有名为 “{name}” 的 profile")
    profile = browser.default_profile()
    if profile is None:
        raise SystemExit(
            f"没找到 {browser.name} 的数据目录，支持的路径：\n  "
            + "\n  ".join(browser.roots() or ("（当前系统不支持）",))
        )
    return profile


def _secret(browser: Browser, override: str | None) -> bytes:
    try:
        return crypto.derive_key(keychain.resolve_secret(browser, override))
    except keychain.KeychainError as exc:
        raise SystemExit(str(exc)) from exc


# ------------------------------------------------------------------ 子命令

def cmd_list(args: argparse.Namespace) -> int:
    rows = [["浏览器", "key", "profile", "书签", "历史", "密码", "运行中"]]
    for browser in browsers.list_browsers():
        if browser.data_root() is None:
            rows.append([browser.name, browser.key, "-", "-", "-", "-", "-"])
            continue
        running = "是" if browsers.detect_running(browser) else ""
        for profile in browser.profiles():
            counts = profile.counts()
            rows.append(
                [
                    browser.name,
                    browser.key,
                    profile.name,
                    _show(counts["bookmarks"]),
                    _show(counts["history"]),
                    _show(counts["passwords"]),
                    running,
                ]
            )
    widths = [max(_width(str(r[i])) for r in rows) for i in range(len(rows[0]))]
    for row in rows:
        print(_fmt_row(row, widths))
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    browser = browsers.get(args.browser)
    profile = _pick_profile(browser, args.profile)
    counts = profile.counts()
    print(f"{browser.name}  ·  profile {profile.name}")
    print(f"  路径      {profile.path}")
    print(f"  书签      {_show(counts['bookmarks'])} 条")
    print(f"  历史      {_show(counts['history'])} 个网址")
    print(f"  密码      {_show(counts['passwords'])} 条")
    print(f"  运行中    {'是' if browsers.detect_running(browser) else '否'}")
    if browser.notes:
        print(f"  备注      {browser.notes}")
    return 0


def cmd_migrate(args: argparse.Namespace) -> int:
    src_browser = browsers.get(args.source)
    dst_browser = browsers.get(args.target)
    if src_browser.key == dst_browser.key:
        raise SystemExit("源浏览器和目标浏览器不能是同一个")

    src = _pick_profile(src_browser, args.from_profile)
    dst = _pick_profile(dst_browser, args.to_profile)
    parts = tuple(p.strip() for p in args.only.split(",")) if args.only else ALL_PARTS
    unknown = [p for p in parts if p not in ALL_PARTS]
    if unknown:
        raise SystemExit(f"--only 里有不认识的项：{', '.join(unknown)}")

    print(f"源   {src_browser.name} / {src.name}  ({src.path})")
    print(f"目标 {dst_browser.name} / {dst.name}  ({dst.path})")
    print(_rule())

    running = browsers.detect_running(dst_browser)
    if running and not args.dry_run:
        if not args.force:
            raise SystemExit(
                f"{dst_browser.name} 正在运行。\n"
                "请先完全退出浏览器，否则写入会被它在退出时用内存数据覆盖。\n"
                "（确认风险后可以加 --force 强制继续）"
            )
        print("⚠ 目标浏览器正在运行，--force 已生效，写入结果可能被覆盖")

    if not args.dry_run and not args.no_backup:
        where = backup.make(dst)
        print(f"已备份目标数据 → {where}")

    if "bookmarks" in parts:
        stats = _migrate_bookmarks(src, dst, args)
        print(
            f"书签      新增 {stats.added} 条（跳过已存在 {stats.skipped_existing}"
            f"，源内重复 {stats.skipped_duplicate}）→ 目标共 {stats.total_after} 条"
        )

    if "history" in parts:
        if not os.path.exists(src.history):
            print("历史      源库不存在，跳过")
        else:
            stats = history.merge(src.history, dst.history, dry_run=args.dry_run)
            flag = "（dry-run，未写回）" if args.dry_run else ""
            print(
                f"历史      新增网址 {stats.new_urls}（复用 {stats.reused_urls}）"
                f"、访问记录 {stats.new_visits}（跳过重复 {stats.skipped_visits}）"
                f" → 目标共 {stats.urls_after} 个网址{flag}"
            )
            if stats.integrity != "ok":
                print(f"  ⚠ 目标历史库完整性检查未通过：{stats.integrity}")

    if "passwords" in parts:
        if not os.path.exists(src.logins):
            print("密码      源库不存在，跳过")
        else:
            src_key = _secret(src_browser, args.src_secret)
            dst_key = _secret(dst_browser, args.dst_secret)
            stats = passwords.merge(src.logins, dst.logins, src_key, dst_key, dry_run=args.dry_run)
            flag = "（dry-run，未写回）" if args.dry_run else ""
            print(
                f"密码      新增 {stats.added} 条（重复跳过 {stats.skipped_duplicate}"
                f"，黑名单/空密码 {stats.skipped_empty}，解密失败 {stats.decrypt_failed}）"
                f"→ 目标共 {stats.total_after} 条{flag}"
            )
            for origin in stats.failures:
                print(f"  ⚠ 解密失败：{origin}")

    print(_rule())
    if args.dry_run:
        print("dry-run 结束，没有修改任何文件")
    else:
        print("完成。建议先用一次真实登录验证密码，确认无误后再删除备份。")
        if any(b.key == "tabbit" for b in (src_browser, dst_browser)):
            print("提示：Tabbit 会在启动时重建 EncryptedBookmarks2 加密副本，属正常现象。")
    return 0


def _migrate_bookmarks(src: Profile, dst: Profile, args: argparse.Namespace):
    if not os.path.exists(src.bookmarks):
        return bookmarks.MergeStats()
    src_doc = bookmarks.load(src.bookmarks)
    dst_doc = bookmarks.load(dst.bookmarks) if os.path.exists(dst.bookmarks) else {
        "roots": {},
        "version": 1,
    }
    stats = bookmarks.merge_into(
        src_doc,
        dst_doc,
        folder_name=args.folder,
        dedupe=not args.keep_duplicates,
    )
    if not args.dry_run:
        bookmarks.save(dst_doc, dst.bookmarks)
    return stats


def cmd_shortcuts(args: argparse.Namespace) -> int:
    """把首页快捷方式（九宫格图标）从 A 搬到 B。"""
    src_browser = browsers.get(args.source)
    dst_browser = browsers.get(args.target)
    if src_browser.key == dst_browser.key:
        raise SystemExit("源浏览器和目标浏览器不能是同一个")

    src = _pick_profile(src_browser, args.from_profile)
    dst = _pick_profile(dst_browser, args.to_profile)
    print(f"源   {src_browser.name} / {src.name}  ({src.path})")
    print(f"目标 {dst_browser.name} / {dst.name}  ({dst.path})")
    print(_rule())

    running = browsers.detect_running(dst_browser)
    if running and not args.dry_run:
        if not args.force:
            raise SystemExit(
                f"{dst_browser.name} 正在运行。\n"
                "首页快捷方式存在 Preferences 里，浏览器退出时会用内存数据整份覆盖，"
                "请先完全退出后再执行。\n（确认风险后可以加 --force 强制继续）"
            )
        print("⚠ 目标浏览器正在运行，--force 已生效，写入结果可能被覆盖")

    renames: dict[str, str] = {}
    for item in args.rename or []:
        if "=" not in item:
            raise SystemExit(f"--rename 需要 URL=标题 的形式，收到：{item}")
        url, title = item.split("=", 1)
        renames[url.strip()] = title.strip()

    if not args.dry_run and not args.no_backup:
        where = backup.make(dst)
        print(f"已备份目标 Preferences → {where}")

    stats = shortcuts.merge(
        src,
        dst,
        dry_run=args.dry_run,
        include_official=args.include_official,
        renames=renames,
        skip=tuple(args.skip or ()),
    )
    flag = "（dry-run，未写回）" if args.dry_run else ""
    print(
        f"快捷方式  新增 {stats.added} 条（已存在 {stats.skipped_existing}，"
        f"官方推送跳过 {stats.skipped_official}，非网页链接跳过 {stats.skipped_scheme}"
        f"，按规则跳过 {stats.skipped_filter}）"
        f"→ 目标共 {stats.total_after} 条{flag}"
    )
    for i, item in enumerate(stats.planned, 1):
        icon = "有图标" if item.favicon else "无图标"
        print(f"  {i:2d}. {item.title[:30]:32s} {item.url[:60]:62s} {icon}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    browser = browsers.get(args.browser)
    profile = _pick_profile(browser, args.profile)
    if not os.path.exists(profile.bookmarks):
        raise SystemExit(f"{profile} 没有书签文件")

    if args.format == "html":
        content = bookmarks.to_html(bookmarks.load(profile.bookmarks), title=browser.name)
        default = f"{browser.key}-bookmarks.html"
    else:
        import json

        content = json.dumps(bookmarks.load(profile.bookmarks), ensure_ascii=False, indent=2)
        default = f"{browser.key}-bookmarks.json"

    out = args.out or default
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(content)
    print(f"已导出 → {out}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """确认目标浏览器的密码库能被自己的密钥解开（迁移后自查用）。"""
    browser = browsers.get(args.browser)
    profile = _pick_profile(browser, args.profile)
    key = _secret(browser, args.secret)
    rows = passwords.decrypt_all(profile.logins, key)
    total = browsers.sqlite_count(profile.logins, "logins")
    encrypted = passwords.count_encrypted(profile.logins)
    print(f"{browser.name} / {profile.name}")
    print(f"  密码条目 {total} 条（有密文 {encrypted} 条），可正常解密 {len(rows)} 条")
    if encrypted and len(rows) < encrypted:
        print("  ⚠ 有条目解不开：可能是别的浏览器密钥写入的数据，或密文版本不受支持")
        return 1
    return 0


def cmd_backups(args: argparse.Namespace) -> int:
    items = backup.list_backups()
    if not items:
        print(f"还没有备份（目录 {backup.BACKUP_ROOT}）")
        return 0
    for item in items:
        print(f"{item['created']}  {item['browser']}/{item['profile']}  {item['path']}")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    manifest = backup.restore(args.path)
    print(f"已把 {len(manifest['files'])} 个文件恢复到 {manifest['profile_path']}")
    return 0


# ------------------------------------------------------------------ 解析器

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bmigrate",
        description="跨浏览器数据迁移：书签 / 历史 / 密码（Chromium 系）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="列出本机检测到的浏览器与数据量")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("info", help="查看某个浏览器的详情")
    p.add_argument("browser")
    p.add_argument("--profile")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("migrate", help="从 A 浏览器迁移到 B 浏览器")
    p.add_argument("--from", dest="source", required=True, help="源浏览器 key，如 quark")
    p.add_argument("--to", dest="target", required=True, help="目标浏览器 key，如 tabbit")
    p.add_argument("--only", help="只迁其中几项，逗号分隔：bookmarks,history,passwords")
    p.add_argument("--folder", default="迁移的书签", help="书签落到目标书签栏的文件夹名，传空串则平铺")
    p.add_argument("--keep-duplicates", action="store_true", help="保留 URL 重复的书签")
    p.add_argument("--from-profile")
    p.add_argument("--to-profile")
    p.add_argument("--dry-run", action="store_true", help="只计算不写盘")
    p.add_argument("--force", action="store_true", help="目标浏览器在运行时也强写（不推荐）")
    p.add_argument("--no-backup", action="store_true", help="跳过自动备份（不推荐）")
    p.add_argument("--src-secret", help="直接给源 Safe Storage 口令，跳过钥匙串")
    p.add_argument("--dst-secret", help="直接给目标 Safe Storage 口令，跳过钥匙串")
    p.set_defaults(func=cmd_migrate)

    p = sub.add_parser("shortcuts", help="迁移首页快捷方式（九宫格图标）")
    p.add_argument("--from", dest="source", required=True, help="源浏览器 key，如 quark")
    p.add_argument("--to", dest="target", required=True, help="目标浏览器 key，如 tabbit")
    p.add_argument("--from-profile")
    p.add_argument("--to-profile")
    p.add_argument("--include-official", action="store_true", help="连官方推送的快捷方式一起搬")
    p.add_argument("--rename", action="append", metavar="URL=标题", help="写入时改写标题，可重复")
    p.add_argument("--skip", action="append", metavar="关键词", help="标题或 URL 含该词则跳过，可重复")
    p.add_argument("--dry-run", action="store_true", help="只计算不写盘")
    p.add_argument("--force", action="store_true", help="目标浏览器在运行时也强写（不推荐）")
    p.add_argument("--no-backup", action="store_true", help="跳过自动备份（不推荐）")
    p.set_defaults(func=cmd_shortcuts)

    p = sub.add_parser("export", help="导出书签为 HTML / JSON")
    p.add_argument("browser")
    p.add_argument("--format", choices=("html", "json"), default="html")
    p.add_argument("--out")
    p.add_argument("--profile")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("verify", help="校验某浏览器的密码库能否正常解密")
    p.add_argument("browser")
    p.add_argument("--profile")
    p.add_argument("--secret")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("backups", help="列出备份")
    p.set_defaults(func=cmd_backups)

    p = sub.add_parser("restore", help="按备份目录恢复")
    p.add_argument("path")
    p.set_defaults(func=cmd_restore)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args) or 0
    except KeyError as exc:
        raise SystemExit(str(exc).strip("'\"")) from exc
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

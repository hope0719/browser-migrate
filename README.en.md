# bmigrate

**English** | [简体中文](README.md)

[![CI](https://github.com/hope0719/browser-migrate/actions/workflows/ci.yml/badge.svg)](https://github.com/hope0719/browser-migrate/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776ab.svg)](pyproject.toml)
[![Dependencies](https://img.shields.io/badge/dependencies-none-success.svg)](bmigrate/crypto.py)
[![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey.svg)](#known-limitations)

Move **bookmarks, history, saved passwords and new-tab shortcuts** between Chromium-based browsers.
Built for **Quark → Tabbit**, ships profiles for Chrome, Edge, Brave, Chromium, Vivaldi, Arc and Opera, and adding another browser takes three lines.

Chrome's built-in "Import bookmarks and settings" only understands the mainstream browsers, **never imports history**, and cannot move data between niche Chromium forks at all. `bmigrate` works on the browser data files directly, so all three data types actually arrive.

![bmigrate list](docs/screenshots/list.png)

## Supported

| Browser | Bookmarks | History | Passwords | NTP shortcuts | Notes |
|---|:--:|:--:|:--:|:--:|---|
| Quark | ✅ | ✅ | ✅ | read ✅ / write ❌ | Also keeps an encrypted `EncryptedBookmarks2`; the browser rebuilds it |
| Tabbit | ✅ | ✅ | ✅ | write ✅ / read ✅ | Rewrites `EncryptedBookmarks2` after import — expected |
| Chrome / Chromium | ✅ | ✅ | ✅ | ❌ | Shortcut layout differs, not wired up |
| Edge | ✅ | ✅ | ✅ | ❌ | |
| Brave / Vivaldi / Opera | ✅ | ✅ | ✅ | ❌ | |
| Arc | ✅ | ✅ | ✅ | ❌ | Profiles live under `User Data/` |
| Firefox / Safari | ❌ | ❌ | ❌ | ❌ | Completely different storage formats |

Platforms: macOS (Keychain), Linux (`peanuts`-style basic storage). Windows DPAPI is **not** supported yet.

## Why copying the files doesn't work

All four of these were hit in practice; each has a comment and a test in the code.

1. **Every browser has its own key.** Rows in `Login Data` hold `v10` + AES-128-CBC ciphertext, and the key comes from that browser's own `<Browser> Safe Storage` Keychain entry. Copy A's ciphertext into B and B cannot decrypt it. The only correct path is **decrypt with A, re-encrypt with B**.
2. **`Bookmarks` carries a checksum.** The top-level `checksum` is an MD5 of the tree; after an external edit the browser may throw the file away. `bmigrate` **removes the checksum** on write so the browser recomputes it at startup. (The algorithm could not be reproduced reliably — 6 candidate orderings all failed to match.)
3. **History joins tables by auto-increment id.** `visits.url` points at `urls.id`, so cross-database moves must remap ids, or visits end up attached to someone else's URL.
4. **`urls.last_visit_time` is `NOT NULL`.** Source databases contain URLs whose visit rows were already expired, so `max(visit_time)` returns NULL and the insert dies.

## Install

```bash
git clone https://github.com/hope0719/browser-migrate.git
cd browser-migrate
python3 -m bmigrate list        # no third-party dependencies
```

As a command:

```bash
pipx install .          # or: pip install --user .
```

Python ≥ 3.9, **zero third-party dependencies** — AES is implemented on the standard library and checked against the FIPS-197 test vector.

## Usage

```bash
# 1. What's on this machine, and how much data does each browser hold?
bmigrate list

# 2. Dry run: count everything, write nothing
bmigrate migrate --from quark --to tabbit --dry-run

# 3. Quit the target browser, then migrate for real
bmigrate migrate --from quark --to tabbit

# Only one data type
bmigrate migrate --from quark --to tabbit --only bookmarks

# Flatten into the bookmarks bar instead of a folder
bmigrate migrate --from quark --to tabbit --only bookmarks --folder ""

# 4. New-tab shortcuts (the icon grid you built by hand on Quark's homepage)
bmigrate shortcuts --from quark --to tabbit --dry-run
bmigrate shortcuts --from quark --to tabbit \
  --skip Datawhale --rename "https://lanbuff.app/=Lanbuff API"

# 5. Post-migration check: can the target decrypt its own password store?
bmigrate verify tabbit

# 6. Export bookmarks alone (HTML imports into any browser)
bmigrate export quark --format html -o quark-bookmarks.html

# Roll back
bmigrate backups
bmigrate restore ~/.bmigrate/backups/20261207-144813/tabbit/Default
```

![bmigrate migrate --dry-run](docs/screenshots/dry-run.png)

Real run from a Quark → Tabbit migration:

```
书签      新增 136 条（跳过已存在 0，源内重复 1）→ 目标共 157 条
历史      新增网址 16621（复用 354）、访问记录 40770（跳过重复 0） → 目标共 21005 个网址
密码      新增 137 条（重复跳过 14，黑名单/空密码 25，解密失败 0）→ 目标共 176 条
```

CLI output is in Chinese (the tool was written for a Chinese-speaking user); every number is printed as plain text, so it stays readable regardless.

![bmigrate verify](docs/screenshots/verify.png)

## Safety

- **Backup before writing.** The target's bookmarks / history / password store are copied to `~/.bmigrate/backups/<timestamp>/<browser>/<profile>/` first. If the backup fails, the migration aborts — no best-effort writes.
- **Refuses to run against a live browser** (default): the browser would overwrite your changes with its in-memory copy on exit. `--force` exists but warns loudly.
- **Atomic writes**: bookmarks go through a temp file + `rename`, mode `600`.
- **No network access.** No uploads, no telemetry.
- **Keychain prompts are the OS's.** macOS asks for permission the first time a `Safe Storage` secret is read; deny it and the tool stops and says so.
- **Reversible**: `bmigrate backups` / `bmigrate restore`.

## Adding a browser

Add one entry to `REGISTRY` in `bmigrate/browsers.py`:

```python
Browser(
    key="mybrowser",
    name="My Browser",
    darwin=("~/Library/Application Support/MyBrowser",),
    keychain_services=("MyBrowser Safe Storage",),
    process_hints=("MyBrowser.app",),
)
```

Profile folders (`Default`, `Profile 1`, …) are discovered automatically, and multiple Keychain service names may be listed as candidates.

## Known limitations

- The **target browser expires history on its own schedule**; re-running the tool re-adds what it dropped. Use `--only` if you want a stable slice.
- Passwords handle Chromium's `v10` (AES-128-CBC) only. Legacy `v11` (GNOME Keyring), Windows DPAPI, and Chrome 127+ App-Bound Encryption are out of scope.
- Bookmarks are deduplicated by URL; browser-private fields such as tags or ratings are dropped.
- Cookies, extensions and autofill are not migrated (same technique applies, just not implemented).
- **NTP shortcuts can only be written into Tabbit's layout** (`account_values.tab_user_prefs.pref_items["newtab.shortcuts"]`). Quark keeps them in `Preferences → browser.user_homepage_navigator_list`, which can be read, but writing back to Quark is not implemented. Quark's own promoted tiles (Netdisk, Quark PPT…) point at `electron://` / `uccd://` internal pages and are skipped by default.
- Shortcuts must be written **while the target browser is fully closed** — it rewrites the whole `Preferences` file from memory on exit.

## Development

```bash
python3 -m unittest discover -s tests -t .
```

27 tests, including the FIPS-197 AES vector and round-trip checks for bookmarks, history remapping and password re-encryption.

```
bmigrate/
├── crypto.py      # standard-library AES-128/256-CBC + PBKDF2
├── keychain.py    # Safe Storage secrets
├── browsers.py    # registry / profile discovery
├── bookmarks.py   # Bookmarks JSON merge, HTML export
├── history.py     # History SQLite merge (dedupe, id remap)
├── passwords.py   # Login Data re-encryption with both keys
├── shortcuts.py   # NTP shortcuts (Quark nav list ↔ Tabbit newtab.shortcuts)
├── backup.py      # backup / restore
├── dbutil.py      # read-only connections (spaced paths, locked DBs)
└── cli.py         # command line
```

## License

MIT · see [CHANGELOG.md](CHANGELOG.md)

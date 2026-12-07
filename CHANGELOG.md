# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-07

### Added

- `bmigrate shortcuts --from X --to Y` — migrate the new-tab shortcut grid (the icon tiles).
  - reads Quark's `browser.user_homepage_navigator_list` and Tabbit's `account_values.tab_user_prefs.pref_items["newtab.shortcuts"]`.
  - skips each browser's own promoted tiles and non-`http(s)` internal schemes (`electron://`, `uccd://`) automatically.
  - `--skip 关键词` drops entries by title/URL substring; `--rename URL=标题` rewrites labels on import.
  - appends with a fresh UUID per entry so source ids never collide, and leaves existing target tiles untouched.
- 9 unit tests for the shortcut module (ordering, dedupe, dry-run, renames, skip filter, unknown layout).

## [0.1.1] - 2026-12-07

### Added

- `README.en.md` — full English documentation, with a language switch on both READMEs.
- `docs/screenshots/` — real terminal output for `list`, `migrate --dry-run` and `verify`.
- GitHub Actions CI: `unittest` + CLI smoke test + `pip install .` entry-point check on Ubuntu and macOS, Python 3.9 to 3.13.
- `passwords.count_encrypted()` and `bmigrate verify` reporting that ignores blacklisted / empty-password rows instead of counting them as decryption failures.

### Fixed

- `bmigrate list` misaligned columns when browser or profile names contain CJK characters; widths are now measured with `unicodedata.east_asian_width` instead of `len()`.
- Python 3.9 compatibility: `from __future__ import annotations` added to every module, so `X | None` annotations no longer raise at import time despite `requires-python = ">=3.9"`.

## [0.1.0] - 2026-12-07

### Added

- First working release: Quark → Tabbit migration of bookmarks, history and passwords.
- `bmigrate list | info | migrate | export | verify | backups | restore`.
- Bookmark merge into `Bookmarks` with the stale `checksum` removed so the browser recomputes it.
- History merge with `urls`/`visits` id remapping and `(url_id, visit_time)` dedupe, safe to run repeatedly.
- Password migration as decrypt-with-source-key → re-encrypt-with-target-key (`v10`, AES-128-CBC, PBKDF2-HMAC-SHA1, 1003 iterations).
- Built-in profiles for Chrome, Chromium, Edge, Brave, Vivaldi, Arc and Opera alongside Quark and Tabbit.
- Automatic backup before every write, live-browser detection, atomic bookmark writes.
- 18 unit tests including the FIPS-197 AES test vector.

[Unreleased]: https://github.com/hope0719/browser-migrate/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/hope0719/browser-migrate/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/hope0719/browser-migrate/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/hope0719/browser-migrate/releases/tag/v0.1.0

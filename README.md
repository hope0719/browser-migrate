# bmigrate

[English](README.en.md) | **简体中文**

[![CI](https://github.com/hope0719/browser-migrate/actions/workflows/ci.yml/badge.svg)](https://github.com/hope0719/browser-migrate/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776ab.svg)](pyproject.toml)
[![Dependencies](https://img.shields.io/badge/dependencies-none-success.svg)](bmigrate/crypto.py)

跨浏览器数据迁移：**书签 / 历史记录 / 密码 / 首页快捷方式**。
原生支持夸克浏览器 → Tabbit，同时内置 Chrome、Edge、Brave、Chromium、Vivaldi、Arc、Opera 的配置，加一个新浏览器只需要改三行注册表。

> Chrome / Edge / Firefox 自带的"导入书签和设置"只能识别主流浏览器，且**从不导入历史、也无法在国产 Chromium 分支之间互导**。这个工具直接操作浏览器本地数据文件，把这三类数据真正搬过去。

![bmigrate list](docs/screenshots/list.png)

## 支持情况

| 浏览器 | 书签 | 历史 | 密码 | 首页快捷方式 | 说明 |
|---|:--:|:--:|:--:|:--:|---|
| 夸克 Quark | ✅ | ✅ | ✅ | 导出 ✅ / 写入 ❌ | 书签另有加密副本 `EncryptedBookmarks2`，由浏览器自行重建 |
| Tabbit | ✅ | ✅ | ✅ | 写入 ✅ / 导出 ✅ | 目标端会重写 `EncryptedBookmarks2`，属正常现象 |
| Chrome / Chromium | ✅ | ✅ | ✅ | ❌ | 快捷方式结构与 Tabbit 不同，未适配 |
| Edge | ✅ | ✅ | ✅ | ❌ | |
| Brave / Vivaldi / Opera | ✅ | ✅ | ✅ | ❌ | |
| Arc | ✅ | ✅ | ✅ | ❌ | profile 在 `User Data/` 子目录 |
| Firefox / Safari | ❌ | ❌ | ❌ | ❌ | 存储格式完全不同 |

平台：macOS（钥匙串读取密钥）、Linux（`peanuts` 基础存储可用）。Windows 的 DPAPI 尚未支持。

## 为什么不能直接复制文件

四种浏览器数据看起来都是"文件"，但直接 `cp` 会坏：

1. **密码是每浏览器一把钥匙**。`Login Data` 里存的是 `v10` + AES-128-CBC 密文，密钥来自系统钥匙串里各自的 `<浏览器> Safe Storage`。把 A 的密文塞进 B，B 解不开。正确做法是 **A 解密 → B 重新加密**。
2. **书签带校验和**。`Bookmarks` 顶层的 `checksum` 是整棵树的 MD5，文件被外部改动后校验失败，浏览器可能整份丢弃。本工具写回时**直接删掉 checksum**，让浏览器启动时自己重算。
3. **历史用自增 id 做外键**。`visits.url` 指向 `urls.id`，跨库搬运必须重映射，否则记录会指向别人的 URL。
4. **`urls.last_visit_time` 是 NOT NULL**。源库里"有 URL 但访问明细已被清理"的记录会让 `max()` 返回 NULL，写入直接失败。

这四条都是实战踩出来的，代码里对应有注释和测试。

## 安装

```bash
git clone https://github.com/hope0719/browser-migrate.git
cd bmigrate
python3 -m bmigrate list        # 不需要任何第三方依赖
```

想装成命令：

```bash
pipx install .
# 或
pip install --user . && bmigrate list
```

要求 Python ≥ 3.9，**零第三方依赖**（AES 是纯标准库实现，用 FIPS-197 标准向量做了回归测试）。

## 用法

```bash
# 1. 看看本机有哪些浏览器、各有多少数据
bmigrate list

浏览器            key       profile  书签  历史   密码  运行中
Google Chrome     chrome    Default  0     -      -     是
Chromium          chromium  Default  0     1      0
Microsoft Edge    edge      Default  0     -      -
夸克浏览器 Quark  quark     Default  137   16975  176   是
Tabbit 浏览器     tabbit    Default  157   20272  176   是
Arc               arc       -        -     -      -     -

# 2. 先干跑一次，只算不写
bmigrate migrate --from quark --to tabbit --dry-run
# 3. 完全退出目标浏览器后再正式迁移
bmigrate migrate --from quark --to tabbit

# 只迁其中一类
bmigrate migrate --from quark --to tabbit --only bookmarks

# 书签不放进文件夹，直接平铺到书签栏
bmigrate migrate --from quark --to tabbit --only bookmarks --folder ""

# 4. 首页九宫格图标（用户在夸克首页手加的快捷方式）
bmigrate shortcuts --from quark --to tabbit --dry-run
bmigrate shortcuts --from quark --to tabbit \
  --skip Datawhale --rename "https://lanbuff.app/=蓝博API"

# 5. 迁移后自查：目标浏览器的密码库能不能用它的密钥全解开
bmigrate verify tabbit

# 6. 单独导出书签（HTML 任何浏览器都能导入）
bmigrate export quark --format html -o quark-bookmarks.html
```

真实运行结果：

![bmigrate migrate --dry-run](docs/screenshots/dry-run.png)

```
源   夸克浏览器 Quark / Default  (…/Application Support/Quark/Default)
目标 Tabbit 浏览器 / Default  (…/Application Support/Tabbit Browser/Default)
──────────────────────────────────────────────────────────────
已备份目标数据 → ~/.bmigrate/backups/20261207-144813/tabbit/Default
书签      新增 136 条（跳过已存在 0，源内重复 1）→ 目标共 157 条
历史      新增网址 16621（复用 354）、访问记录 40770（跳过重复 0） → 目标共 21005 个网址
密码      新增 137 条（重复跳过 14，黑名单/空密码 25，解密失败 0）→ 目标共 176 条
──────────────────────────────────────────────────────────────
```

## 安全设计

- **先备份再动手**：每次写入前把目标浏览器的书签/历史/密码库整份复制到 `~/.bmigrate/backups/<时间戳>/`，备份失败即中止，不做"尽力而为"的写入。
- **检测浏览器是否在运行**：运行中写入会被它在退出时用内存数据覆盖，所以默认拒绝执行（`--force` 可强制，但会明确警告）。
- **原子写入**：书签用临时文件 + `rename`，权限固定 `600`。
- **不联网**：没有任何网络请求，不上传、不遥测。
- **钥匙串授权是操作系统的**：首次读取 `Safe Storage` 时 macOS 会弹窗询问，这是系统保护机制；点"拒绝"工具就会停下并说明原因。
- **可回滚**：`bmigrate backups` 列出备份，`bmigrate restore <路径>` 按备份还原。

迁移后自查（`verify` 只统计有密文的条目，黑名单/空密码不参与）：

![bmigrate verify](docs/screenshots/verify.png)

## 加一个新浏览器

编辑 `bmigrate/browsers.py` 的 `REGISTRY`，加一条就行：

```python
Browser(
    key="mybrowser",
    name="我的浏览器",
    darwin=("~/Library/Application Support/MyBrowser",),
    keychain_services=("MyBrowser Safe Storage",),
    process_hints=("MyBrowser.app",),
)
```

profile 目录（`Default`、`Profile 1`…）会自动发现；钥匙串 service 名可以写多个候选，取第一个读到的。

## 已知限制

- **目标浏览器的历史清理策略**会按自己的规则删旧记录，重复运行工具会把它们再补回来（想避免就加 `--only`）。
- 密码只处理 Chromium 的 `v10`（AES-128-CBC）。更早的 DPAPI/GNOME-Keyring `v11`、以及 Windows Chrome 127+ 的 App-Bound Encryption 不在支持范围。
- 书签按 URL 去重，不保留标签/评分等浏览器私有字段。
- 不会迁移 Cookie、扩展、自动填充表单（同样的原理可以扩展，但目前没做）。
- **首页快捷方式只能写入 Tabbit 结构**（`account_values.tab_user_prefs.pref_items["newtab.shortcuts"]`）。夸克侧在 `Preferences → browser.user_homepage_navigator_list`，可以读出，写回夸克未适配；官方推送的网盘 / 夸克 PPT 等是 `electron://`、`uccd://` 内置页，跨浏览器打不开，默认跳过。
- 快捷方式必须**在目标浏览器完全退出后写入**，否则它退出时会用内存里的整份 `Preferences` 覆盖。

## 开发

```bash
python3 -m unittest discover -s tests -t .   # 27 个用例，含 FIPS-197 向量
```

目录：

```
bmigrate/
├── crypto.py      # 纯标准库 AES-128/256-CBC + PBKDF2
├── keychain.py    # 钥匙串口令
├── browsers.py    # 浏览器注册表 / profile 发现
├── bookmarks.py   # Bookmarks JSON 合并、HTML 导出
├── history.py     # History SQLite 合并（含去重、id 重映射）
├── passwords.py   # Login Data 双密钥重加密
├── shortcuts.py   # 首页快捷方式（夸克 nav 列表 ↔ Tabbit newtab.shortcuts）
├── backup.py      # 备份 / 恢复
├── dbutil.py      # 只读连接（空格路径、库锁定处理）
└── cli.py         # 命令行
```

## License

MIT · 变更记录见 [CHANGELOG.md](CHANGELOG.md)

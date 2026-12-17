# 公开仓库发布审计（v1.15.3，2026-12-16）

这是工程层面的发布审计，不构成法律意见或完整渗透测试。审计对象：`main` 的 v1.15.3 工作树与历史、全部 tags、远端 refs、设置 / 元数据 / 打包 / 文档与本地构建产物。

## 结论先行

- **当前树没有发现真实 API Key / GitHub Token / 私钥被跟踪**，也没有 `.env`、`config.json`、数据库、日志、`.local/`、`dist/` 被跟踪或存在于历史对象中。v1.15.0 的全历史扫描结论仍作为基础，后续新增源码 / 测试 / 文档已复核，无凭据。
- **GitHub 旧交接文档残留已清除（2026-12-16 晚，用户授权）**：历史重写 + 强推后旧 SHA 仍可读取，因此已删除并重建同名仓库。旧 repository id `1496470498` → 新 id `1499296392`；新仓库重建时为 **private**，随后在维护者确认正式发布后改为 **public**。重建时全部 33 refs（main + 32 tags）和 185 个文件树路径与清理前一致。v1.15.2 与 v1.15.3 的提交 / tag 构建于这份干净历史上。
- **旧对象验证**：18 个旧 SHA（含 28 份 `docs/HANDOFF*.md` 副本）的 commit API 返回 422 `No commit found for SHA`，`contents/docs/HANDOFF*.md?ref=<old>` 全部 404；抽样旧 Actions run ID 404；GitHub code search 0 命中。匿名访问旧 SHA 的 commit API 同样返回 422、旧 raw 路径 404。完整证据保存在本地 `.local/verification/github-cleanup/20261216-213354/final-verification.json`（不提交）。
- **正式公开发布（2026-12-16，维护者确认）**：仓库已为 **public**。`v1.15.2` 已发布；随后 GitHub Dependabot 对默认分支报告 43 条 Pillow 12.3.0 安全告警（5 critical / 24 high / 14 medium），全部标记在 Pillow 13.0.0 修复，因此立即发布 **v1.15.3**：`Pillow==13.0.0`，其余代码与 v1.15.2 相同。`v1.15.2` Release 保留为历史并在说明中标注不再建议使用；最新 Release 为 `v1.15.3`。
- 仓库描述与 14 个 topics 已补全；Dependabot alerts / automated security fixes、Secret scanning + Push protection、Private vulnerability reporting、`main` 分支保护均已启用。没有做 GitHub 之外的对外宣传。

## v1.16.0 发布审计（2026-12-17）

- **状态**：基于 `main` / `origin/main` 的 `26f4984`，在工作树中完成 P0 稳定性与发布工程及已知识别的小缺口修复；经维护者确认后提交为 release commit `6af0bb0`，在 HEAD 创建 annotated tag `v1.16.0` 并推送 main / tag，GitHub Actions 3.12 / 3.13 通过后由 `scripts/release.ps1 -Publish` 发布 GitHub Release `v1.16.0`（id `486047448`，2026-12-17T08:33:18Z，<https://github.com/RapidClimb/media-library/releases/tag/v1.16.0>）。
- **版本 / 结构**：`__version__ = 1.16.0` 为唯一版本号来源（`pyproject.toml` 改为动态版本，`tool.setuptools.dynamic.version.attr = "media_library.__version__"`）；数据库 schema **v12** 不变；设置 schema **v6**。新增 `tests/test_version.py`、`scripts/check_release.py`，要求 SemVer、动态版本、CHANGELOG 小节与 `docs/releases/v1.16.0.md` 一致。
- **凭据**：新增 `src/media_library/credentials.py`（ctypes `advapi32` `CredWriteW` / `CredReadW` / `CredDeleteW`），TMDB API Key / v4 Token 保存在当前用户 Windows 凭据管理器的 `MediaLibrary/tmdb-api-key`；`data/config.json` 不再写入 `tmdb_api_key`。旧配置首次加载时自动迁移并移除明文，迁移失败时保留原文件与原值供本次会话使用；凭据写入失败时保存报错且不写半成品配置；环境变量仍优先。测试由 `conftest.py` 的 `memory_credential_store` autouse fixture 使用内存后端，不接触真实凭据库；另用随机临时 target 对真实 Windows 凭据管理器做过一次写入 / 读取 / 更新 / 删除往返验证，完成后已删除该临时凭据（未使用真实 TMDB key）。
- **诊断包隐私**：新增 `src/media_library/diagnostics.py` 与设置页「导出脱敏诊断包…」。仅在用户确认预览文件清单后写入本地 `data/exports`；包内只有 `diagnostics.json`、`summary.txt`、`logs/application.log`（末尾最多 400 行）。`redact_text` 对 Home / Windows / POSIX / UNC 路径、含口令的 URL 用户信息、`api_key` / `access_token` / `token` / `password` 等键值、Bearer 头、JWT 与当前凭据值打码；不读取数据库内容、媒体文件、标题或文件名。测试断言测试用的路径 / 标题片段 / key / JWT / 代理口令均不出现在包内任何文件中。
- **健壮性修复**：设置页读取 DLsite 元数据缓存统计、在线候选缓存统计以及两个缓存清除操作均捕获异常，显示本地化「不可用 / 失败」提示并禁用清除按钮；中英文切换后同样不冒泡（对应 v1.15.3 已知边界）。
- **CI / 发布**：`.github/workflows/ci.yml` 改为 Windows Python **3.12 + 3.13** 矩阵（`fail-fast: false`），测试命令 `pytest -q -W error`；Python 3.12 的矩阵名称仍是 `Test (Windows, Python 3.12)`，保持分支保护所需检查名。新增 `scripts/release.ps1`（Windows PowerShell 5.1+）：默认只做版本 / 干净工作树校验 → Ruff → 测试 → 构建 → 生成并回读自检 `dist/SHA256SUMS.txt`；仅 `-Publish` 才推送缺失的 annotated tag（不 force、不移动已有 tag）、创建 draft Release、上传资产并发布，遇到已有 Release 或 tag 不一致直接中止。GitHub token 经 `git credential fill` 读取，不打印、不写入文件。
- **签名**：新增 [CODE_SIGNING.md](CODE_SIGNING.md) 评估（OV / EV / Azure Trusted Signing / 开源计划的成本、SmartScreen 影响与未来接入清单）；仍未签名，未改动构建签名流程。
- **本地验证**：`pytest -q -p no:cacheprovider -W error` **255 passed**（Python 3.14.6）；Ruff check / format（149 files）、`compileall`、`git diff --check` 通过。GitHub Actions 在 Python 3.12 / 3.13 上均通过：branch main 的 run `50009027917` 与 tag 的 run `50009347654` 均为 success（`-Publish` 前观察到）。
- **发布产物**：`MediaLibrary-Setup-1.16.0.exe`（**86,163,418 B**，SHA-256 `7a88e7d13ef1408fe93800e19ccb9a5b0b8c1b67bb8ac94957834e48ff3403a4`）、`MediaLibrary-1.16.0-portable.zip`（**117,821,054 B**，SHA-256 `2d3cf88b821716ce2b7e2eb51697e8fe369ccc0f2845f120cfa369710a61adbf`）与 `SHA256SUMS.txt`（两行 basename 校验和）；GitHub API 返回的资产 size / SHA-256 digest 与本地 `dist\SHA256SUMS.txt` 一致。本地重新构建会改变哈希，核对已发布资产以 Release 随附的 `SHA256SUMS.txt` 为准。便携自检 / 离屏 GUI smoke / 临时身份隔离安装→自检→升级→卸载均 PASS（针对本地候选构建；证据与细节见 [PACKAGING.md](PACKAGING.md) 的 v1.16.0 摘要及 `.local\verification\v1160_*`，不提交）。
- **未做 / 仍待确认**：未接入代码签名、未做真实外部网络 TMDB key 验证；未重跑 v1.15.3 的快捷方式专项变体（安装器与快捷方式定义未改动）；第三方许可遗留项仍由维护者 / 法务复核。

## 历史重写与旧对象清理（已完成，留档）

- 2026-12-16 用户批准并完成历史重写脱敏：所有提交移除 `docs/HANDOFF*.md`，并用 `--replace-text` 替换旧开发者路径、Windows 用户名与旧私有措辞；31 个旧 tags 重建、main 与 tags 强推。
- 重写 / 强推没有清除 GitHub 的旧对象缓存：之后只读检查确认 18 个旧 SHA 仍可取回，共 28 份 HANDOFF 文档副本，旧 Actions runs 也仍引用旧 SHA。
- 清理前在本地备份了干净 refs（`.local/verification/github-cleanup/pre-delete-backup-20261216-214002/repo-all-refs.bundle`）与当时未提交的工作树补丁；随后经维护者授权，通过 GitHub 网页删除仓库，并用本地 `main`（21c1912）与 32 个 tags 原名称重建私有仓库，恢复 Actions 读权限等设置。
- 验证结果：旧 18 个 SHA 不可访问；旧 Actions runs 404；新 CI run `49810989434`（head 21c1912）成功；仓库默认树无 HANDOFF 路径。细节见交接文档与上面的 `final-verification.json`。
- 当前 `docs/HANDOFF*.md` 不存在于默认分支和任何当前可达历史；内部交接文档只保存在被忽略的 `.local/`，不提交、不分享。

## v1.15.2 发布记录（已被 v1.15.3 取代）

- **版本 / 提交**：`1.15.2`（patch）；`pyproject.toml` 与 `__init__.py` 同步；tag `v1.15.2` 指向发布提交 `49e43fb`（其后 main 仅有 docs-only 审计更新）。数据库 schema **12**、settings schema **5** 不变。
- **变更**：单条在线元数据部分失败保留候选并提示（`metadata.search.partial` 中英）、图片查看器 CJK-aware 中文长路径省略；全仓清理死代码 / 只写属性并合并重复实现（`json_store.write_json_atomic`、`MetadataMatcher._collect_candidates`、`descendant_tag_sets`、`_network_fields`）；修复过滤器畸形值 TypeError、备份父目录、缩略图 / 书签图标 `DecompressionBombError`、DLsite 数字时间戳与封面限流停队列、批量元数据对话框运行中锁、标签别名事务回滚、书签取消后的临时图标；测试 sqlite 连接显式关闭。
- **测试 / lint**：`python -m pytest -q` **233 passed**；`python -m pytest -q -W error` **233 passed**；Ruff check / format、`compileall`、`git diff --check` 通过。
- **产物（历史）**：`MediaLibrary-1.15.2-portable.zip`（113,728,980 B，SHA-256 `6A8C928216C70DE3F00D9671A3F2140744747E78E0E057512EB88A230AC5CECF`）、`MediaLibrary-Setup-1.15.2.exe`（84,523,758 B，SHA-256 `B6119090D9E43F121656D579D62CDCDD00B3C4C9A882F5B82AD080FA086EDFC7`）。该版本使用 Pillow 12.3.0，**不建议继续使用**；请使用 v1.15.3 产物。
- **发布**：GitHub Release `v1.15.2`（id `484979425`）于 `2026-12-16T15:22:18Z` 发布；仓库也在随后由 private 改为 public。

## v1.15.3 发布检查（Pillow 13.0.0 安全更新）

- **依赖 / 版本**：`pyproject.toml` 将 `Pillow==12.3.0` 升为 `Pillow==13.0.0`；`pyproject.toml` 与 `src/media_library/__init__.py` 版本均为 `1.15.3`。Dependabot 对 v1.15.2 的 43 条 Pillow 告警均为 `first_patched_version=13.0.0`。
- **测试**：Pillow 13.0.0 下 `python -m pytest -q -W error` → **233 passed**；Ruff check / format、`compileall`、`git diff --check` 通过。
- **产物**：`dist/MediaLibrary-1.15.3-portable.zip`（117,800,973 B，SHA-256 `BC8ABECD453CE0E5D97BACAB3CF37F0FA765C326EAEDF246688D2CE682F76EB0`）、`dist/installer/MediaLibrary-Setup-1.15.3.exe`（86,147,438 B，SHA-256 `F66D628DBEB477385092586BCA1E92920224C20955AA90D1375C55BC0AB8A0DA`）；旧 1.15.2 本地 dist 已删；构建日志 `.local/verification/v1153_build.log`。
- **便携验收**：`.local/packaging-verify/portable-v1153`；`app/MediaLibrary.exe --self-check` exit 0（version 1.15.3 / frozen=true / schema 12 / settings 5 / ok=true / libmpv_loaded=true / translations_complete=true）；offscreen GUI smoke alive=True responding=True，日志初始化 1.15.3、5 roots、0 errors；日志 `.local/verification/v1153_portable_selfcheck.log`、`v1153_portable_gui_smoke.log`。
- **隔离安装 / 快捷方式**：`.local/verify-variant/MediaLibrary-Setup-1.15.3.exe`（临时身份）在 `.local/install-verify-v1153` 安装→自检→升级→卸载 PASS；`.local/verify-shortcut/MediaLibrary-Setup-1.15.3.exe` 验证 `IconLocation=<test root>\MediaLibrary.ico,0`、ICO 115,762 B、卸载移除 exe / ICO / 快捷方式。日志 `.local/verification/v1153_install_verify_variant.log`、`v1153_shortcut_verify.log`。仓库 `verify_install.ps1` 的安全守卫未改；真实安装 / 真实桌面 / 真实媒体未触碰。
- **GitHub Release**：`v1.15.3` 为最新 Release，包含说明与两个资产；`v1.15.2` Release 说明已加“不安全，请使用 v1.15.3”提示；Dependabot PR #1（Pillow 12.3.0 → 13.0.0）已在代码中落实并关闭。

## 公开状态、安全设置与后续维护

- **仓库状态**：public，默认分支 `main`，GitHub 识别 License 为 GPL-3.0；描述与 14 个 topics 已设置；最新 Release 为 `v1.15.3`。
- **Security 设置（已启用）**：Dependabot vulnerability alerts、automated security fixes、Secret scanning、Secret scanning push protection、Private vulnerability reporting；`main` 分支保护要求 `Test (Windows, Python 3.12)` 状态检查（strict=true），禁止 force push 与分支删除；`enforce_admins=false` 允许管理员紧急绕过。Secret scanning non-provider patterns / validity checks 未启用，可按需在 Settings 打开。
- **Actions**：Windows + Python 3.12 CI 在远端成功运行；v1.15.3 及最终文档提交的 CI 结果以 Actions 页最新记录为准。`actions/checkout` / `setup-python` 仍为 v4 / v5 标签，可考虑固定到 commit SHA。
- **第三方许可 / 分发**：[THIRD_PARTY.md](THIRD_PARTY.md) 记录了 libmpv LGPL、PySide6 / Qt、Pillow、Saira OFL、Logo 与凭据核对清单；已随包附带 GPL `LICENSE`、`THIRD_PARTY.md`、libmpv 的 `LICENSE.LGPL` / `build-details.md` 与 Saira OFL。上游许可文本 / 署名（尤其 PySide6 / Qt、Pillow）是否需要在后续二进制中进一步补齐，仍建议由维护者 / 法律顾问复核；本审计不构成法律意见。没有代码签名，SmartScreen 可能提示未知发布者。
- **凭据**：v1.15.3 及以前 TMDB API Key / Read Access Token 为本机 `data/config.json` 明文（或环境变量）；v1.16.0 本地候选起改为 Windows 凭据管理器并自动迁出旧明文（见上）。任何时候都不要提交 / 分享凭据；若怀疑泄露请吊销并重生成。

## 已知限制（非阻塞）

- Windows-only：Win32 卷 / Job Object / Inno Setup；不支持 macOS / Linux。
- 没有代码签名、自动更新；安装器 / 便携包由本地脚本生成，GitHub Release 资产由维护者正式发布。
- v1.15.3 时 CI 为 Windows + Python 3.12；v1.16.0 本地候选已加 Python 3.13 矩阵（尚未远端运行），本地开发环境 Python 3.14.6。TMDB 仅有 Fake HTTP 自动化测试，未做真实 key 网络验证；未做法务审计与真实高 DPI / 多显示器全流程点验。
- 媒体维护工具（去重、缺失文件重联、批量重命名 / 移动）、通用自定义字段、插件 / 外部服务同步：按用户要求延后；IGDB 仍为未实现占位。
- README 保留历次版本流水，适合后续拆到独立 CHANGELOG。
- v1.15.3 时未处理的已知边界：设置页读取 DLsite 缓存统计时若底层数据库已损坏，异常仍可能冒泡；**v1.16.0 本地候选已修复**（统计与清除操作均捕获异常并显示本地化提示），见上。

## 本轮明确没有做

- 没有做 GitHub 之外的宣传推广。
- 没有触碰真实安装目录 / 真实媒体 / 个人 `data/config.json`；所有构建与安装验证只在 `.local/` 隔离目录使用合成数据。
- 没有为公开 Release 提供代码签名或自动更新；未重新做真实外部网络 key 验证。

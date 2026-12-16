# 公开仓库发布审计（v1.15.2，2026-12-16）

这是工程层面的发布审计，不构成法律意见或完整渗透测试。审计对象：`main` 的 v1.15.2 工作树与历史、全部 tags、远端 refs、设置 / 元数据 / 打包 / 文档与本地构建产物。

## 结论先行

- **当前树没有发现真实 API Key / GitHub Token / 私钥被跟踪**，也没有 `.env`、`config.json`、数据库、日志、`.local/`、`dist/` 被跟踪或存在于历史对象中。v1.15.0 的全历史扫描结论仍作为基础，本轮新增源码 / 测试 / 文档已人工复核，无凭据。
- **GitHub 旧交接文档残留已清除（2026-12-16 晚，用户授权）**：历史重写 + 强推后旧 SHA 仍可读取，因此已删除并重建同名仓库。旧 repository id `1496470498` → 新 id `1499296392`；新仓库重建时为 **private**，随后在维护者确认正式发布后改为 **public**。重建时全部 33 refs（main + 32 tags）和 185 个文件树路径与清理前一致。随后 v1.15.2 的代码 / 文档提交、tag 与发布材料构建于这份干净历史上。
- **旧对象验证**：18 个旧 SHA（含 28 份 `docs/HANDOFF*.md` 副本）的 commit API 返回 422 `No commit found for SHA`，`contents/docs/HANDOFF*.md?ref=<old>` 全部 404；抽样旧 Actions run ID 404；现存 Actions run 只引用当前可达提交；GitHub code search `HANDOFF user:RapidClimb` 等 3 个查询均 0 命中。完整证据保存在本地 `.local/verification/github-cleanup/20261216-213354/final-verification.json`（不提交）。
- **v1.15.2 验证**：**233 passed**（标准与 `pytest -W error` 均通过）；Ruff check / format、`compileall`、`git diff --check` 通过；便携自检、offscreen GUI smoke、隔离身份安装→自检→升级→卸载、快捷方式验证均 PASS。产物与 SHA-256 见 [PACKAGING.md](PACKAGING.md) 的 v1.15.2 摘要。
- **正式发布（2026-12-16，维护者确认）**：仓库已改为 **public**；GitHub Release `v1.15.2`（id `484979425`）已发布（非草稿 / 非 prerelease，`published_at=2026-12-16T15:22:18Z`），两个资产对匿名客户端可下载且大小与摘要一致。仓库描述与 14 个 topics 已补全；Dependabot alerts / automated security fixes、Secret scanning + Push protection、Private vulnerability reporting、`main` 分支保护均已启用。没有做 GitHub 之外的对外宣传。

## 历史重写与旧对象清理（已完成，留档）

- 2026-12-16 用户批准并完成历史重写脱敏：所有提交移除 `docs/HANDOFF*.md`，并用 `--replace-text` 替换旧开发者路径、Windows 用户名与旧私有措辞；31 个旧 tags 重建、main 与 tags 强推。
- 重写 / 强推没有清除 GitHub 的旧对象缓存：之后只读检查确认 18 个旧 SHA 仍可取回，共 28 份 HANDOFF 文档副本，旧 Actions runs 也仍引用旧 SHA。
- 清理前在本地备份了干净 refs（`.local/verification/github-cleanup/pre-delete-backup-20261216-214002/repo-all-refs.bundle`）与当时未提交的工作树补丁；随后经维护者授权，通过 GitHub 网页删除仓库，并用本地 `main`（21c1912）与 32 个 tags 原名称重建私有仓库，恢复 Actions 读权限等设置。
- 验证结果：旧 18 个 SHA 不可访问；旧 Actions runs 404；新 CI run `49810989434`（head 21c1912）成功；仓库默认树无 HANDOFF 路径。细节见交接文档与上面的 `final-verification.json`。
- 当前 `docs/HANDOFF*.md` 不存在于默认分支和任何当前可达历史；内部交接文档只保存在被忽略的 `.local/`，不提交、不分享。

## v1.15.2 发布准备检查

- **版本**：`pyproject.toml` 与 `src/media_library/__init__.py` 均为 `1.15.2`；tag `v1.15.2` 指向发布提交 `49e43fb`（main 之后仅有 docs-only 审计更新）。数据库 schema **12**、settings schema **5** 不变。
- **变更**：单条在线元数据部分失败保留候选并提示（`metadata.search.partial` 中英）、图片查看器 CJK-aware 中文长路径省略；全仓清理死代码 / 只写属性并合并重复实现（`json_store.write_json_atomic`、`MetadataMatcher._collect_candidates`、`descendant_tag_sets`、`_network_fields`）；修复过滤器畸形值 TypeError、备份父目录、缩略图 / 书签图标 `DecompressionBombError`、DLsite 数字时间戳与封面限流停队列、批量元数据对话框运行中锁、标签别名事务回滚、书签取消后的临时图标；测试 sqlite 连接显式关闭。
- **测试 / lint**：`python -m pytest -q` → **233 passed**；`python -m pytest -q -W error` → **233 passed**；`python -m ruff check .`、`python -m ruff format --check .`、`python -m compileall -q src/media_library tests`、`git diff --check` 通过。
- **打包**：`dist/MediaLibrary-1.15.2-portable.zip`（113,728,980 B，SHA-256 `6A8C928216C70DE3F00D9671A3F2140744747E78E0E057512EB88A230AC5CECF`）、`dist/installer/MediaLibrary-Setup-1.15.2.exe`（84,523,758 B，SHA-256 `B6119090D9E43F121656D579D62CDCDD00B3C4C9A882F5B82AD080FA086EDFC7`）；旧 1.15.1 dist 已删。构建日志 `.local/verification/v1152_build.log`。
- **便携验收**：解压到 `.local/packaging-verify/portable-v1152`；`app/MediaLibrary.exe --self-check` exit 0，version 1.15.2 / frozen=true / schema 12 / settings 5 / ok=true / libmpv_loaded=true；offscreen GUI smoke alive=True responding=True，日志初始化版本 1.15.2、5 roots、0 errors。日志 `.local/verification/v1152_portable_selfcheck.log`、`v1152_portable_gui_smoke.log`。
- **隔离安装 / 快捷方式**：临时身份变体 `.local/verify-variant/MediaLibrary-Setup-1.15.2.exe`（不同 AppId / 名称，忽略真实安装预检）在 `.local/install-verify-v1152` 完成安装→自检→升级→卸载 PASS；快捷方式变体重定向 `{autodesktop}` 到测试根，确认 `IconLocation=<test root>\MediaLibrary.ico,0`、ICO 115,762 B、卸载后 exe / ICO / 快捷方式均移除。日志 `.local/verification/v1152_install_verify_variant.log`、`v1152_shortcut_verify.log`。仓库 `packaging/verify_install.ps1` 的安全守卫未改，真实安装 / 真实桌面未触碰。
- **文档**：README 当前进度与 v1.15.2 说明、[PACKAGING.md](PACKAGING.md)、[ROADMAP.md](ROADMAP.md) 已更新；本审计文件更新到清理后真实状态。

## 公开状态、安全设置与后续维护

- **公开状态与后续发布**：仓库为 public，Release `v1.15.2` 已发布。后续变更应继续满足 `main` 的 required check（`Test (Windows, Python 3.12)`），并避免修改已发布的 tag / 历史。
- **Security 设置（已启用）**：Dependabot vulnerability alerts、automated security fixes、Secret scanning、Secret scanning push protection、Private vulnerability reporting 均启用；`main` 分支保护要求 `Test (Windows, Python 3.12)` 状态检查（strict=true），禁止 force push 与分支删除；`enforce_admins=false` 允许管理员紧急绕过。Secret scanning non-provider patterns / validity checks 仍未启用，可按需在 Settings 打开。
- **依赖更新**：Dependabot 已开 PR #1（`pillow 12.3.0 → 13.0.0`，CI 成功，未合并）；v1.15.2 产物仍使用固定 `Pillow==12.3.0` 构建。合并依赖升级后应重新测试并发布新版本 + 新哈希。
- **Actions**：Windows + Python 3.12 CI 在远端成功运行：重建后 v1.15.1 的 run `49810989434`、v1.15.2 提交 `49e43fb` 的 `49826270793` / `49826270583`、发布时 main 的 `49827938434` 均成功，Dependabot 检查也成功。`actions/checkout` / `setup-python` 仍为 v4 / v5 标签，可考虑固定到 commit SHA。
- **第三方许可 / 分发**：[THIRD_PARTY.md](THIRD_PARTY.md) 记录了 libmpv LGPL、PySide6 / Qt、Pillow、Saira OFL、Logo 与凭据核对清单；已随包附带 GPL `LICENSE`、`THIRD_PARTY.md`、libmpv 的 `LICENSE.LGPL` / `build-details.md` 与 Saira OFL。上游许可文本 / 署名（尤其 PySide6 / Qt、Pillow）是否需要在后续二进制中进一步补齐，仍建议由维护者 / 法律顾问复核；本审计不构成法律意见。没有代码签名，SmartScreen 可能提示未知发布者。
- **凭据**：TMDB API Key / Read Access Token 为本机 `data/config.json` 明文（或环境变量），不要提交 / 分享；若怀疑泄露请吊销并重生成。

## 已知限制（非阻塞）

- Window-only：Win32 卷 / Job Object / Inno Setup；不支持 macOS / Linux。
- 没有代码签名、自动更新；安装器 / 便携包由本地脚本生成，v1.15.2 的 GitHub Release 资产已正式发布。
- CI 为 Windows + Python 3.12；本地开发环境 Python 3.14.6。TMDB 仅有 Fake HTTP 自动化测试，未做真实 key 网络验证；未做法务审计与真实高 DPI / 多显示器全流程点验。
- 媒体维护工具（去重、缺失文件重联、批量重命名 / 移动）、通用自定义字段、插件 / 外部服务同步：按用户要求延后；IGDB 仍为未实现占位。
- README 保留历次版本流水，适合后续拆到独立 CHANGELOG。
- 本轮未处理、且不影响当前验证的已知边界：设置页读取 DLsite 缓存统计时若底层数据库已损坏，异常仍可能冒泡；可在后续迭代加入独立错误提示。

## 公开发布后验证（2026-12-16）

- 匿名请求 GitHub API 确认仓库 `private=false`、`visibility=public`、GitHub 识别 License 为 GPL-3.0；默认分支 `main`。
- 匿名请求 Release API 返回 `v1.15.2`（`draft=false`、`prerelease=false`）；两个资产的匿名 HEAD 下载均为 HTTP 200，Content-Length 与本地一致（84,523,758 B / 113,728,980 B）；raw README 与仓库网页 HTTP 200。
- 匿名请求旧 SHA（`29ce723`、`4e0f0bf`）的 commit API 返回 422 `No commit found for SHA`，旧 SHA 下的 `raw…/docs/HANDOFF.md` 返回 404；`main` 的 `docs/HANDOFF.md` 也 404。说明公开后旧交接文档仍不可取回。

## 本轮明确没有做

- 已按维护者授权把仓库改为 public 并发布 v1.15.2 Release；没有做 GitHub 之外的宣传推广。
- 没有触碰真实安装目录 / 真实媒体 / 个人 `data/config.json`；所有构建与安装验证只在 `.local/` 隔离目录使用合成数据。
- 没有为公开 Release 提供代码签名或自动更新；未重新做真实外部网络 key 验证。

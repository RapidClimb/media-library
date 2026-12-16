# 公开仓库准备审计（v1.15.0，2026-12-16）

这是工程层面的发布审计，不构成法律意见或完整渗透测试。审计对象：`main` 的 v1.15.0 工作树、全部历史提交（本轮完成时 68 个）、远端 refs（`git ls-remote`）、设置 / 元数据 / 打包 / 文档与本地构建产物。`docs/HANDOFF*.md` 等内部笔记不是产品功能说明，保留在仓库内时请按开发记录看待。

## 结论先行

- **当前树没有发现真实 API Key / GitHub Token / 私钥被跟踪，也没有 `.env`、`config.json`、数据库、日志、`.local/`、`dist/` 被跟踪或存在于历史对象中。** 建议继续保持本机 `data/config.json` 与 `.local/` 不出现在 Git 中。
- **当前树已经清理了个人本地路径、Windows 用户名与“私有测试版”公开措辞**；剩余的人名 / GitHub handle / 仓库 URL 是署名与 User-Agent 所需，属有意保留。
- **提交历史无法被当前 commit 清理**：旧提交仍包含脱敏前的本地路径、Windows 用户名与早期内部交接 / 发布说明文档。仓库一旦公开，这些历史也会可见。如介意，公开前请重写历史（例如 `git filter-repo` 或新建干净 history / orphan 分支）；本轮**没有擅自重写**。
- 仓库可见性、GitHub Actions 首次运行、Secret scanning / push protection、Dependabot、Private vulnerability reporting、分支保护、Release 上传与第三方二进制许可复核仍需维护者在 GitHub / 法务层面决定。本轮未将仓库改为公开、未创建 GitHub Release、未上传安装包。

## 已经修复 / 改进的内容

1. **在线元数据来源设置**：设置页可启用/停用 Steam、Bangumi、VNDB、TMDB，并填写 TMDB API Key / Read Access Token；settings schema 升 v5；provider 动态读取；单条 / 批量 / 全部在线与状态显示都尊重开关。
2. **凭据日志脱敏**：在线 provider 传输异常不再包含请求 URL 或原始异常文本，并以 `from None` 去掉异常链，避免 TMDB v3 `api_key` 出现在错误消息或日志；v4 Token 走 Bearer 头而不放 URL。候选缓存 / 导出 / 自检不包含凭据。
3. **打包数据补漏**：`pyproject.toml` 的 package-data 增加 `assets/branding/*`（此前 wheel / 非 PyInstaller 安装缺 Logo 素材与署名 README）；新增 `[project.urls]`。实建 wheel 检查包含 ico/png/README、Saira 字体与 OFL、两份 locale。
4. **移除“私有测试版”文案**：设置页 About 摘要（中英）、README 概览 / 许可证、CONTRIBUTING、指南均改为公开可用的中性说明；指南补充来源开关、TMDB key 与批量匹配入口；英文设置侧栏标签缩写避免截断。指南中提到凭据保存在本机 `data/config.json`（明文）、环境变量覆盖、不写日志。
5. **README / CONTRIBUTING / Issue 模板**：README 增加 v1.15.0 功能概览与当前版本说明，修正阶段 3/6/7 中已过时的“尚未实现”描述；CONTRIBUTING 去掉GitHub 仓库 / 禁止公开等旧措辞，改为 QPainter / 无 QSS / `source_enabled` / 迁移规范；Issue 模板不再写死旧 `v1.3.x`；新增 [SECURITY.md](../SECURITY.md)。
6. **第三方许可记录**：[THIRD_PARTY.md](THIRD_PARTY.md) 新增分发前核对（libmpv LGPL、PySide6、Pillow、字体、Logo、凭据）。`[METADATA_SOURCES.md](METADATA_SOURCES.md)` 更新到 v1.14/1.15 的字段、缓存与设置页入口。
7. **隐私清理（当前树）**：文档中的开发者盘符路径、安装盘路径、Windows 用户名替换为通用路径；截图主图用中性临时路径重新生成（临时目录已删），docs/screenshots 新增 `settings-sources.png`。`docs/HANDOFF*.md` 的发布说明 / GitHub 仓库措辞改写为历史说明；`.gitignore` 增加 `config.json`。
8. **测试 / 构建**：完整测试、lint、干净导出测试、wheel 构建、便携自检与隔离安装验证均通过（见下）。

## 验证证据

- **完整开发环境**：`python -m pytest -q` → **226 passed**；`python -m ruff check .` 与 `ruff format --check .` 通过；`python -m compileall -q src/media_library` 通过；`python -m pip check` → `No broken requirements found`。
- **干净导出**：把 Git 跟踪 + 新增文件复制到不含 `.local/`、`.venv/`、`dist/` 的目录（无 libmpv），以 `PYTHONPATH=src` 跑全量 pytest：**219 passed, 7 skipped**（7 个均因 `.local/libmpv` 缺失而 skip：6 个 playback + 1 个 selfcheck）。
- **Wheel**：`pip wheel . --no-deps --no-build-isolation` 成功；检查 wheel 内含 `media_library/assets/branding/{README.md,*.ico,*.png}`、`assets/fonts/{Saira.ttf,Saira-OFL.txt}`、`locales/{en,zh_CN}.json`。
- **打包**：`dist/MediaLibrary-1.15.0-portable.zip`（113,729,505 B，SHA-256 `88BD961B67F7DBF2EF23A08E01B77DA3CC81B7E9B321CB45975FFA46E211FA74`）；`dist/installer/MediaLibrary-Setup-1.15.0.exe`（84,403,300 B，SHA-256 `83F86B1A8175B1521DF611C1AC66246CF8DD992DE55A52BC5AB0743A9848D0EA`）。旧 1.14.1 dist 已删。构建日志 `.local/verification/v115_build.log`。
- **便携自检**：`.local/packaging-verify/portable-v1150` → exit 0，`app_version=1.15.0`、`schema=12`、`settings_schema=5`、`ok=true`、`libmpv_loaded=true`；offscreen GUI 启动 4 秒存活且 `responding=True`；日志 `.local/verification/v1150_portable_selfcheck.log`、`v1150_portable_gui_smoke.log`。构建包 `app/THIRD_PARTY.md` 已含新段，`_internal/media_library/assets/branding` 有 ico/png/README。
- **隔离身份安装**：临时 AppId/名称变体 `.local/verify-variant/MediaLibrary-Setup-1.15.0.exe` 对 `.local/install-verify-v1150` 完成安装 → 自检 → 升级（保留 data / 分类目录 sentinel）→ 卸载 **PASS**；仓库 `packaging/verify_install.ps1` 与真实安装未改动/未触碰；日志 `.local/verification/v1150_install_verify_variant.log`。
- **自动化密钥 / 隐私扫描**（read-only 脚本在忽略的 `.local/`，结果 `.local/verification/public_audit_data.json`）：
- 扫描当前全部已跟踪文件与全部历史提交 diff（`git log --all -p`），查找 GitHub PAT / GitHub fine-grained PAT / OpenAI `sk-` / AWS `AKIA` / Google `AIza` / JWT / 私钥头 / 字面量 `api_key|secret|password|token = '...'`：**当前树与历史均无命中**（历史前缀匹配另用 `git log --all -G` 复核；全部 806 个历史 blob 对象已查大小，最大即当前透明 PNG 1,231,905 B）。
  - 检查可疑路径（`.env`、`config.json`、`*.db`、`*.sqlite*`、`*.log`、`*.pem`、`*.key`、`.local/`、`dist/`、`build/`、`__pycache__/` 等）：**当前树与历史均无跟踪**。
  - 历史作者仅 `RapidClimb <362709808+RapidClimb@users.noreply.github.com>`；当前最大跟踪文件 1.23 MB（透明 Logo PNG）；历史无 >1.5 MB 的 blob。远端的旧 tag 也属于公开历史的一部分。
  - 清理后当前树的隐私命中只剩：`RapidClimb` / 中文署名（GitHub URL、User-Agent、素材署名、许可 / 审计有意引用）、`127.0.0.1` / `localhost` 测试与代理示例、测试 / 文档里的 TODO 字样、Inno 脚本的 `GetDriveTypeW@kernel32.dll` 误报。**历史命中仍有旧本地路径、Windows 用户名、旧交接文档**（见“未解决 / 待你决定”）。
- **安全规则**：`ruff check --select S src/media_library` 报 21 条，逐条复核：S608 全部为常量表名（`_EXPORT_TABLES` 元组）、固定占位符（`IN (?,?,...)`）或仅从内部常量选择字段名的 `_effective_field_sql`（如 `title` / `release_date`）；S310 的 URL 来自固定来源常量或经 `MetadataCandidate` http(s) 校验、查询词经 `urllib.parse.urlencode`；S603 的 `sample_media` 只调用 imageio-ffmpeg 提供的已知路径并以参数列表执行。未发现用户输入拼进 SQL / shell。产线代码无 `eval`、`pickle`、`shell=True`、`os.system`。原始码的 `exec(` 命中仅为 `QApplication.exec()`。

## 仍需你决定或操作

### A. 是否重写提交历史（建议在公开前决定）

如果公开现有仓库，GitHub 会显示全部历史提交（68 个）及旧 tag 内容，其中旧版文档包含：

- 开发者本机路径、Windows 用户名（当前树已替换，历史仍可检索）；
- 内部开发交接笔记、真实安装盘路径 / 当时的用户库状态笔记、旧“GitHub 仓库 / 发布说明”描述；
- 开发过程的临时构建 / 安装验证记录（均无真实密钥，扫描未发现凭据）。

可选方案：

1. **接受历史**（最简单；没有凭据泄漏，但隐私与内部记录会被看到）；
2. **公开前重写历史**（例如 `git filter-repo --path docs/HANDOFF.md ...` 或对 docs 做替换；需要强推 main 与重建 tags，会改变所有 tag commit hash，风险高，建议先备份 / 单独 clone 测试）；
3. **用干净历史创建新的公开仓库 / orphan commit**（只保留清理后的当前树与一个新初始 commit，再按需重新打 tags；对已经私有协作的团队来说历史连续性会丢失，但对首次公开较干净）。

本轮未执行任何历史重写或强推。若选择 2/3，请明确告知；重写后需要重新验证并推送。

### B. GitHub 网页端（需要维护者权限，本轮无法代替）

- 确认仓库描述、主页、Topics、README 截图在 GitHub 上渲染正常；确认 GitHub 将 `LICENSE` 识别为 **GPL-3.0**。
- **Security**：启用 Secret scanning 与 Push protection、Dependabot alerts / security updates、Private vulnerability reporting；检查 Actions 的 fork PR 权限设置。
- **Actions**：`.github/workflows/ci.yml` 存在（Windows + Python 3.12，ruff + pytest，只读权限、不发布资产），但本轮没有观察到它在远端实际运行。公开 / push 后在 Actions 页确认首次运行绿；可把 `actions/checkout` / `setup-python` 进一步固定到 commit SHA（当前为 v4 / v5 标签）。
- **分支保护**：建议对 `main` 要求 PR / 至少测试通过 / 禁止 force push；决定是否公开 `feature/*` 分支（远端目前只有 `main` 与 tags）。
- **不要直接上传二进制 Release**：代码签名、libmpv LGPL 与 PySide6 许可、源码提供方式、第三方 LICENSE 随附范围需先复核；`docs/THIRD_PARTY.md` 已列清单，但不构成法律意见。本次只准备源码仓库，不包含构建产物。
- 公开后首轮请检查：所有旧 tag 的源码仍与 `LICENSE` 一致、无意外凭证出现在 GitHub 的 secret scanning 提示中、Issue 模板可正常使用。

### C. 版本与已知限制（非阻塞，但应知道）

- **Windows-only**：使用 Win32 卷 / Job Object / Inno Setup；没有 macOS / Linux 支持。
- **API Key 为本机明文** `data/config.json`（用户目录权限保护；无 OS keyring / DPAPI 加密）。环境变量优先；若设备多人共用，请保护该文件。可在下一版本改用系统凭据库。
- **没有代码签名 / 自动更新**；安装器与便携包由本地脚本生成，官方没有 Release 资产上传。
- **CI 只在 Windows 3.12 配置**，没有看到远端实际运行记录；本地开发环境为 Python 3.14.6。
- **未实现（用户延后）**：媒体维护（去重、缺失文件重联、批量重命名 / 移动）、通用自定义字段、插件 / 外部服务同步、macOS / Linux 支持。
- **已知小问题**：图像查看器长路径标题仍用 `QFontMetrics.elidedText`（中文路径可能省略不精确，纯外观）；单条 MetadataDialog 在“全部在线”部分来源失败但仍有候选时不显示 partial 警告（批量有）；封面绑定后同步下载可能短暂卡顿；README 仍保留很长的历史版本流水，虽已加“当前功能概览”与历史说明，建议长期精简到独立 CHANGELOG。
- **第三方许可**：已记录来源与分发核对清单，但未做法律审查；如果只是公开源代码，GPL-3.0-only 义务较清晰；一旦上传含 libmpv / PySide6 / Qt 的二进制安装包，请按清单补全许可证文本、源码 / 替换库说明。
- **`docs/HANDOFF*.md` / PACKAGING 验证日志** 仍是内部开发记录（已脱敏当前树）；如果希望公开仓库更简洁，可在公开前移到 `.local/internal-docs/`（同样需要考虑历史遗留）。

## 本轮明确没有做

- 未把 GitHub 仓库改为公开、未修改 GitHub 仓库设置；未创建 Release、未上传安装包、未对外宣传。
- 未重写 git 历史、未强推、未改 tags；未删除历史内部文档。
- 未触碰真实安装目录 / 真实媒体 / E 盘数据；所有构建与安装验证只在 `.local/` 隔离目录使用合成数据。
- 未做真实外部网络 key 验证（TMDB 流量仅 Fake HTTP 测试）、未做法务审计、未做真实显示器高 DPI / 多显示器全流程点验。

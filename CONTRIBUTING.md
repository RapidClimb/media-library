# 参与 Media Library

感谢你愿意改进这个本地优先的媒体库。项目采用 **GPL-3.0-only**（见 [LICENSE](LICENSE)）；提交贡献即表示同意你的贡献按同一许可证发布。

> 本项目采用 workflow-kit 1.0.0（Tier B，见 [工作流采纳记录](docs/workflow/ADOPTION.md)）。接手先运行 `pwsh -NoProfile -File .\scripts\workflow\context.ps1 -ProjectRoot .`，提交前运行 `pwsh -NoProfile -File .\scripts\workflow\check-workflow.ps1 -ProjectRoot .`（自动调用文档检查）；新项目 / 大改动先按 `docs/plans/` 写方案并等 Owner 接受。

## 开发环境

- Windows 10/11 x64，Python 3.14+（当前 CI 只验证 3.14）。依赖见 [pyproject.toml](pyproject.toml)。
- 所有项目 PowerShell 脚本、CI 与维护命令只使用 PowerShell 7（`pwsh`）；脚本包含 `#requires -Version 7.0`；不再支持 Windows PowerShell 5.1 / `powershell.exe`。
- 推荐使用 `scripts/bootstrap_release_env.ps1` 创建的干净环境 `.local\release-env`（PyPI PySide6 6.12.1）。旧 `.venv` 为 Anaconda 环境，不作为验证 / 构建依据。
- **mypy / 发布环境**：旧 `.venv` 复用 Anaconda PySide6 缺少 `py.typed`，直接运行 mypy 会跳过 Qt 类型并可能漏报；与 CI 等价的检查与最终构建使用 `scripts\bootstrap_release_env.ps1` 在 `.local\release-env` 建立的官方 Python 干净环境（安装包校验 SHA-256，随后安装 `.[dev,build]`）。
- 播放测试与 `--self-check` 需要 Windows 版 libmpv 运行库，放在 `.local/libmpv/`（来源与哈希见 [THIRD_PARTY.md](docs/reference/THIRD_PARTY.md)）；缺少时相关测试自动跳过。
- 真实媒体、数据库、日志、缓存、API Key、Cookie、`.local/`、`dist/`、`.dev-home/` 一律不进入仓库。

```powershell
.\.local\release-env\Scripts\python.exe -m pip install -e '.[dev]'
$env:PYTHONUTF8 = '1'
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_QPA_FONTDIR = "$env:WINDIR\Fonts"
$env:MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE = '1'
.\.local\release-env\Scripts\python.exe -m pytest -q -W error -p no:cacheprovider
.\.local\release-env\Scripts\python.exe scripts\run_test_shards.py --workers 4 --coverage-json coverage.json
.\.local\release-env\Scripts\python.exe -m ruff check .
.\.local\release-env\Scripts\python.exe -m ruff format --check .
.\.local\release-env\Scripts\python.exe -m mypy --ignore-missing-imports src\media_library
.\.local\release-env\Scripts\python.exe scripts\benchmark_ui.py --quick --check-budgets
.\.local\release-env\Scripts\python.exe scripts\repo_metrics.py --check
.\.local\release-env\Scripts\python.exe scripts\check_architecture.py --check
.\.local\release-env\Scripts\python.exe scripts\check_release.py
.\.local\release-env\Scripts\python.exe -m pytest -q -W error -p no:cacheprovider tests\test_extension_guide.py
```

**并行测试（T1）**：`scripts\run_test_shards.py` 按测试文件把全量套件拆成 N 个独立 pytest 子进程（每个分片独立 `TEMP`/`TMP`、`MEDIA_LIBRARY_HOME` 与覆盖率数据文件，`coverage run --parallel-mode`，最后 `coverage combine` + `coverage.json`），不减少测试、不放宽 `-W error`。本机用法：`python scripts\run_test_shards.py --workers 4 --coverage-json coverage.json`（分片日志、`manifest.json`、`run-summary.json` 默认写入 `.local/test-shards/`；`--print-plan` 只看分配；`--weights scripts/test_shard_weights.json` 按历史文件耗时/文件数做负载均衡）；CI 的 `Test (Windows, Python 3.14)` job 同样执行 `python scripts/run_test_shards.py --workers 4 --coverage-json coverage.json`，随后由 `Export coverage and check trend` 步骤调用 `scripts/coverage_trend.py coverage.json`。定位问题或对照基线时用串行回退：`python scripts\run_test_shards.py --workers 1`（等价原 `coverage run --branch` 单进程命令）或原来的 `pytest -q -W error -p no:cacheprovider`。`--help` 列出全部参数。

Windows 下 4 个 skipped 是预期的（3 个符号链接权限测试 + 1 个 POSIX FIFO 测试）。**1.17.3 正式发布最新全量基线为 2272 executed / 2268 passed / 4 skipped**（`-W error`，247.7 秒；含分支覆盖率 **86.7819%**，4 分片独立 TEMP/home；Ruff check / format 585 files、mypy 304、架构 / 发布元数据 / 仓库卫生通过）。历史 1.17.1 已发布版本的全量测试基线为 **1167 passed, 4 skipped**（`-W error`；341.51s；早期 2026-12-22 候选为 1155 passed；阶段 7 为 418.52s；v1.17.0 发布时为 1015）；**Python 3.14-only 批次最新全量基线为 1710 passed, 4 skipped**（`-W error`；593.42s，2026-12-27 在官方 Python 3.14.11 独立干净环境 + CI 同款 Noto 字体复跑；4 skipped 即上述 3 个符号链接权限 `WinError 1314` + 1 个 POSIX FIFO；此前发布页定稿 `5f076fc` 为 1700 passed / 4 skipped（755.88s），再早 `7df21fb` 为 1636 passed / 4 skipped（736.73s），批次 1C 收口为 1510 passed / 4 skipped（677.01s，代码 `5721053`），N-07 为 1502 passed / 4 skipped（999.97s，代码 `b69fb5d`），N-06 为 1497 passed / 4 skipped（899.65s），N-05 为 1492 passed / 4 skipped，N-04 为 1482 passed / 4 skipped，N-03 为 1457 passed / 4 skipped，9D 收口为 1411 passed / 4 skipped（代码 `e544ef8`，664.84s），9C 收口为 1410 passed / 4 skipped（代码 `2e02764`，765.58s），9B 为 1336 passed / 4 skipped，N-02 为 1238 passed / 4 skipped）。`dev` 依赖固定 `pytest==9.2.0`、`ruff==0.17.8`、`mypy==2.5.0` 与 `coverage==7.18.0`（固定工具版本避免上游发版改变格式或规则导致 CI 漂移）；CI 仅在 Windows Python 3.14 上运行 Ruff / mypy / `check_release.py` / pytest（带分支覆盖率与 `scripts/coverage_trend.py`），并运行 quick UI 预算门禁与 `package-windows` 冻结构建 + `--self-check` 冒烟；可用 `packaging\build.ps1 -Python <python>`（或 `MEDIA_LIBRARY_PYTHON`）指定干净 runner 的解释器。2026-12-23 发布基线的分支覆盖率为 **85.26%**（175 个文件、41,744 statements / 36,783 covered、10,624 branches / 7,868 covered；13 个关键服务相对基线均无回退）；早期 2026-12-22 候选为 85.16%（173 个文件；阶段 7 为 85.19%）。CI 默认允许关键服务回退 1.0 个百分点；更新基线的命令为 `scripts\coverage_trend.py <coverage.json> --update-baseline`。文档分层、权威顺序与更新时机见 [docs/README.md](docs/README.md)。

## 工程约定

- **不真实联网**：测试通过 fixture / 假 transport / fake HTTP 注入，默认设置 `MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE=1`；不访问真实凭据库（`memory_credential_store` autouse fixture），不在测试中调用外部接口。
- **界面规范**：源码不使用 Qt 样式表（禁止 `setStyleSheet(`、`style_for(`、`QStyleSheetStyle`）。所有控件由 `ui/endfield_style.py`、`endfield_widgets.py`、`endfield_polish.py`、`paint_kit.py` 以 QPainter / QPalette 绘制；完整规则见 [DESIGN_SYSTEM.md](docs/architecture/DESIGN_SYSTEM.md)。
- **视觉改动必须看真实截图**：覆盖浅色 / 深色、简体中文 / English / 日本語、主窗口最小 1120×680（以及阅读器 / 看图器等组件自身最小与临界尺寸，如阅读器 880×620 与 960×640、看图器 640×420）与 Windows 150% 缩放；至少跑 `tests/test_ui_layout_audit.py`、`test_ui_stage1_guards.py` 与 `scripts/ui_layout_smoke.py`。深色与浅色截图需确认哈希不同。
- **数据模型**：只新增递增迁移，不改写已发布迁移；同步更新迁移测试、`selfcheck.py` 最低版本断言与旧 schema 断言。当前数据库 schema **v26**、设置 schema **v13**（v1.17.2 既定表结构已合并进 v25 一次性迁移，N-03 / N-04 / N-05 / N-12 不再各自递增迁移，见 [docs/architecture/SCHEMA_V25.md](docs/architecture/SCHEMA_V25.md)；v1.17.3 阶段 1 的忽略保留状态与操作日志合并进 v26 一次性迁移，见 [docs/architecture/SCHEMA_V26.md](docs/architecture/SCHEMA_V26.md)；其后新版本的增量结构再按递增迁移规则）。
- **三语同步**：`src/media_library/locales/{zh_CN,en,ja}.json` 键集合与占位符必须完全一致（当前各 **2,401 keys**，含 B5 新增的 18 个 `error.app.*` 公共错误 key）；界面文案禁止中间点 `·`；徽标保持 `// UPPERCASE` 同值。日语 UI 用字以 [docs/architecture/JAPANESE_UI_TERMINOLOGY.md](docs/architecture/JAPANESE_UI_TERMINOLOGY.md) 为准（废弃写法 0 命中、片假名字符占比 ≤20%，`tests/test_i18n.py` 守卫）。
- **元数据边界**：provider 只返回候选，不自动绑定、不自动联网、不覆盖手动字段；在线来源遵循 [METADATA.md](docs/guides/METADATA.md) 的限速、代理、缓存与凭据规则。
- **安全文件操作**：移动 / 删除 / 批量写入先在合成数据上测试；不触碰真实媒体与真实安装目录；维护脚本的递归删除必须经 `scripts/SafeRemoval.ps1` 的 `Remove-SafeTree` / `Resolve-SafeRemovalTarget`（Python 脚本通过 `scripts/safe_removal.py` 调用），禁止裸 `Remove-Item -Recurse` / `shutil.rmtree`；不提交 `docs/HANDOFF*.md` 等内部交接文档。
- **文档同步**：改动功能、限制、目录、打包产物或哈希后，全仓检索旧限制、旧路径与旧哈希，区分“当前事实”和“历史记录”；新增分类 / 扩展名 / 页面 / 命令 / 主题 / 设置 / 迁移 / 备份字段前先读 [docs/architecture/EXTENDING.md](docs/architecture/EXTENDING.md) 的必改 / 可改 / 禁止清单并运行 `tests\test_extension_guide.py`；修改数据库迁移、设置 schema 或 locale 键集合的提交必须通过 `python scripts/check_release.py` 当前事实门禁（锚点清单见 [docs/README.md](docs/README.md) §4）。源码 / UI / 测试文件计数不要手改：运行 `scripts/repo_metrics.py --write` 更新 `STATUS.md` 的生成块，其他文档引用该指标。
- **仓库卫生**：提交前运行 `python scripts/check_repo_hygiene.py`（CI 同样执行）。它会拒绝跟踪缓存、构建产物、日志、临时文件、空文件、重复大小写路径、CR / CRLF 换行、缺失末尾换行、非法 UTF-8 与无 BOM 的非 ASCII Inno Setup 脚本；`.gitattributes` 全局使用 LF，带非 ASCII 的 `.iss` 保留 UTF-8 BOM，PowerShell 7 脚本可带或不带 BOM。`.local/`、`.venv/`、`dist/` 与历史证据不入库；历史文件是否删除由维护者决定，不能顺手清理。
- **架构守卫（B7）**：`scripts/check_architecture.py --check`（CI 与本地同样执行）校验 UI 不写 SQL / 不直接长 I/O、不新增平铺 UI 模块或 MainWindow mixin、私有控件测试引用基线不增、功能切片包结构、`MainWindowMixinBase` 的 `Any` 声明不增及公共异常 / DTO 约束；同时检查导入时依赖无环、UI 边界（仅 `ui/` 与 `gui.py` 可导入 UI、仅 `__main__.py` 可导入 `gui`）、共享叶子合同与 worker 边界，规则见 [DEPENDENCIES.md](docs/architecture/DEPENDENCIES.md)。基线保存在 `scripts/architecture_baseline.json`，与 U11 私有引用守卫共用；只允许逐步下降，确需更新时运行 `--write-baseline` 并审查差异。测试支持 `tests/support/` 的 `TestWorld` / `AppContextBuilder` 与假扩展工厂只用于测试，不注册生产、不接触真实媒体 / 凭据 / 网络。

## 版本与发布

- **SemVer**：不兼容改动升 major，新增用户可见功能升 minor，修复 / 安全 / 文档工程变更升 patch；版本只在准备发布时提升。
- **唯一版本源**：只修改 `src/media_library/__init__.py` 的 `__version__`；`pyproject.toml` 动态读取。每次升版本必须同步：
  1. `docs/CHANGELOG.md` 新增 `### ...（vX.Y.Z）` 小节；
  2. 新增 `docs/releases/vX.Y.Z.md`（Release 正文）；
  3. 更新 `docs/guides/PACKAGING.md` 的当前发布、哈希与验证摘要；
  4. 更新 `docs/STATUS.md` 的当前正式发布与基线；
  5. `tests/test_version.py` 与 `scripts/check_release.py` 校验以上条件。
- **main 分支保护**：`main` 上的改动必须经分支 + Pull Request；必需检查为 Windows Python 3.14 测试与 `package-windows` 两项，管理员同样受保护。合并后等 `main` 上最终提交的 CI 全绿，再把该提交作为 tag / 发布目标。
- **发布流程**（未获维护者明确授权，不 commit / tag / push / 创建 Release）：
  1. 提交并推送最终发布变更，先在 GitHub Actions 上等待 Windows Python 3.14 与 `package-windows` 全部 `success`；未通过 CI 不得创建 tag 或 Release，不得绕过必需状态检查。
  2. 用与 CI 同构的干净环境复跑测试、Ruff、mypy 与 `check_release.py`（本地复用 Anaconda PySide6 的 `.venv` mypy 通过不算证据，见 [PACKAGING.md](docs/guides/PACKAGING.md) 的发布复盘与硬门禁）；通过后创建 **annotated** tag `vX.Y.Z`。
  3. `pwsh -NoProfile -File .\scripts\release.ps1 -Python .\.local\v1.17.2\release-env\Scripts\python.exe`：默认执行校验、测试、构建，并生成 `dist\SHA256SUMS.txt`，不推送不上传（脚本也读取 `MEDIA_LIBRARY_PYTHON`，未指定时回退 `.venv`）。
  4. 正式发布使用 `scripts\publish_frozen_release.ps1 -Version <版本> -DistDir <最终构建目录>`：默认只读预检；经确认后加 `-Publish` 才会创建 draft、上传安装器 / 便携 zip / `SHA256SUMS.txt`、发布并回查 latest / digest。不要用带固定哈希正文的 `release.ps1 -Publish`（脚本会拒绝）。
  5. 发布后回查 GitHub 页面 / API：tag 指向通过 CI 的提交，`releases/latest` 为当前版本，资产名称 / 大小 / SHA-256 与本地一致；仅推送 `main` 不算发布完成。
- **重建会改变哈希**：任何重新构建都必须重新生成 `SHA256SUMS.txt`、刷新 winget / Scoop 清单并同步全部文档中的大小与哈希；不要覆盖 `dist/` 中既有已发布资产。
- 详细流程与隔离验证见 [PACKAGING.md](docs/guides/PACKAGING.md)；未签名现状见 [CODE_SIGNING.md](docs/guides/CODE_SIGNING.md)。

## 提交与安全

- 较大架构改动先读 [ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md)、[DEPENDENCIES.md](docs/architecture/DEPENDENCIES.md)、[DECISIONS.md](docs/architecture/DECISIONS.md) 与 [EXTENDING.md](docs/architecture/EXTENDING.md)；提交说明写清改了什么、为什么、如何验证，UI 改动附截图。
- 安全漏洞与凭据不要发到公开 Issue；先读 [SECURITY.md](SECURITY.md)。

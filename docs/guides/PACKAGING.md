# 打包、安装、自检与发布

本文是 Windows 发行版的当前操作说明（当前公开正式发布 **v1.17.3，2027-01-01，已发布，未签名**；上一正式发布 **v1.17.2，2026-12-26**；再早 v1.17.1、v1.17.0）。源码运行使用 `python -m media_library` 与 `.dev-home\`；冻结程序使用安装根的 `app\`、`data\` 与分类目录。

## 1. 安装布局

```text
<用户选择的根目录>\
├─ app\
│  ├─ MediaLibrary.exe          PyInstaller 入口
│  ├─ _internal\                Python、Qt、locales 等
│  ├─ libmpv\                   libmpv-2.dll + LICENSE.LGPL + build-details.md
│  ├─ licenses\                 pillow-avif-plugin / pillow-heif 许可文本
│  └─ THIRD_PARTY.md
├─ data\                        library.db、config.json、logs\、covers\、backups\ 等
├─ 待整理\  游戏\  番剧\  视频\  图片\  音声\  混合合集\
```

- 冻结程序位于 `<根>\app\MediaLibrary.exe`，`AppPaths.discover()` 由 exe 上两级推导根目录；`MEDIA_LIBRARY_HOME` 可覆盖（自检 / 隔离验证使用）。
- 首次启动与安装器都会补齐缺少的目录；`data\` 与媒体目录属于用户数据。
- 安装器为每用户安装、无需管理员；默认目录为第一个非系统固定硬盘的 `\MediaLibrary`（排除移动盘 / 光驱 / 网络盘；只有系统盘时回退 `{localappdata}\Programs\MediaLibrary`），允许手动改路径；已有安装通过 `UsePreviousAppDir=yes` 沿用原目录。
- 安装向导离开目录页时拒绝 UNC 路径并做写删探针；运行时 `AppPaths.ensure_writable()` 再检查运行目录可写，失败则提示并退出。

## 2. 构建前提

- Windows x64。最终发布构建使用官方 Python 3.14.11 的独立干净环境（`.local\release-env`，`include-system-site-packages=false`，PyPI PySide6 6.12.1）。可运行 `scripts\bootstrap_release_env.ps1` 下载并校验官方安装包、安装到 `.local\tooling\python-3.14.11`、创建 venv 并安装 `.[dev,build]`；该脚本不修改系统 PATH 或启动器。本地旧 `.venv`（复用 Anaconda PySide6、缺 `py.typed`）已于 2026-12-30 授权清理移除，本机构建与验证统一使用官方 Python 3.14 独立环境（如 `.local\v1.17.2\release-env`），下文命令以 `.local\release-env` 示例路径书写、按实际环境目录替换。
- 安装依赖：

  ```powershell
  .\.local\release-env\Scripts\python.exe -m pip install -e '.[dev,build]'
  ```

  `build` 仅额外固定 `pyinstaller==6.22.3`，不是运行时依赖；构建后端固定 `setuptools==84.2.1`。
- `.local\libmpv\libmpv-2.dll` 必须存在（来源与许可见 [THIRD_PARTY.md](../reference/THIRD_PARTY.md)）；构建脚本校验 SHA-256 `c15bf9e44d671ecdb6dff648e84e0611a5fe10f7251567ddf9995bf8d0c75af5`。临时绕过可用 `-SkipLibmpvHashCheck`，但不要提交未核对的二进制。
- **Inno Setup 7**（实测 7.1.1；`build.ps1` 会检查 `ISCC.exe /?` 首行要求 7.x）：`ISCC.exe` 位于 `%LOCALAPPDATA%\Programs\Inno\ISCC.exe` 或常见安装路径，也可用 `-InnoCompiler <path>` 指定；没有 Inno 时可 `-SkipInstaller` 只构建程序目录与便携包（不算安装器验收）。

## 3. 构建命令与产物

先构建到暂存目录，确认后再替换：

```powershell
pwsh -NoProfile -File .\packaging\build.ps1 `
  -DistDir <local-evidence>\v1.17.3\final-dist-release `
  -Python .local\v1.17.2\release-env\Scripts\python.exe `
  -InnoCompiler "$env:LOCALAPPDATA\Programs\Inno\ISCC.exe"
```

`build.ps1` 流程：读取 `media_library.__version__` → 校验 libmpv → PyInstaller onedir/windowed（`packaging/media_library.spec`，收集三语 locale、`mpv`、`PySide6.QtPdf` / `PySide6.QtPdfWidgets` 及其 Qt6Pdf DLL、`pillow_avif` / `pillow_heif` 与原生 DLL，排除开发工具）→ 复制 libmpv、许可与 `THIRD_PARTY.md` → 写入含 `version` / `source_commit` / `source_dirty` / `built_at` / `python` / `pyside6` 的 `.media-library-install` 构建来源标记 → 生成便携 zip → 调用 Inno Setup 生成安装器 → 在 `DistDir` 根写入 `build-manifest.json`（`schema`、`version`、`source_commit`、`source_dirty`、工具链与时间，以及本次实际构建的 `installer` / `portable` 文件大小与 SHA-256）。`build.ps1` 不包含代码签名逻辑（v1.17.1 决定不签名）。工作树含未提交的 tracked 或未跟踪（非忽略）变更，或不在 git 仓库时，标记为 `source_dirty=true`，冻结发布预检会拒绝。

参数：`-DistDir`（默认 `dist`）、`-InnoCompiler`、`-SkipInstaller`、`-SkipPortable`、`-SkipLibmpvHashCheck`、`-Python <python>`（缺省读 `$env:MEDIA_LIBRARY_PYTHON`，否则用脚本默认的 `.venv\Scripts\python.exe` 路径；本地 `.venv` 已移除，本机调用必须显式传 `-Python` 或设置 `MEDIA_LIBRARY_PYTHON`；CI 干净 runner 显式传入）。CI 的 `package-windows` job 在 Python 3.14 上通过 `scripts/fetch_ci_libmpv.py` 获取 GitHub `mpv-player/mpv` 滚动 `git-release` 的 `x86_64-w64-mingw32-lgpl` 资产（仅解压 `libmpv-2.dll`、`LICENSE.LGPL`、`build-details.md`）；该脚本经统一 URL 策略限制 GitHub API / 资产 / 重定向 CDN 主机，要求资产 digest 或 `--sha256` 并通过 SHA-256 校验，限制归档 / 成员 / 条目大小，失败即退出。CI 仍以 `-SkipLibmpvHashCheck -SkipInstaller -SkipPortable` 构建到 `<local-evidence>\ci-dist` 并运行冻结 `MediaLibrary.exe --self-check` 冒烟（非发布构建）。

产物：

- `<DistDir>\MediaLibrary\` — 冻结程序目录（写入 `.media-library-install` 受管标记与构建来源；不要删除该标记）。
- `<DistDir>\MediaLibrary-<version>-portable.zip` — 根下 `app\` 与 `README-PORTABLE.txt`。
- `<DistDir>\installer\MediaLibrary-Setup-<version>.exe` — Inno 安装器。
- `<DistDir>\build-manifest.json` — 把实际安装器、便携包的大小 / SHA-256 绑定到本次来源提交；使用 `-SkipInstaller` 或 `-SkipPortable` 时不写入未构建的条目，发布预检要求两类条目都存在。
- **`build.ps1` 不生成 `SHA256SUMS.txt`**；`scripts\release.ps1` 会为 `dist` 生成，自定义 `-DistDir` 时需手工生成两行小写 basename 校验和（安装器、便携包）。

## 4. 安装器行为

- 固定 AppId，`PrivilegesRequired=lowest`，`UsePreviousAppDir=yes`；开始菜单快捷方式（卸载移除），可选桌面图标默认勾选。
- 只把 `MediaLibrary\*` 安装到 `{app}\app`；升级时仅当 `app\.media-library-install` 标记存在才替换 `app` 目录，若目录已有无关 `app` 且无标记则拒绝，避免误删用户目录。
- `data\`、`待整理\`、五个分类与 `混合合集\` 带 `uninsneveruninstall`：升级保留、卸载不删除；不自动迁移原安装路径。
- **安装器未签名**（v1.17.1 维护者决定继续不签名），SmartScreen 可能提示未知发布者；这是分发限制，不绕过、不使用自签名。
- AppId 之外的安装器身份变体（`make_verify_variant_final.py` 生成的唯一 AppId / 名称）用于隔离验证，避免触碰真实安装与开始菜单。

## 5. 自检与验证

### `--self-check`

无窗口诊断：初始化后写出 `<home>\data\self-check.json`，退出码 0 / 1，不联网、不改媒体文件。自检通过 `bootstrap(single_instance=True)` 获取与 GUI 相同的 `.instance.lock`；另一个实例持有该锁时以退出码 1 报告错误，不执行迁移或 Journal 对账。源码模式：

```powershell
.\.local\release-env\Scripts\python.exe -m media_library --self-check
```

冻结程序注意：窗口化 exe 在部分 shell 下用 `&` 会先返回，建议 `Start-Process -Wait` 并等待报告写入：

```powershell
$env:MEDIA_LIBRARY_HOME = '<repo-root>\<local-evidence>\v1.17.1\frozen-home'
Start-Process -FilePath '.\<local-evidence>\v1.17.1\final-dist\MediaLibrary\MediaLibrary.exe' -ArgumentList '--self-check' -Wait
Get-Content "$env:MEDIA_LIBRARY_HOME\data\self-check.json" -Raw
```

报告顶层含 `ok`、`frozen`、`app_version`；详细字段在 `checks` 下：`schema`、`settings_schema`、`translation_key_count`、`translations_complete`、`translation_keys`、`libmpv_loaded`、`image_avif`、`image_heif`、`database_integrity_ok` 等；异常时写入 `error` / `traceback`。

### 常规验证

```powershell
$env:PYTHONUTF8='1'; $env:QT_QPA_PLATFORM='offscreen'
$env:QT_QPA_FONTDIR="$env:WINDIR\Fonts"; $env:MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE='1'
.\.local\release-env\Scripts\python.exe -m pytest -q -W error -p no:cacheprovider
.\.local\release-env\Scripts\python.exe -m ruff check .
.\.local\release-env\Scripts\python.exe -m ruff format --check .
.\.local\release-env\Scripts\python.exe -m mypy --ignore-missing-imports src\media_library
.\.local\release-env\Scripts\python.exe scripts\check_release.py
.\.local\release-env\Scripts\python.exe scripts\benchmark_ui.py --quick --check-budgets
.\.local\release-env\Scripts\python.exe scripts\benchmark_search.py --items 50000 --check-budget
```

分支覆盖率趋势（与 CI Python 3.14 一致）：

```powershell
.\.local\release-env\Scripts\python.exe -m coverage run --branch --source=src/media_library -m pytest -q -W error
.\.local\release-env\Scripts\python.exe -m coverage json -o coverage.json
.\.local\release-env\Scripts\python.exe scripts\coverage_trend.py coverage.json --baseline docs\coverage_baseline.json
```

`scripts/coverage_trend.py` 只统计关键服务（database、library.service、search_index、text_index、backup、maintenance、tagging、collections、bookmarks、metadata.service、playback.positions、playback.volumes、settings），默认允许回退 1.0 个百分点，`--update-baseline` 刷新 `docs/coverage_baseline.json`；CI 会把表格写入 `$GITHUB_STEP_SUMMARY`。`--self-check` 仍要求 `.local/libmpv` 或构建脚本提供的 libmpv 运行库。

### 隔离安装验证

真实安装目录（如 `<install-root>`）绝不可用于卸载 / 升级测试。`packaging\verify_install.ps1` 会拒绝在本机已有真实安装时使用正式 AppId，因此使用唯一 AppId 变体（`<local-evidence>/v1.17.0/final-verify-variant/` 与 `make_verify_variant_final.py`）：

1. 生成变体 `.iss`，用 `ISCC.exe` 编译到 `<local-evidence>/v1.17.0/final-verify-variant/installer/`。
2. 运行 `final-verify-variant\verify_final.ps1 -InstallerPath <变体安装器> -TestRoot <local-evidence>\v1.17.0\final-install-verify`，覆盖静默安装 → 断言 → 自检 → 同根重装 / 升级保留 data → 静默卸载保留 data，输出 `INSTALL VERIFY: PASS`。
3. 清理生成物（`installer/`、`final-install-verify/`、临时 home），保留日志与两个脚本。
4. v1.17.1 发布构建验证使用新的唯一 AppId（`Media Library 1171 Release Verify`）变体，脚本与 `.iss` 位于 `<local-evidence>/v1.17.1/final-verify-variant/`，测试根 `<local-evidence>/v1.17.1/install-verify-release/`，日志 `<local-evidence>/v1.17.1/final_install_verify.log`（`INSTALL VERIFY: PASS`）。2026-12-22 早期候选的 `verify-variant/` 与 `install-verify/` 保留为历史证据。
5. v1.17.2 发布验证再次使用新的唯一 AppId（`Media Library 1172 Release Verify`）变体，脚本与 `.iss` 位于 `<local-evidence>/v1.17.2/final-verify-variant/`，安装器由该目录的 `.iss` 基于最终 `final-dist-release/MediaLibrary` 编译；测试根 `<local-evidence>/v1.17.2/install-verify-release/`，日志 `<local-evidence>/v1.17.2/final_install_verify.log`（`INSTALL VERIFY: PASS`，覆盖安装、冻结自检、同根重装 / 升级与静默卸载，`data` 与分类目录保留；脚本同时校验 app_version 1.17.2、schema 25、PDF 与 2,371 keys）。
6. v1.17.3 当前候选（2027-01-01 第二轮复审修复后重建）使用唯一 AppId（`Media Library 1173 Review Verify`）变体，脚本位于 `<local-evidence>/v1.17.3/review-verify-variant/`，本次变体安装器编译到 `<local-evidence>/v1.17.3/review-fixes-2/variant-installer/`；测试根 `<local-evidence>/v1.17.3/install-verify-review-2/`，日志 `<local-evidence>/v1.17.3/review-fixes-2/final_install_verify.log`（`INSTALL VERIFY: PASS`，覆盖安装、冻结自检、同根重装 / 升级与静默卸载，`data` 与分类目录保留）。最终正式 AppId 安装器未直接安装验证；其字节由 `build-manifest.json` 绑定到同一个 app 构建目录。该变体与 `packaging/verify_install.ps1` 均会强制把 `MEDIA_LIBRARY_HOME` 指向隔离测试根、校验报告中 `home` 值，并为含空格的安装路径参数加引号。

## 6. 当前发布（v1.17.3，2027-01-01，已发布，未签名）

### v1.17.3 正式发布（2027-01-01，已发布，未签名）

- **状态**：源码版本 **1.17.3** 已正式发布（2027-01-01，未签名）；annotated tag `v1.17.3` → `e3c4d92`，[v1.17.3 Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.3) 已上传安装器、便携包与 `SHA256SUMS.txt` 并设为 Latest；GitHub Actions CI run `53119026288` 的测试与冻结打包两个必需 job 通过。构建源码提交 `6d5f021`；上一轮 4a362be 候选与更早 093ba47 的 R-38 产物归档于 `<local-evidence>/v1.17.3/history/`；R-38 与 R-10 关闭。
- **构建环境**：官方 Python 3.14.11 独立环境 `.local/v1.17.2/release-env`（`include-system-site-packages=false`）、PySide6 6.12.1、PyInstaller 6.22.3、固定哈希的 libmpv 1.0.8、Inno Setup 7.1.1（脚本检查 7.x）与构建后端 `setuptools==84.2.1`；产物目录 `<local-evidence>/v1.17.3/final-dist-release/`。
- **分发范围**：安装器 `MediaLibrary-Setup-1.17.3.exe`、便携包 `MediaLibrary-1.17.3-portable.zip` 与 `SHA256SUMS.txt`；安装器与 `MediaLibrary.exe` 均未签名；发布资产已原样上传至 v1.17.3 Release。
- **构建与来源**：构建 exit 0（约 131.1 秒；日志 `<local-evidence>/v1.17.3/review-fixes-2/build.log`）。冻结目录与便携包内的 `.media-library-install` 记录 `source_commit=6d5f0213126daa6f5c25432d044d8495e01f720f`、`source_dirty=false`、`built_at=2027-01-01T07:41:44.1714921Z`、`python=Python 3.14.11`、`pyside6=6.12.1`，两处记录一致。安装器 `installer/MediaLibrary-Setup-1.17.3.exe` **96,267,941 B** / `c99223637be8de44fae7fcccd28e4bc2ae40477cbc14823f1f2d30fbf9cfd77b`；便携包 `MediaLibrary-1.17.3-portable.zip` **136,431,464 B** / `9ee7070f4e081b9f3a8ddce72f41207d2d17223f44338f0d726d5b4a899f0211`（含 `app/MediaLibrary.exe`、`app/libmpv/libmpv-2.dll`、`.media-library-install` 与 `README-PORTABLE.txt`）；`SHA256SUMS.txt` **195 B** / `31422af8ff17b04870f1840432cb3add44ae54c5d32cec4b09fb025160f61fc7`（两行标准格式，回读与资产逐一一致）；`build-manifest.json` **626 B** / `dd933d0f12fda48269c1aecb378f9dbd7c97a82c77e7cf38859a90b8e7f284cf`，绑定上述安装器与便携包，且在后续文档回填后通过来源预检；安装器与 `MediaLibrary.exe` 均为 `NotSigned`。
- **冻结 / 隔离验证**：冻结 `--self-check`（隔离 `MEDIA_LIBRARY_HOME`）`ok=true`、`frozen=true`、`app_version=1.17.3`、schema 26、settings 13、2,401 keys、libmpv / AVIF / HEIF / PDF / 数据库完整性正常（`<local-evidence>/v1.17.3/review-fixes-2/frozen-selfcheck.json`）；在隔离单实例锁被占用时自检退出码为 1 并写出 `AppInstanceError`；`scripts/verify_frozen_worker.py --exe` 通过（命令、exe、工作目录与退出码记录在 `<local-evidence>/v1.17.3/review-fixes-2/frozen-worker-verify.log`）；隔离安装 / 升级 / 卸载验证使用唯一 AppId 变体 `Media Library 1173 Review Verify`（`<local-evidence>/v1.17.3/review-verify-variant/`），本次变体安装器位于 `<local-evidence>/v1.17.3/review-fixes-2/variant-installer/`，测试根 `<local-evidence>/v1.17.3/install-verify-review-2/`，日志 `<local-evidence>/v1.17.3/review-fixes-2/final_install_verify.log`（`INSTALL VERIFY: PASS`，覆盖安装 → 冻结自检 → 同根重装 / 升级 → 静默卸载，`data` 与分类目录保留；脚本校验 app_version 1.17.3、schema 26、PDF、2,401 keys 与 `home` 一致性）；`winget validate` 通过。源码全量 4 分片 **2272 executed / 2268 passed / 4 skipped / 0 failed**（247.7 秒，含分支覆盖率 86.7819%），快速门禁全过（见 `docs/STATUS.md`）。最终资产必须与 `<local-evidence>/v1.17.3/final-dist-release/SHA256SUMS.txt` 回读一致；最终正式 AppId 安装器未直接安装验证。
- **发布与回查**：2027-01-01 发布前只读预检通过；`-Publish` 上传后回查 tag、`releases/latest = v1.17.3`、三个资产名称 / 大小 / SHA-256 digest 与本地一致，并保存证据于 `<local-evidence>/release-evidence/v1.17.3/` 与 `<local-evidence>/v1.17.3/release-prep/`；v1.17.2 历史发布未改动。

### v1.17.2 正式发布（2026-12-26，已发布，未签名）

- **状态**：源码 **1.17.2** 已正式发布（2026-12-26，未签名）；annotated tag `v1.17.2` → `a4ff250`，[GitHub Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.2) 已上传安装器、便携包与 `SHA256SUMS.txt` 并回查 latest、资产大小 / digest；安装器与 `MediaLibrary.exe` 为 `NotSigned`。
- **最终构建环境**：官方 Python 3.14.11 的独立环境（`.local/v1.17.2/release-env`，`include-system-site-packages = false`），PyPI PySide6 6.11.0（含 `py.typed`）、PyInstaller 6.22.3、libmpv 固定哈希 `c15bf9e44d671ecdb6dff648e84e0611a5fe10f7251567ddf9995bf8d0c75af5`、Inno Setup 7.1.1；使用 PowerShell 7（`pwsh`）执行 `packaging/build.ps1`（不是 `.venv` 的 Anaconda 系统依赖组合）。
- **最终产物**：`<local-evidence>/v1.17.2/final-dist-release/` — `installer/MediaLibrary-Setup-1.17.2.exe` **95,058,672 B** / `fa6b99ef1588fa93b3ecab2d78d7ad41a15e89cd8664e7ecf57b603fce82de99`；`MediaLibrary-1.17.2-portable.zip` **135,090,069 B** / `36367e78495f35c3d02cfaee45d5b3e728f920c2d4ac3e53ffe48284c28efc7a`；`SHA256SUMS.txt` **195 B** / `af9ed4fb671e86322f3f76f4eae40bb3672256b7a170bd1b861abd67485ddbf6`。便携 zip 257 项（253 文件 + 4 目录，Windows 反斜杠路径），含 `app\MediaLibrary.exe`、`README-PORTABLE.txt` 与 `app\libmpv\libmpv-2.dll`；`SHA256SUMS.txt` 两行已回读并与资产逐一比对。
- **最终验证**：干净环境全量 pytest **1706 passed / 4 skipped**（`-W error`，661.42s，`<local-evidence>/v1.17.2/final_coverage.log`），总体分支覆盖率 **86.61%**（46,595 / 52,148 statements、9,880 / 13,056 branches；13 个关键服务回退均未超过 1.0 个百分点阈值）；Ruff check / format 467 files、mypy 268 files、`check_release.py` 1.17.2、`tests/test_version.py` 18 passed；quick UI `budgets_ok=true`；原生 Windows `--no-show` 三档各 687 / 合计 **2,061** 布局 0 finding（`<local-evidence>/v1.17.2/final_ui_smoke.log`）；构建 121.38s（`<local-evidence>/v1.17.2/final_build.log`）；冻结 `--self-check` 通过（`ok=true`、`frozen=true`、`app_version=1.17.2`、schema 25、settings 13、2,371 keys、libmpv / AVIF / HEIF / PDF / 数据库完整性，`<local-evidence>/v1.17.2/final_frozen_selfcheck.json`）；隔离安装验证脚本 `<local-evidence>/v1.17.2/final-verify-variant/verify_final.ps1` + 唯一 AppId 安装器执行安装 → 自检 → 同根重装 / 升级 → 静默卸载 **PASS**（`<local-evidence>/v1.17.2/final_install_verify.log`，`data` 与分类目录保留）；`winget validate` 通过，1.17.2 winget 清单与 Scoop 清单已按上述最终哈希生成。GitHub Actions 最终提交 `a4ff250` 的 [CI run 51930491116](https://github.com/RapidClimb/media-library/actions/runs/51930491116)（attempt 2）四个 job 全绿：Windows Python 3.12 / 3.13 / 3.14 各 1699 passed / 11 skipped，`package-windows` 成功。
- **发布记录**：发布前由维护者明确授权；已创建并推送 annotated tag `v1.17.2`，通过 GitHub API 创建 draft、上传冻结原样字节并回查，随后发布并验证 `releases/latest = v1.17.2` 与三个资产 digest。未运行会先重建的 `release.ps1 -Publish`。发布说明 `<local-evidence>/v1.17.2/github_release_published.json` 与 `<local-evidence>/v1.17.2/github_release_publish.log` 保留回查结果。

### v1.17.2 早期测试候选（历史证据；2026-12-25 首次打包，2026-12-26 在 `6b12d60` 上重新打包）

- **状态**：当时仅按本次把源码命名为 `1.17.2` 并本地打包供测试；**当时未创建 tag / 未 push / 未发布 GitHub Release / 未刷新 winget 与 Scoop 清单**，安装器与 `MediaLibrary.exe` 仍为 `NotSigned`。2026-12-26 按「整理代码，打包供测试」在 `e3d1aa7` 上重建后，按「打包」在干净 `01b0caf` 上重新打包；随后在干净 `6b12d60`（代码 `6a9a4f8` 的 URL 安全加固与全项目代码审阅修复 + 此前全部 1.17.2 改动）上再次重新打包并替换旧字节。该测试包现已被上方正式发布替代，仅保留作历史证据。
- **范围**：v1.17.1 之后全部内容（N-02–N-19、阶段 8 / 9 审阅修复、RV-38–RV-42 代码健康审查、2026-12-25 审阅修复与分类页顶部 UI 一致性、2026-12-26 扫描回执 5 秒 `signal` 黄条倒计时自动关闭、封面 / 默认网络传输 URL 安全加固与全项目代码审阅修复）；数据库 schema v25、设置 schema v13、界面状态 schema v2、三语各 2,371 keys。
- **打包输出**：`<local-evidence>/v1.17.2/test-dist/`（`MediaLibrary/` 冻结目录、`MediaLibrary-1.17.2-portable.zip`、`installer/MediaLibrary-Setup-1.17.2.exe`、`SHA256SUMS.txt`）；该目录为本地测试产物，不进入仓库，也不替代正式发布证据。
- **验证**：版本变更前代码基线全量 pytest **1636 passed / 4 skipped**（`-W error`，736.73s，代码 `7df21fb`，`<local-evidence>/v1.17.2/rv42/full_pytest.log`）、Ruff check / format 463 files、ci-venv mypy `--check-untyped-defs` 267 source files 零问题、quick UI `budgets_ok=true`、原生 `windows --no-show` 三档各 687 / 合计 2,061 布局 0 finding；版本变更后 `check_release.py` → `1.17.2`、`test_version.py` 18 passed、Ruff check / format 464 files；2026-12-25 审阅修复定向 15 文件 199 passed（修订后 6 文件 70 passed）；扫描回执倒计时条 `test_first_run_wizard.py` 17 passed（与 `test_version.py` 合并 35 passed，`-W error`）、UI 守卫 / chrome / 调色板 / 动效 / 页头 / 主题 49 passed、离屏截图核对满格 / 半程 / 20%；**2026-12-26 最新重建（源码 `6b12d60`，含 URL 安全加固与全项目审阅修复）**退出码 0（122.54s，日志 `<local-evidence>/v1.17.2/build_test.log` 记录 `EXITCODE=0 ELAPSED_S=122.54 HEAD=6b12d60`），新冻结 home `--self-check` 退出码 0（`ok=true`、`frozen=true`、`app_version=1.17.2`、schema 25、settings 13、2,371 keys、libmpv / AVIF / HEIF / PDF（QtPdf 6.11.0）与数据库完整性通过；报告 `<local-evidence>/v1.17.2/test-dist/frozen-home/data/self-check.json`），便携 zip 163 项（含 `app/MediaLibrary.exe`、`README-PORTABLE.txt`、`app/libmpv/libmpv-2.dll`），`SHA256SUMS.txt` 回读校验通过。最新安装器 `MediaLibrary-Setup-1.17.2.exe`（95,218,704 B，SHA-256 `5760cf04d346f3247414e8e7151f57ece78101a85fcd057ad96e925682afb106`）与便携包 `MediaLibrary-1.17.2-portable.zip`（133,792,176 B，SHA-256 `513026c584c22e3f90ec9d1e0539e8ae827070363d46b3498bc117d2e8cb30ef`）位于 `<local-evidence>/v1.17.2/test-dist/`；`SHA256SUMS.txt`（195 B，SHA-256 `278ebba2ded45c6fdd35238100e51089cbafc7c749ef9480232484f3a1a390b8`）已回读校验，详见 [releases/v1.17.2.md](../releases/v1.17.2.md)。
- **当时尚待完成（后续已完成，见上方正式发布）**：仍需按本文「发布复盘与硬门禁」完成 CI、最终干净环境构建与隔离安装验证；本测试包不可直接当作正式发布资产。2026-12-26 发布页定稿复核（源码不变，工作树 `5f076fc`）：全量 pytest **1700 passed / 4 skipped**（`-W error`，755.88s，`<local-evidence>/v1.17.2/release-prep/full_pytest.log`）；带分支覆盖率复跑同样 1700 passed / 4 skipped，总体 **86.61%**、13 个关键服务回退均未超过 1.0 个百分点阈值；Ruff check / format 467 files、ci-venv mypy 268 files、`check_release.py` 1.17.2、`tests/test_version.py` 18 passed；quick UI `budgets_ok=true`、原生三档各 687 / 合计 2,061 布局 0 finding。代理兼容修复后：定向元数据 / DLsite / 更新检查 / 安全回归 8 文件 142 passed，全量 pytest **1702 passed / 4 skipped**（`-W error`，696.51s，`<local-evidence>/v1.17.2/proxy-fix/full_pytest.log`）。

### v1.17.1 正式发布（2026-12-23，已发布，未签名）

- 发布：安装器、便携包与 `SHA256SUMS.txt` 已上传至 [v1.17.1 Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.1)；`<local-evidence>/v1.17.1/final-dist-release/` 保留发布产物的原样副本。
- 安装器 `MediaLibrary-Setup-1.17.1.exe`：**94,710,538 B**，SHA-256 `7d4b44831837aacef427e82934e01a271c0caad1c696396bb8d6188483f350e5`。
- 便携包 `MediaLibrary-1.17.1-portable.zip`：**133,281,353 B**，SHA-256 `8a906cb2c129f8da70c1ab543eef214633166602e0bdeee1ddee4dd38bba63c8`。
- `SHA256SUMS.txt`：195 B，SHA-256 `d33a7e365be83f0447843018283da68b6df50fdc8d91674e8ed3e9415f8d0766`；两行标准 `sha256sum -c` 格式已回读校验。
- 范围：阶段 7（RV-7–RV-17、P2-1–P2-4）与 **N-01 图片查看器**（`ui/image_viewer.py` / `ui/image_canvas.py` / `ui/viewer_icons.py` 及测试），包含图标 pressed 态、快捷键回归与完整备份 manifest 路径校验修复。源码版本 **1.17.1**，发布构建源码为 `77810d6`。
- 验证基线（证据保留在 `<local-evidence>/v1.17.1/`）：全量 pytest **1167 passed / 4 skipped**（`-W error`，341.51s，日志 `pytest_coverage_release.log`）；分支覆盖率 **85.26%**（175 files，41,744 statements / 36,783 covered，10,624 branches / 7,868 covered；13 个关键服务相对基线无回退）；真实 Windows 三语 × 双主题 × 1 / 1.25 / 1.5 缩放布局冒烟合计 1,566 项 0 finding（`ui_audit_smoke_release/`）；冻结 `--self-check` `ok=true`、`frozen=true`、`app_version=1.17.1`、schema 24、settings 13、2,009 keys、libmpv / AVIF / HEIF / PDF 与数据库完整性通过；隔离安装 → 自检 → 同根重装保留 data → 静默卸载保留 data 与分类目录 **`INSTALL VERIFY: PASS`**；N-01 查看器三语 × 双主题 × 1120×680 原生 150% 截图 6 张（`viewer_final_shots/`）。安装器与 `app\MediaLibrary.exe` 的 Authenticode 状态均为 `NotSigned`（v1.17.1 决定不签名，属预期）。
- 清单：winget 1.17.1 清单位于 `packaging/winget/manifests/r/RapidClimb/MediaLibrary/1.17.1/`，Scoop 清单已刷新为 1.17.1 对应哈希；`winget validate` 通过。第二台干净机器验证按维护者决定暂缓。
- 注意：本次发布使用经最终证据验证的 `final-dist-release` 原样字节，未重新构建。**任何未来重新构建都会改变哈希**，必须重新生成 `SHA256SUMS.txt`、刷新清单并同步全部文档；已发布 tag / 资产不可覆盖。

### v1.17.0（2026-12-21，历史发布）

- 发布：安装器、便携包与 `SHA256SUMS.txt` 已上传至 [v1.17.0 Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.0)；`<local-evidence>/v1.17.0/final-dist/` 保留发布产物的原样副本。
- 安装器 `MediaLibrary-Setup-1.17.0.exe`：**94,241,874 B**，SHA-256 `6b838dd37283ecc920e649ea0e7e6fc790d674c2a010efd82b8bb998b3842b46`。
- 便携包 `MediaLibrary-1.17.0-portable.zip`：**132,752,538 B**，SHA-256 `4b5bd9593cdb71b76ef9dabe9cecc7eceee5c9888164839e2172ac98d6ccd18f`。
- 验证基线（证据保留在 `<local-evidence>/v1.17.0/`）：
  - 全量测试 `final_full_pytest.log`：**1015 passed, 4 skipped**（`-W error`，238.59s）；4 skipped 为 Windows 符号链接权限 / POSIX FIFO。
  - 静态检查：`final_ruff_check.log`、`final_ruff_format.log`、`final_git_diff_check.log`、`final_full_pytest.log`。
  - 源码与冻结自检：`final_source_selfcheck.json/.log`、`final_frozen_selfcheck.json`（`ok=true`、`frozen=true`、`schema=23`、`settings_schema=12`、1,699 keys、libmpv 1.0.8、AVIF/HEIF true、数据库完整性 true）。
  - 构建与清单：`final_build.log`、`final_winget_validate.log`；winget 三份 YAML 与 Scoop `packaging/scoop/media-library.json` 已用发布哈希生成，`winget validate` 通过。
  - 安装验证：`final_install_verify.log`（**INSTALL VERIFY: PASS**）、`final_variant_compile.log`。
  - UI 与基准：`layout_smoke_win_all.log`、`final_shots_dark_rerun.log`、`bench_large_{10000,30000,50000,all}.json`、`ui_audit/` 六套纯 PNG 截图。
- 注意：该历史发布使用当时验证的 `final-dist` 原样字节，不重新构建、不覆盖已发布资产。

### v1.17.1 早期候选（2026-12-22，历史证据）

- 早期候选（`5732ee6`）的 `<local-evidence>/v1.17.1/final-dist/`、`test-dist/` 与候选哈希保留为历史证据，不再用于最终发布；重建后的最终发布哈希以上方 v1.17.1 当前发布为准。

## 7. 发布流程

- `scripts\release.ps1` 默认（无 `-Publish`）：`check_release.py` 校验版本 / 动态 pyproject / CHANGELOG 小节 / 发布说明 → 要求干净工作树 → Ruff → pytest → `packaging\build.ps1 -Python <解释器>` → 生成并回读校验 `dist\SHA256SUMS.txt`；不提交、不推送、不上传。解释器可用 `-Python` 或 `MEDIA_LIBRARY_PYTHON` 指定，未指定时回退 `.venv\Scripts\python.exe`。
- `-Publish`：要求 `main`、干净工作树、指向 HEAD 的 annotated tag `v<version>` 且与 `origin/main` 一致；绝不 force / 移动已有 tag；确认无同名 Release 后创建 draft Release（正文来自 `docs/releases/vX.Y.Z.md`），上传安装器、便携 zip、`SHA256SUMS.txt`，发布并回查资产名称 / 大小 / digest。v1.17.1 决定不签名，发布脚本不要求签名参数，发布产物与校验文件均为未签名状态。
- `-AllowDirty` / `-SkipTests` / `-SkipBuild` 仅本地验证，不能与 `-Publish` 同用。
- **冻结字节发布（推荐）**：`scripts\publish_frozen_release.ps1 -Version <ver> -DistDir <dist>` 默认只做只读预检：核对 main / 干净工作树 / annotated tag / 远端 tag / 成功 CI、校验 `SHA256SUMS.txt` 与发布说明中的 3 个哈希、校验冻结目录与便携包的构建来源（干净工作树的 `source_commit` 必须是发布 HEAD 的祖先，且冻结输入在后续文档回填中未变化），并核对 `build-manifest.json` 中的来源提交与安装器、便携包实际大小 / SHA-256，确认无同名 Release。只有显式加 `-Publish` 才创建 draft、上传 3 个资产并回查 latest / 尺寸 / digest。它不重建、不创建 tag、不 push；结果写入 `<local-evidence>\release-evidence\v<ver>\release_published.json`（可用 `-EvidenceDir` 指定）。
- `release.ps1 -Publish` 在发布说明含 64 位十六进制哈希时会拒绝运行并指向 `publish_frozen_release.ps1`，防止先重建导致正文 / 清单哈希失效。v1.17.0、v1.17.1 与 v1.17.2 实际发布均沿用已验证构建的原样字节，通过 GitHub API 上传并回查名称、大小与 SHA-256，未运行 `release.ps1 -Publish`。
- 发布前必须由维护者明确授权；已发布 tag / Release / `dist\` 资产绝不覆盖，有问题升版本。
- 清单刷新：

  ```powershell
  .\.local\v1.17.2\release-env\Scripts\python.exe scripts\generate_package_manifests.py --checksums <local-evidence>\v1.17.3\final-dist-release\SHA256SUMS.txt
  winget validate --manifest packaging\winget\manifests\r\RapidClimb\MediaLibrary\1.17.3
  ```

### 发布复盘与硬门禁（2026-12-23，v1.17.1）

v1.17.1 在本地构建、冻结自检和隔离安装验证通过后发布，但 GitHub Actions 在发布时连续失败，随后又确认已发布代码包含两个类型检查暴露的缺陷：`MoveHistoryDialog` 缺少 `_confirm` 导致“移动历史 → 撤销”报错，以及 `MoveDialog.result` 遮蔽 `QDialog.result()` 的 API 冲突。复盘如下：

- 本地 `.venv` 复用 Anaconda 的 PySide6 6.11.0，缺少 `PySide6/py.typed`，mypy 因此跳过 Qt 类型并漏检 **163 个错误**；CI 从 PyPI 安装的同版本 wheel 带 `py.typed`，会真正检查。此前这批本地提交从未在 CI 上运行。
- CI 使用 Python 3.12.10 / SQLite 3.49.1；在 FTS 使用后重复调用 `create_function` 会抛 `sqlite3.OperationalError: Error creating function`。本地 Python 3.14.11 / SQLite 3.54.1 较宽松，未暴露该问题。
- GitHub Windows runner 缺少 Microsoft YaHei UI / Yu Gothic UI，离屏测试出现缺字；同时更新检查对话框的布局审计触发了真实 GitHub API 请求。CI 后续改为下载 Noto Sans SC / JP 字体并设置 `QT_QPA_FONTDIR`，更新检查审计改用离线 fake checker。
- 发布时绕过了尚未通过的必需检查（`Test (Windows, Python 3.12)`），且只推送 `main` 被误当成了发布完成；补发 Release 又曾在 draft 阶段出现 `untagged-…` 临时标签。`release.ps1 -Publish` 本身不会验证 CI 状态或 GitHub 的 latest / tag 关联，因此这些必须作为发布人的强制检查。
- 发布后已修复上述问题并合入 `main`（发布复盘时 CI run `51256558397` attempt 2 全绿）；`v1.17.2` 及以后版本必须包含这些修复，`v1.17.1` 已发布的 tag / 资产不可改写。

**发布硬门禁（每次发布必做）：**

1. 先推送待发布 commit，等待 GitHub Actions 的 Windows Python 3.14 测试和 `package-windows` 全部 `success`。必需检查未完成或失败时不得创建 tag / Release，不得绕过分支保护。
2. 只有与 CI 同构的验证可作为发布依据：mypy 必须在从 PyPI 安装依赖（PySide6 含 `py.typed`）的干净环境通过；复用 Anaconda PySide6 的 `.venv` mypy 结果不算证据。同时复跑全量 pytest、Ruff、`check_release.py` 与 quick UI 预算。
3. 测试必须离线且环境可重复：更新检查等使用 fake，不得依赖真实网络；CJK 布局测试所需字体由 CI 准备（当前为 Noto Sans SC / JP）；共享 runner 的基准抖动不得用放宽预算掩盖，重跑结果记录在案。多命令的 PowerShell 步骤必须显式检查每条原生命令的 `$LASTEXITCODE` 并退出，防止覆盖率导出或趋势脚本把失败的 pytest 结果覆盖成假绿（2026-12-26 修复并加入 `tests/test_ci_alignment.py` 守卫）。
4. 创建 tag 前确认 `git rev-parse vX.Y.Z^{commit}` 等于已通过 CI 的提交；创建 draft Release 后先确认其 `tag_name` 为 `vX.Y.Z`（拒绝 `untagged-…`），上传后再 publish。
5. 发布完成后用 GitHub 页面 / API 回查：tag 指向正确提交、`releases/latest` 为当前版本、安装器 / 便携 zip / `SHA256SUMS.txt` 的名称、大小与 SHA-256 一致。仅推送 `main` 不算发布完成。
6. 已发布 tag / Release / 资产绝不移动或覆盖；发现缺陷在 `main` 修复，并以新的 patch 版本重新构建、验证、发布。

## 8. 已知限制

- 未签名、无自动更新、仅每用户安装；未在第二台干净 Windows 机器 / 无 Python 环境验证（v1.17.1 第二台机器验证按维护者决定暂缓）。v1.17.1 继续不签名（2026-12-22 决定），发布时需在说明中保持未签名声明。
- 自检最低 schema 断言、打包数据文件与 hiddenimports 需随新功能 / 新依赖同步更新；新增迁移时更新 `selfcheck.py` 与测试。阶段 5 起自检包含 `pdf_available` 与 `qtpdf_version`（要求 PySide6 自带 QtPdf / QtPdfWidgets 可导入），并纳入 `required` 必过检查；spec 显式收集 `PySide6.QtPdf` / `PySide6.QtPdfWidgets`。
- 第三方许可（libmpv、PySide6、Pillow 插件原生库、Saira 字体等）分发前按 [THIRD_PARTY.md](../reference/THIRD_PARTY.md) 复核；本说明不构成法律意见。
- 代码签名评估见 [CODE_SIGNING.md](CODE_SIGNING.md)；v1.17.1 决定不签名，`build.ps1` / `release.ps1` 不包含签名逻辑。若未来改变决定，签名必须发生在生成 `SHA256SUMS.txt` 之前。

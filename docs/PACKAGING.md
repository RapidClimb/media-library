# 打包、安装与自检（阶段 10）

本文是 Windows 发行版的构建与验收说明。源码开发运行仍使用 `python -m media_library` 与 `.dev-home\`；打包后的程序使用安装根目录的 `app\`、`data\` 与分类文件夹。

## 安装布局

```text
<用户选择的根目录>\
├─ app\
│  ├─ MediaLibrary.exe          PyInstaller 入口
│  ├─ _internal\                 Python、Qt、locales 等运行文件
│  ├─ libmpv\                   libmpv-2.dll + LICENSE.LGPL + build-details.md
│  └─ THIRD_PARTY.md
├─ data\                        library.db、config.json、logs\、covers\、bookmark_icons\
├─ 待整理\
├─ 游戏\
├─ 番剧\
├─ 视频\
├─ 图片\
└─ 音声\
```

- 冻结程序位于 `<根>\app\MediaLibrary.exe`，`AppPaths.discover()` 由可执行文件上两级推导出根目录；可用环境变量 `MEDIA_LIBRARY_HOME` 覆盖（自检 / 隔离验证使用）。
- `data\` 与分类目录是用户数据；程序首次启动也会补建缺少的目录。书签只保存本机数据库和 `data\bookmark_icons\` 的图标副本，不创建书签文件夹。
- 安装程序在 v1.1.0 起，全新安装的默认目录为“第一个非系统固定硬盘的 `\MediaLibrary`”（本机探测为 `D:\MediaLibrary`；排除移动盘 / 光驱 / 网络盘；只有系统盘时回退 `{localappdata}\Programs\MediaLibrary`），每用户安装、无需管理员，允许在向导里改到其他本机可写目录。已有安装（包括用户当前的 `C:\MediaLibrary`）升级时因 `UsePreviousAppDir=yes` 继续沿用原目录。

## 构建前提

- Windows x64，项目 `.venv` 已创建（本机为 Python 3.14.6 + Anaconda 提供的 PySide6 6.11.0）。打包前确保已安装：

  ```powershell
  .\.venv\Scripts\python.exe -m pip install -e '.[dev,build]'
  ```

  `build` 额外依赖固定为 `pyinstaller==6.22.3`；它不是运行时依赖。
- `.local\libmpv\libmpv-2.dll` 必须存在。该二进制不提交 Git；来源、许可与 SHA-256 见 [THIRD_PARTY.md](THIRD_PARTY.md)。当前构建脚本校验 SHA-256：`c15bf9e44d671ecdb6dff648e84e0611a5fe10f7251567ddf9995bf8d0c75af5`；更换经过验证的 libmpv 时改脚本中的哈希并更新来源记录，临时绕过可用 `-SkipLibmpvHashCheck`，但不要提交未核对的二进制。
- **Inno Setup 7**（本机实测 7.1.1）的 `ISCC.exe`：
  - 可用 `winget install --id JRSoftware.InnoSetup.7 -e --scope user` 安装，或从 <https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe> 下载后按 Inno 安装程序安装。SHA-256：`8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0`。
  - 本机构建工具不属于仓库内容；脚本会查 `PATH`、`INNO_SETUP_HOME`、`%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe`、`%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe` 等常见位置。也可用 `-InnoCompiler <ISCC.exe 完整路径>`。
  - 若暂时没有 Inno Setup，用 `-SkipInstaller` 只生成 `app\` 与便携 zip；这不算安装器验收。

## 一条命令构建

PowerShell 执行策略可能禁止直接运行 `.ps1`，建议显式绕过（只对本进程生效）：

```powershell
Set-Location C:\path\to\media-library
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\packaging\build.ps1
```

或使用 PowerShell 7：`pwsh -NoProfile -ExecutionPolicy Bypass -File .\packaging\build.ps1`。

脚本流程：

1. 读取 `media_library.__version__`（如 `1.1.0`），校验 libmpv。
2. 运行 PyInstaller：`packaging\media_library.spec` 采用 **onedir + windowed**（`console=False`），入口 `packaging\entry.py`，收集 `src\media_library\locales\*.json` 到 `_internal\media_library\locales`，`hiddenimports=['mpv']`，排除 pytest / ruff / imageio_ffmpeg 等开发工具。
3. 复制 libmpv 运行库与许可 / 来源文件到 `dist\MediaLibrary\libmpv\`，复制 `THIRD_PARTY.md`。
4. 生成便携 zip 到 `dist\MediaLibrary-<version>-portable.zip`（根下 `app\`、`README-PORTABLE.txt`）。
5. 调用 Inno Setup 编译 `packaging\MediaLibrary.iss`，输出 `dist\installer\MediaLibrary-Setup-<version>.exe`。

常用参数：`-SkipInstaller`（只做程序目录 / 便携包）、`-SkipPortable`、`-SkipLibmpvHashCheck`、`-InnoCompiler <path>`。

构建产物：

- `dist\MediaLibrary\MediaLibrary.exe` 等 — 可直接运行的 app 目录（`dist` 不是正式安装布局时根目录推导为 `dist`，请用便携 zip 或安装器验收）。
- `dist\MediaLibrary-<version>-portable.zip` — 解压后运行 `app\MediaLibrary.exe`，首次启动在 zip 根目录创建 `data\` 与分类目录。
- `dist\installer\MediaLibrary-Setup-<version>.exe` — Inno 安装器。

### 发布流程脚本（v1.16.0 起）

`scripts\release.ps1` 把发布前检查、测试、构建、校验和与 GitHub 上传串起来（Windows PowerShell 5.1 与 PowerShell 7 均可，说明见 `CONTRIBUTING.md` 的「版本与发布」）：

```powershell
Set-Location C:\path\to\media-library
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\release.ps1
```

- **默认（不加 `-Publish`）**：`scripts/check_release.py` 校验版本 / 动态 pyproject / CHANGELOG 小节 / 发布说明 → 要求干净工作树 → Ruff check / format → `pytest -q -W error` → `packaging\build.ps1` → 生成 `dist\SHA256SUMS.txt`（标准 `sha256sum -c` 格式，basename 行）并立即回读自检。不会提交、打 tag、推送或上传。
- **`-Publish`**：要求 `main` 分支、干净工作树且已存在指向 HEAD 的 annotated tag `v<version>`；确认 `origin/main` 与 HEAD 一致，缺失的 tag 以普通 `git push` 重试推送（**绝不 force / 移动已有 tag**）；用 API 确认该 tag 尚无 Release；创建 **draft** Release（正文来自 `docs\releases\v<version>.md`），上传安装器、便携 zip 与 `SHA256SUMS.txt`，最后发布并回查资产名称 / 大小 / GitHub digest。已有 Release 或 tag 不一致会直接中止，不替换资产。认证通过 `git credential fill`（Git Credential Manager）读取，token 不写入输出。
- `-AllowDirty`、`-SkipTests`、`-SkipBuild` 仅供本地验证（例如只重新生成 SHA256SUMS），**不允许**与 `-Publish` 同用。
- 代码签名评估见 [CODE_SIGNING.md](CODE_SIGNING.md)；当前仍未签名。

## 安装器行为（MediaLibrary.iss）

- `AppId` 固定，用于同一程序的升级 / 卸载关联；`PrivilegesRequired=lowest`，默认每用户安装；`DefaultDirName={code:GetDefaultInstallDir}`，`UsePreviousAppDir=yes`。
- `GetDefaultInstallDir`（`[Code]`，`DefaultDirName` 在向导创建前展开时调用）：
  - 用 `kernel32.GetDriveTypeW` 按 A→Z 枚举，跳过系统盘（`ExpandConstant('{sd}')` 的首字母），取第一个 `DRIVE_FIXED = 3` 的硬盘，返回 `<盘>:\MediaLibrary`；
  - 可移动盘（2）、网络盘（4）、光驱（5）等都不会被选中；在只有系统盘的机器上回退到旧默认 `{localappdata}\Programs\MediaLibrary`；
  - 旧版本已安装的路径由 `UsePreviousAppDir=yes` 优先，安装器不会因为新默认在 D 盘而迁移已有安装或用户数据。向导目录页仍可手动改路径并继续走 UNC 拒绝 / 可写探针检查。
- `[Files]` 只把 `dist\MediaLibrary\*` 安装到 `{app}\app`；`[InstallDelete]` 升级时只清空 / 替换 `{app}\app`（程序目录）。
- `[Dirs]` 创建 `data`、`待整理`、`游戏`、`番剧`、`视频`、`图片`、`音声`，均带 `uninsneveruninstall`；卸载不删除这些目录及其内容。`[UninstallDelete]` / `[UninstallRun]` 未使用。
- 快捷方式：开始菜单（卸载移除），可选桌面图标（默认勾选）。
- `NextButtonClick(wpSelectDir)` 在离开目录选择页时：
  - 拒绝 UNC / 网络路径（`\\...`）；
  - 对所选目录（或其最近的已存在父目录）尝试写入并删除 `.media-library-write-probe.tmp`；失败则显示中英双语错误并留在该页，避免装到 Program Files、只读位置或受保护目录。
- 安装器包含英文与简体中文界面（`compiler:Languages\ChineseSimplified.isl`）。
- 安装器未做代码签名；SmartScreen 可能提示未知发布者。这属于分发限制，不绕过。

## 可写目录与启动错误

- 运行时 `AppPaths.ensure_writable()` 创建 `data\logs` / `data\covers` 并写入再读回 / 删除 `.media-library-write-test-<pid>.tmp`；`bootstrap()` 使用它。若当前用户不能写入运行目录，应用启动前弹出中英双语“无法写入运行数据目录”说明并退出；不会写媒体文件。
- 安装器层面在选择目录时已提前探测可写性；便携版若解压到只读位置，同样由运行时提示处理。

## 自检接口（`--self-check`）

打包后可无窗口自检；初始化后退出，不需要人工点击。它用于 CI / 安装验收，不会请求网络，也不会修改媒体文件：

```powershell
$env:MEDIA_LIBRARY_HOME = 'D:\temp\media-library-selfcheck'
& '.\dist\MediaLibrary\MediaLibrary.exe' --self-check
$LASTEXITCODE
Get-Content "D:\temp\media-library-selfcheck\data\self-check.json"
```

Windows 的 windowed EXE 不显示 stdout；结果写到当前 home 的 `data\self-check.json`，并用退出码 0 / 1 表示成功 / 失败。开发模式也可 `.\.venv\Scripts\python.exe -m media_library --self-check`。报告包含：版本、是否 frozen、home、schema、各阶段 `schema_at_least_*` 断言（当前必需 ≥ v17）、中英文翻译是否加载、默认根数量、libmpv 目录、mpv 版本、标签 / 书签数量；任何一步异常写入 `error` 与 `traceback`。`selfcheck.py` 是后续诊断命令的稳定入口。

## 验收命令与实例

1. **打包后自检**（干净 home）：
   ```powershell
   $env:MEDIA_LIBRARY_HOME = 'C:\path\to\media-library\.local\packaging-verify\selfcheck-home'
   & '.\dist\MediaLibrary\MediaLibrary.exe' --self-check
   Get-Content "$env:MEDIA_LIBRARY_HOME\data\self-check.json"
   ```
2. **便携布局**：解压 `MediaLibrary-<version>-portable.zip` 到临时目录并运行 `app\MediaLibrary.exe`；确认窗口可打开、根目录创建 `data\` 与五个分类 + `待整理`，退出后日志 `Media Library <版本> initialized ... schema=v8`、退出码 0。
3. **安装 / 升级 / 卸载**：使用隔离临时安装目录（绝不使用真实媒体或默认 Programs 目录测试删除）。`packaging\verify_install.ps1` 自动执行（详见脚本头注释）：
   - 静默安装到测试根，检查 `app\MediaLibrary.exe` 和目录布局；
   - 在 `data` 与分类目录写入合成哨兵文件，再运行安装器（升级 / 重装）确认哨兵仍在、程序可运行；
   - 卸载后确认 `app\MediaLibrary.exe` 已移除、`data` 与分类目录 / 哨兵仍在。
   不要对真实个人数据目录执行“卸载验证”。
4. **真实窗口验收**：安装后从开始菜单 / 直接 exe 启动；验证当前 v1.0.0 界面（阶段 10 徽标）。本机通过最终便携 zip 启动：进程窗口标题“媒体库”、Responding=True，正常关闭后日志退出码 0；也通过 `--self-check`。由于 CUA 对打包后的 MediaLibrary 窗口句柄调用在 30–90 秒超时，未用 CUA 进行打包后 GUI 交互验收；最终桌面 GUI 人工验收建议在新的干净用户环境中进行（见交接文档）。

## 阶段 10 实测摘要（2026-12-15）

- 工具：已安装 PyInstaller 6.22.3 与 Inno Setup 7.1.1（本机 `%LOCALAPPDATA%\Programs\Inno\ISCC.exe`，`build.ps1` 自动找到）；构建机 Python 3.14.6 + Anaconda PySide6 6.11.0。最终构建 `Success` 于 v1.0.0。
- 产物：`dist\MediaLibrary` 约 248 MB；`dist\MediaLibrary-1.0.0-portable.zip` 106.6 MB；`dist\installer\MediaLibrary-Setup-1.0.0.exe` 78.5 MB。Qt `platforms`（qwindows / qoffscreen 等）、imageformats、styles 等插件已收集；locales 两个 JSON 位于 `_internal\media_library\locales`；打包时内嵌的 `stage.badge` 已是“阶段 10 · 打包与自检”。
- 最终便携 zip 解压到 `.local\packaging-verify\portable-final`：
  - 无窗口自检退出码 0；报告 `ok: true, frozen: true, version: 1.0.0, libmpv_loaded: true, schema: 8`，home 指向解压根，启动时创建 `data\`、五个分类与 `待整理`。
  - 正常启动 GUI：`windowTitle=媒体库`、`Responding=True`，日志 `Loaded python-mpv 1.0.8 from ...\portable-final\app\libmpv`、`Media Library 1.0.0 initialized ... schema=v8`、扫描 5 roots 0 errors；用 `CloseMainWindow()` 关闭后日志退出码 0。
- 安装器（最终 `MediaLibrary-Setup-1.0.0.exe`）编译成功；`packaging\verify_install.ps1` 静默验收 **PASS**（`.local\install-verify`）：
  - 全新静默安装到隔离根（非默认 Programs 目录）：`app\MediaLibrary.exe`、`libmpv-2.dll`、`data`、`待整理` 与五个分类均存在。
  - 在 `data` 和 `视频` 写入合成哨兵、在 `app` 写入“旧版残留”临时文件；运行安装后 exe `--self-check` 退出码 0，报告 frozen / libmpv / schema 均正常。
  - 再次静默运行同一安装器（覆盖升级 / 重装到同一根）：安装器成功退出 0；`app\leftover-from-old-version.tmp` 被清掉（app\ 被替换），而 `data\upgrade-sentinel.txt`、`视频\升级保留合成测试.txt` 与 `data\library.db` 原样保留（SHA-256 一致）。
  - 静默卸载：退出码 0；`app\MediaLibrary.exe` 被移除；`data\upgrade-sentinel.txt`、`data\library.db`、`data\self-check.json`、`视频\升级保留合成测试.txt` 及 `待整理`、五个分类目录全部保留。
  - 注：验收脚本使用正式 AppId，因此运行前会检查注册表卸载项 / 开始菜单分组；若机器上已存在真实 Media Library 安装则拒绝执行，避免改写 / 误删正式安装信息。不应对真实安装直接跑卸载验证。
- 安全与代码审阅修复（在最终构建前完成并回归）：
  - 安装器不再无条件 `[InstallDelete]` 整个 `app`；仅当 `app\.media-library-install` 安装标记存在时，在 `ssInstall` 清理受管 app 文件夹。选择目录时若发现已有 `app` 却没有该标记，则报错要求换目录；避免误删用户 `D:\Tools\app` 之类的无关目录。标记文件由构建脚本写入 app 根。
  - 写入探测现在覆盖 `data\`、`logs\`、`covers\` 三个目录。
  - 书签字段与标签在同一数据库事务中保存；标签失效时创建不会落库、编辑不会部分生效。
  - URL 规范化修复：`https:example.com` 归一为 `https://example.com`；查询串里含 `://` 不再误判；`example.com:8080` / `localhost:8000` 作为 host:port 补 `https://`；非法 scheme 仍拒绝。
  - 书签列表标签改为一次批量查询，避免每书签额外连接；安装器版本信息动态使用 `{#AppVersion}.0`。
  - 最终测试 **116 项全部通过**，Ruff 检查与格式检查通过。

## 已知限制与后续修改接口

- 未签名、无自动更新、无多用户共享安装（每用户安装）；不附带旧版 Python / Anaconda 环境，只依赖 PyInstaller 收集结果。
- 如新增依赖 / Qt 插件 / 数据文件：更新 `packaging\media_library.spec` 的 `hiddenimports` / `datas`（或添加 `collect_data_files`），重新跑自检与窗口验收。`entry.py` 只调用 `media_library.app.main`，应用启动逻辑仍集中在 `app.py`。
- 如新增数据库迁移：更新 `selfcheck.py` 的最低 schema 断言与测试；不要改 `AppId`，否则升级会变成新程序。版本只需改 `src/media_library/__init__.py` 的 `__version__`（`pyproject.toml` 动态读取），构建脚本自动读取并命名产物；安装器文件版本也使用该版本（`{#AppVersion}.0`）。
- 安装器会在 `dist\MediaLibrary\.media-library-install` 写受管标记；不要删除或重命名它，否则升级时安装器会拒绝覆盖该目录，同时也不会自动清理旧 app 文件。
- 发布前请复核 `THIRD_PARTY.md` 中 libmpv 的 LGPL 版本 / 许可文本与替换库方式；本阶段只携带现有 `LICENSE.LGPL` / `build-details.md`，不构成法律意见。
- 安装器只测试本机隔离目录；未在第二台干净电脑 / 无 Python 环境验证。正式分发前建议在干净的 Windows 虚拟机测试。

## v1.1.0 实测摘要（2026-12-15）

- **版本与测试**：`pyproject.toml` 与 `media_library.__version__` 升到 **1.1.0**；schema 仍为 v8，无新迁移。完整测试 **122 passed**，`ruff check .` / `ruff format --check .` 通过。
- **播放器**：新增 `ui/player_widgets.py`（`SeekBar`、自绘 `make_player_icon`）和主题 `MEDIA_PLAYER_STYLE`，`ui/player_dialog.py` 重写为 PotPlayer 风格深色布局（保留 `_track_list` / `_progress` / `_time_label` 等原测试使用的属性名）。`playback/engine.py` 增加音量 / 静音 API。新增测试覆盖：拖动中只预览、定时刷新不覆盖预览、松开才提交 seek；音量 ±5、静音切换、音量非 0 自动解除静音；空格 / ←→（10 秒）/ ↑↓ / M / S；停止结算会话并重播；播放列表折叠与恢复、全屏隐藏与恢复。
- **真实引擎冒烟**（开发模式、合成 8 秒 MP4、临时 home `.local\player-real-preview`，无真实媒体）：内嵌播放到 0.4s 后绝对跳转到 4.0s 成功；暂停；-10s 到 0s、+10s 到约 7.97s；停止后状态 `ready`、时间 `--:-- / --:--`、会话 1 条；关闭后无错误。窗口截图在 `.local\verification\stage11_player_real.png`，样式预览在 `.local\verification\stage11_player_preview.png`。
- **安装器默认目录探测**：把实际 `MediaLibrary.iss` 中的 `[Code]` 声明与 `GetDefaultInstallDir` 原样抽出编译为 `.local\iss-probe\probe.exe`，在 `InitializeSetup` 中用 `ExpandConstant('{code:GetDefaultInstallDir}')` 记录到日志：本机结果为 **`D:\MediaLibrary`**（见 `.local\verification\stage11_installer_default_dir_probe.log`）。该探测在安装前 `Result := False` 退出，未创建 `D:\MediaLibrary`。`packaging/MediaLibrary.iss` 保持 UTF-8 BOM（`tests/test_packaging_installer.py` 断言 BOM 与默认目录函数的关键行）。
- **构建产物**：`dist\MediaLibrary-1.1.0-portable.zip`（106.6 MB）、`dist\installer\MediaLibrary-Setup-1.1.0.exe`（78.5 MB）、`dist\MediaLibrary\`（约 248 MB）。旧 1.0.0 的 zip / 安装器已从 `dist` 删除（git 标签 `v1.0.0` 仍可回顾）。构建日志 `.local\verification\stage11_build.log`。
- **便携包验收**：解压到 `.local\packaging-verify\portable-v110`；`app\MediaLibrary.exe --self-check` 退出码 0，报告 `ok=true, app_version=1.1.0, frozen=true, schema=8, schema_at_least_8=true, libmpv_loaded=true, mpv_version=1.0.8, default_roots=5`；正常启动窗口标题“媒体库”、Responding=True，日志 `Media Library 1.1.0 initialized ... schema=v8`、5 roots 0 errors；`CloseMainWindow()` 后退出码 0。
- **隔离身份安装验证**：本机已有真实正式安装 `C:\MediaLibrary`（注册表卸载项 `Media Library 1.0.0 @ C:\MediaLibrary\`、开始菜单分组，运行中进程 PID 68928）且在测试期间一直运行。因此：
  - 没有修改 / 卸载 / 升级该正式安装，也没有直接对正式 AppId 运行静默验证；仓库里的 `packaging\verify_install.ps1` 仍保持“检测到已有正式安装就拒绝”的保护。
  - 复制同一份 `MediaLibrary.iss` 到 `.local\verify-variant`，只把 `MyAppName` 改为 `Media Library Isolated Verify`、`AppId` 换成另一个 GUID，编译成隔离验证安装器；临时复制 `verify_install.ps1` 去掉预检拦截（临时脚本运行后即删除，未改仓库脚本），用 `-TestRoot .local\install-verify-v110` 执行：静默安装 → 目录 / exe / libmpv / data 检查 → `--self-check` → 重装（旧 app 残留被清、data 与视频哨兵 SHA-256 不变）→ 静默卸载（app exe 删除，data / 分类 / 哨兵保留）**PASS**。日志：`.local\verification\stage11_install_verify_variant.log`。
  - 验证后复查：真实卸载注册表项仍是 `Media Library 1.0.0 @ C:\MediaLibrary\`，开始菜单 `Media Library` 分组仍在、`Media Library Isolated Verify` 分组已移除，`C:\MediaLibrary\app\MediaLibrary.exe` 仍在，原运行进程（当轮 PID 68928）未受影响。
- **后续若本机已存在正式安装**：不要为了跑 `verify_install.ps1` 去卸载真实安装；可在独立 Windows 用户 / 虚拟机里跑，或按上面的方式用不同 AppId / 名称的隔离身份变体验证安装机制。若需要把该流程固化成正式脚本，属于下一步打包工具改进（本轮未改 `verify_install.ps1`）。

## v1.2.0 实测摘要（2026-12-15）

- **版本与数据库**：`pyproject.toml` / `media_library.__version__` 升到 **1.2.0**；schema 升到 **v9**（迁移 `dlsite_metadata_genres`；`selfcheck` 最低检查改为 `schema_at_least_9`）。完整测试 **140 passed**，`ruff check .` / `ruff format --check .` 通过。
- **DLsite 自动元数据**：详见 [ROADMAP.md](ROADMAP.md) 的 v1.2.0 节与 [DLSITE_BOUNDARY.md](DLSITE_BOUNDARY.md)。本机直接请求 `https://www.dlsite.com/api/product/maniax/fetchProduct/RJ294126?...` 在 20 秒后超时（无 HTTP 响应；另一抓取通道也超时），因此**未完成真实在线验证**；解析 / 映射由 `tests/fixtures/dlsite/` 的 7 个 Mysterken/DLsiteMetadata（MIT）录制响应离线测试，主窗口自动触发由假客户端测试。若本机要实装验证，需要在能访问 DLsite 的网络（或系统代理 / `HTTPS_PROXY`）中测试；没有把 fixture 测试算作实时验证。
- **UI 预览**：`.local\verification\stage12_dlsite_preview.png`（离屏、合成封面与合成客户端；验证网格裁切封面、详情完整封面、元数据与标签分组显示）。
- **构建产物**：`dist\MediaLibrary-1.2.0-portable.zip`（106.6 MB，SHA-256 `178703A45EBBA16A38197FAAF5C96E07F453DA492CFF64846CA46926917200F7`）、`dist\installer\MediaLibrary-Setup-1.2.0.exe`（78.6 MB，SHA-256 `EB804092D995A7850353E7DD5B60AEC23CDBBC5318B6DA29657D0EBA297D313C`，文件版本 1.2.0.0）。旧 1.1.0 的 zip / 安装器已从 `dist` 删除。构建日志 `.local\verification\stage12_build.log`。
- **便携包验收**：解压到 `.local\packaging-verify\portable-v120`；`app\MediaLibrary.exe --self-check` 退出码 0，报告 `ok=true, app_version=1.2.0, frozen=true, schema=9, schema_at_least_9=true, libmpv_loaded=true, mpv_version=1.0.8, default_roots=5`；正常启动窗口标题“媒体库”、Responding=True，关闭退出码 0；日志 `Media Library 1.2.0 initialized ... schema=v9`、5 roots 0 errors。
- **隔离身份安装验证**：与 v1.1.0 相同：真实安装存在时仓库 `verify_install.ps1` 的预检按设计拦截，不修改它、不动正式安装；在 `.local\verify-variant` 用同内容但不同 `MyAppName` / `AppId` 的隔离副本编译成功，临时脚本去掉预检对 `-TestRoot .local\install-verify-v120` 执行 安装 → 自检 → 重装 / 升级 → 静默卸载 **PASS**（日志 `.local\verification\stage12_install_verify_variant.log`；临时脚本与变体已删除）。
- **正式安装复核**：验证时注册表卸载项显示用户已自行从 1.0.0 升级到 `Media Library 1.1.0 @ C:\MediaLibrary\`，开始菜单 `Media Library` 分组与 `C:\MediaLibrary\app\MediaLibrary.exe` 仍在，隔离 `Media Library Isolated Verify` 分组已移除；本会话没有对 `C:\MediaLibrary` 执行任何写操作（它是真实数据）。v1.2.0 安装器保留同一 AppId 与 `UsePreviousAppDir`，用户运行后仍会装回 E 盘并把 schema 从 8 迁到 9。

## v1.2.1 实测摘要（2026-12-15）

- **版本**：`pyproject.toml` / `__init__.py` 升到 **1.2.1**（patch，仅小功能迭代）；schema 仍 **v9**，无迁移。完整测试 **142 passed**，`ruff check .` / `ruff format --check .` 通过。
- **功能**：按用户要求取消扫描后的自动 DLsite 联网；新增详情“重新获取”、工具栏“获取新媒体（N）”（仅尚无 provider 元数据字段的符合条件条目）、“全量获取（N）”（全部符合条件条目，先确认）；所有获取显示 `正在获取：RJ…（done/total）` 进度面板和进度条。详细规则见 ROADMAP v1.2.1 节 / README。本机系统代理（FlClashCore 127.0.0.1:7890）下新进程单次实查 `RJ01123467` 成功（1.35 秒），运行中的旧进程因启动时 cached 直连而超时。
- **测试**：新增手动目标列表 / force 重查测试、重写 UI 测试为手动获取→重查→重扫不联网→确认全量 / gate 阻塞时进度面板检查。**未在真实 E 盘安装上做 CUA 交互验收**；界面用离屏截图 `.local\verification\stage13_v121_toolbar.png`、`stage13_v121_progress.png`、`stage13_v121_done.png` 验证。
- **产物**：`dist\MediaLibrary-1.2.1-portable.zip`（106.7 MB，SHA-256 `2DA631C0B35E1A84CFE9B1E8C2F74195373E5B0BC9AC578D2A41D229ED922C2F`）、`dist\installer\MediaLibrary-Setup-1.2.1.exe`（78.6 MB，SHA-256 `4B62308BF7975A12BC84B0D088088ACF825151726CD1849E49FF3A36DAC81922`）；旧 1.2.0 dist 产物已删。构建日志 `.local\verification\stage13_build.log`。
- **便携包**：`.local\packaging-verify\portable-v121` 解压；`--self-check` exit 0，`app_version=1.2.1, frozen=true, schema=9, schema_at_least_9=true, libmpv_loaded=true, mpv_version=1.0.8`；GUI 标题“媒体库”、Responding=True、关闭 exit 0；日志 `Media Library 1.2.1 initialized ... schema=v9`、5 roots 0 errors。
- **安装器隔离验证**：与之前相同的不同 AppId/名称验证安装器，临时脚本去掉预检（未改仓库脚本）对 `.local\install-verify-v121` 执行安装→自检→重装→静默卸载 **PASS**（`.local\verification\stage13_install_verify_variant.log`）。验证后真实注册表仍是 `Media Library 1.2.0 @ C:\MediaLibrary\`（用户自行升级到 1.2.0），开始菜单 / exe 仍在、隔离分组已移除，本会话未写 `C:\MediaLibrary`。

## v1.2.2 实测摘要（2026-12-15）

- **版本**：`pyproject.toml` / `__init__.py` 升到 **1.2.2**（patch）；schema 仍 **v9**，无迁移。完整测试 **142 passed**，`ruff check .` / `ruff format --check .` 通过。
- **变更**：DLsite 元数据改走公开只读 API `https://dlsite.null-base.com/v1/works/{RJ}`（默认 404 时尝试 `?site=home`）；`DlsiteOnlineClient` 每次请求动态读系统代理并构建显式 `ProxyHandler` opener，支持 `proxy` 参数 / `MEDIA_LIBRARY_METADATA_PROXY` 内代理（`none` 关闭）；封面经代理从 img.dlsite.jp 下载。旧的 `tests/fixtures/dlsite/` 插件 fixture 已删，`tests/test_dlsite_online.py` 重写覆盖新 API 映射 / 重试 / 状态码 / 动态代理。
- **真实请求实测**（成功）：系统代理 127.0.0.1:7890 时新客户端实查用户三条 `RJ01123467` / `RJ01124502` / `RJ315852` 全部成功（0.45s / 0.70s / 0.88s；8 / 8 / 5 个标签；第一条封面 236,442 B 下载成功）。请求只发往 null-base API 与 img.dlsite.jp，未再直连 DLsite fetchProduct。元数据对话框文案同步去掉“后台自动查询”。
- **产物**：`dist\MediaLibrary-1.2.2-portable.zip`（106.7 MB，SHA-256 `80184A6F3889121A779CE1106B52E7F3C64BBF1652DD3F9ED9D631E54F053F9E`）、`dist\installer\MediaLibrary-Setup-1.2.2.exe`（78.6 MB，SHA-256 `558DC74B8044DD0EA00B8F57BC7AEFF62391047C745708CAEF062D70A08A9773`）；旧 1.2.1 产物已删。构建日志 `.local\verification\stage14_build.log`。
- **便携包**：`.local\packaging-verify\portable-v122`；`--self-check` exit 0（version 1.2.2、frozen、schema 9、libmpv 1.0.8）；GUI 标题“媒体库”、Responding=True、关闭 exit 0；日志 `Media Library 1.2.2 initialized ... schema=v9`、5 roots 0 errors。
- **安装器隔离验证**：同 v1.2.1 流程，`.local\install-verify-v122` 安装→自检→重装→卸载 **PASS**（`.local\verification\stage14_install_verify_variant.log`）；验证时真实安装仍是用户自行运行的 `Media Library 1.2.1 @ C:\MediaLibrary\`（PID 57892，本会话未触碰），开始菜单 / exe 不变，隔离分组已移除。

## v1.3.0 实测摘要（2026-12-15）

- **版本 / 测试**：`pyproject.toml` / `__init__.py` 升到 **1.3.0**；schema 仍 **v9**，无迁移。完整测试 **144 passed**，`ruff check .` / `ruff format --check .` 通过（92 个文件格式正确）。
- **新增 / 改动**：`ui/settings_dialog.py`（Steam 风格设置页：语言 + 外观模式）；`AppSettings.theme` 与 SettingsStore 持久化；`ui/theme.py` 双主题（默认浅色通过 HSL 亮度反转生成 + 深色 Steam 风）；`style_for` 替换所有对话框样式常量；`LibraryCardDelegate` 调色板；主界面右上角“设置”按钮、版本号眉标题 / 侧栏；元数据对话框文案修复。详见 README v1.3.0 与 ROADMAP v1.3.0。
- **离屏预览**：`.local\verification\stage15_default_preview.png`（默认浅色 1440×900）、`stage15_dark_preview.png`（黑暗）、`stage15_settings_preview.png`（设置页 900×600）；均检查可读，设置页左侧分类 + 两张卡片显示正常。真实 E 盘安装未做 CUA 交互验收。
- **产物**：`dist\MediaLibrary-1.3.0-portable.zip`（106.7 MB，SHA-256 `A258C1116417BFB9FEFE2968FEA5C7CD1FA9991EFA228CDE2A22680E202C1BB4`）、`dist\installer\MediaLibrary-Setup-1.3.0.exe`（78.6 MB，SHA-256 `D2992B4822FA9B0AACA5AB64ABA5D7C55EC312213FD522D63D8ECD851AF58549`，文件版本 1.3.0.0）；旧 1.2.2 产物已删；构建日志 `.local\verification\stage15_build.log`。
- **便携包**：`.local\packaging-verify\portable-v130`；`--self-check` exit 0（`app_version=1.3.0, frozen=true, schema=9, schema_at_least_9=true, libmpv_loaded=true, mpv_version=1.0.8, default_roots=5`）；GUI 标题“媒体库”、Responding=True、关闭 exit 0；日志 `Media Library 1.3.0 initialized ... schema=v9`、5 roots 0 errors。
- **安装器隔离验证**：不同 AppId / 名称验证安装器（临时脚本去掉预检）对 `.local\install-verify-v130` 执行安装→自检→重装→静默卸载 **PASS**（`.local\verification\stage15_install_verify_variant.log`）。验证时真实注册表是用户自行运行的 `Media Library 1.2.2 @ C:\MediaLibrary\`（PID 64308，本会话未触碰）；开始菜单 / exe 仍在、隔离分组已移除。v1.3.0 保留 AppId、`UsePreviousAppDir=yes`，升级仍装回 `C:\MediaLibrary` 且 schema v9 / 数据不变；新设置 `theme` 缺省为 default（浅色），已有 config.json 无 theme 字段会自动使用默认浅色。

## v1.3.1 实测摘要（2026-12-15）

- **版本 / 测试**：`pyproject.toml` / `__init__.py` 升到 **1.3.1**（patch）；schema 仍 v9。完整测试 **144 passed**，Ruff 通过（92 文件）。仅改动：设置按钮从主 header 移到侧栏左下（提示卡下、版本号上），新增 `settingsSidebarButton` 样式；`tests/test_window.py` 增加按钮 objectName 断言。离屏截图 `stage15_default_preview.png` 等已重渲染确认按钮位于左下。
- **产物**：`dist\MediaLibrary-1.3.1-portable.zip`（106.7 MB，SHA-256 `A949A041E0DC0A0933D74C17485AA2FBEC2AD3D0582386C6B0BD266B3258D805`）、`dist\installer\MediaLibrary-Setup-1.3.1.exe`（78.6 MB，SHA-256 `69BC0BD5A6A0DE52D0E7B7F0DF5C02B7051EA86F1502D1A676936A047AA5DA7C`）；旧 1.3.0 dist 产物已删；构建日志 `.local\verification\stage16_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v131` 自检 exit 0（ok、version 1.3.1、schema 9、mpv 1.0.8）；GUI 标题“媒体库”、Responding、关闭 exit 0；`.local\install-verify-v131` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage16_install_verify_variant.log`）。验证时真实安装为用户运行的 `Media Library 1.3.0 @ C:\MediaLibrary`（PID 38732，本会话未触碰）。

## v1.3.2 实测摘要（2026-12-15，Step 1 发布工程基线）

- **版本 / 许可证**：`pyproject.toml` / `__init__.py` 升到 **1.3.2**；用户选定 **GPL-3.0-only**，新增根 `LICENSE`（GNU GPL v3.0 官方文本，34,674 字节，232 行）；`pyproject.toml` 设 `license = "GPL-3.0-only"`、`license-files = ["LICENSE"]`；`packaging/build.ps1` 构建时把 `LICENSE` 复制进 `app/`，便携包与安装版都会带 license。schema 仍 v9，无迁移。
- **工程基线**：新增 `.github/workflows/ci.yml`（Windows runner、Python 3.12、`pip install -e ".[dev]"`、ruff check / format / pytest；只读权限，不发布资产）；`tests/test_selfcheck.py` 在缺 libmpv 时 skip（`test_playback` 已有 skip）。新增 `CONTRIBUTING.md`、`.github/ISSUE_TEMPLATE/bug_report.md`、`feature_request.md`、`docs/screenshots/{default-light,dark,settings}.png`，README 增加截图、许可证、贡献说明并修正 SQLite v8→v9 陈旧描述。**GitHub Actions 尚未在远端实际运行验证；未改公开状态、未创建 Release，遵守“不公开发布”。**
- **测试 / lint**：完整 **144 passed**，Ruff check / format 通过（96 个文件）。
- **产物**：`dist\MediaLibrary-1.3.2-portable.zip`（106.7 MB，SHA-256 `7DC5F2A55D73566458A7D4D55BBB236D3A51808DF6584912FE656793E7AC4D4D`）、`dist\installer\MediaLibrary-Setup-1.3.2.exe`（78.6 MB，SHA-256 `28455285D0060C01649E0FBBB927EB9B4C1375513144CF2A33D1FF1C68CCB4FC`）；旧 1.3.1 dist 产物已删；构建日志 `.local\verification\stage17_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v132` 自检 exit 0（ok、version 1.3.2、schema 9、mpv 1.0.8）、GUI 正常启动关闭；`app\LICENSE` 存在于 dist 与便携包（34,674 字节）；`.local\install-verify-v132` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage17_install_verify_variant.log`）。验证时真实安装为 `Media Library 1.3.0 @ C:\MediaLibrary`（未触碰）。
- **下一步**：Step 2（v1.4.0）：元数据缓存（schema v10）、设置页网络 / 代理 UI、错误分型与重试。

## v1.4.0 实测摘要（2026-12-15，Step 2：元数据缓存与网络设置）

- **版本 / 存储**：`pyproject.toml` / `__init__.py` 升到 **1.4.0**（minor）；schema **v10**（`metadata_cache` 表 + `fetched_at` 索引）；settings schemaVersion **2**（`proxy_mode` / `proxy_url` / `metadata_cache_ttl_days`，旧 v1 config 自动默认）。本轮未新增真实联网请求。
- **改动**：`metadata/cache.py`（缓存成功 / 错误记录、统计、清除、60 秒限流冷却持久化到 `app_meta`）；`DlsiteMetadataSync` 支持 `prefer_cache`（“获取新媒体”缓存优先 / 过期网络失败回退；“重新获取” / “全量获取”仍联网刷新）；`DlsiteOnlineClient` 支持 proxy_mode / proxy_url / set_proxy / check_connection，保留 `MEDIA_LIBRARY_METADATA_PROXY` 优先；设置页新增 940×760“界面与网络”卡片（代理模式、地址、测试连接、应用网络设置、缓存统计与清除），主窗口 `set_network_settings` 持久化并热更新 client；自检新增 `schema_at_least_10` 必需项；README/docs/screenshots 更新。
- **测试 / lint**：完整 **156 passed**（新增缓存 / 代理 / 设置 v2 / 网络 UI 测试 12 项），Ruff check / format 通过（97 文件）。
- **产物**：`dist\MediaLibrary-1.4.0-portable.zip`（106.7 MB，SHA-256 `EF7C32900D93BEA65037AD446F4BB760544D0011B5A7B5B01F8BCF640D7F7415`）、`dist\installer\MediaLibrary-Setup-1.4.0.exe`（78.6 MB，SHA-256 `F479B4891876525C6CD0E36C00FA4A2798BF25599B8B837F22F53125B1A9048A`）；旧 1.3.2 dist 产物已删；构建日志 `.local\verification\stage18_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v140` 自检 exit 0（ok、version 1.4.0、schema 10、schema_at_least_10 true、LICENSE 34,674 字节）、GUI 正常启动关闭；`.local\install-verify-v140` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage18_install_verify_variant.log`）。验证时真实安装注册表为 `Media Library 1.3.0 @ C:\MediaLibrary`（未触碰，app 未运行）。
- **未验证 / 限制**：GitHub Actions 仍未在远端实际触发；设置页测试连接与真实代理模式未做本轮真实联网（离屏预览 `.local\verification\stage15_settings_preview.png` 检查通过，缓存标签因测试环境禁用在线元数据显示 disabled）；无 SOCKS；仅单一 null-base 来源；封面缓存未做。

## v1.4.1 实测摘要（2026-12-15，Step 3 第一阶段）

- **版本 / 测试**：**1.4.1**（patch）；schema 仍 v10、settings schema 2 未变。完整 **160 passed**（新增 `tests/test_tasks.py` 4 项：pending 存储 / 合并 / 损坏、失败落盘 + 新控制器重试、TaskCenter 并发互斥 / 取消；`tests/test_dlsite_ui.py` 新增失败后“重试失败（1）→成功→按钮隐藏”UI 流程），Ruff 通过（102 文件）。
- **架构改动**：新增 `tasks/center.py::TaskCenter`（`_ScanWorker` / `_MetadataWorker` 从主窗口迁出、统一信号、单并发与取消）；`tasks/pending.py::PendingTaskStore`（`data/pending_tasks.json` 原子写、合并 touched、损坏容错）；`ui/metadata_controller.py::MetadataController`（元数据状态 / 行为 / 完成信号）；MainWindow 接入控制器并新增 `重试失败（N）` 工具栏按钮；`MainWindow` 现约 2,182 行（原 2,274 行），**仍未到 <1200 目标**，`ThemeManager` 与详情 / 游戏等拆分留待下一轮；Step 3 标记为进行中。
- **产物**：`dist\MediaLibrary-1.4.1-portable.zip`（106.7 MB，SHA-256 `A73677857C2E2919CD83DB1769BE17C927D9887B9E7C4DDF02143E495C32A9FB`）、`dist\installer\MediaLibrary-Setup-1.4.1.exe`（78.6 MB，SHA-256 `19C02D37501630C7E2151793141023553B29BE7C9C5CEDA99863CCEC7E93133B`）；旧 1.4.0 dist 已删；构建日志 `.local\verification\stage19_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v141` 自检 exit 0（version 1.4.1、schema 10、ok）、GUI 启动关闭正常；`.local\install-verify-v141` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage19_install_verify_variant.log`）。验证时真实安装注册表仍为 `Media Library 1.3.0 @ C:\MediaLibrary`（未触碰）。

## v1.4.2 实测摘要（2026-12-15，Step 3 收尾）

- **版本 / 测试**：**1.4.2**（patch）；schema 仍 v10、settings schema 2 未变。完整 **161 passed**（新增设置控制器网络应用失败回滚测试），Ruff 通过（103 文件）。
- **改动**：新增 `ui/settings_controller.py::SettingsController`（语言 / 主题 / 网络 settings 的校验、保存、应用；保存失败记录 error key；网络设置先保存并应用 client，若应用失败则恢复旧 config / context / client 并回报 `error.apply_network`）；MainWindow 的 `_settings` / `_settings_store` 改为只读 property，方法委托控制器；`set_language` / `set_theme` / `set_network_settings` 外部行为不变。按用户 2026-12-15 要求，**不再以 `<1200` 行作为验收硬指标**，Step 3 标记完成（主窗口约 2136 行，UI 装配仍在；核心任务 / 元数据 / 设置逻辑已迁出）。
- **产物**：`dist\MediaLibrary-1.4.2-portable.zip`（106.7 MB，SHA-256 `6563D0B74B16CA9E9C075043AAB8402ECA31312B542D36110F06E0B45107DE40`）、`dist\installer\MediaLibrary-Setup-1.4.2.exe`（78.6 MB，SHA-256 `562A3E6EDC5B054D9227384CA98F3AE3C1E87484CACC35A04830CAF3123B3E04`）；旧 1.4.1 dist 已删；构建日志 `.local\verification\stage20_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v142` 自检 exit 0（version 1.4.2、schema 10、ok）、GUI 启动关闭正常；`.local\install-verify-v142` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage20_install_verify_variant.log`）。验证时真实安装注册表仍为 `Media Library 1.3.0 @ C:\MediaLibrary`（未触碰）。
- **下一步**：Step 4（v1.6.0）自动化与播放体验：播放位置记忆、可选文件监听、封面缩略图缓存、备份 / 恢复；按用户要求以可读、鲁棒、稳定为先，不追求行数数字。

## v1.5.0 实测摘要（2026-12-15，Step 4 第一项：播放位置记忆）

- **版本 / 存储**：**1.5.0**（minor）；schema **v11**（新增 `playback_positions` 表）；settings schema 2 未变。完整 **166 passed**（新增 5 项），Ruff 通过（105 文件）。
- **改动**：`playback/positions.py::PlaybackPositions` + `is_resumable`（≥3s 且距结尾 ≥3s）；`AppContext.playback_positions` 由 bootstrap 创建；自检必需 `schema_at_least_11`；`PlayerDialog` 打开时定位上次文件并续播，播放中约每 2 秒及关闭 / 停止 / 切文件保存位置，EOF / 接近片尾清除，“重新播放”忽略续播并清除。新增 `tests/test_playback_positions.py` 与 `tests/test_media_dialogs.py` 3 项续播测试。
- **产物**：`dist\MediaLibrary-1.5.0-portable.zip`（106.7 MB，SHA-256 `75AF91F9E781E7F58D8A06451C67B072A94754E57E21480F3F20F56D5637CA4A`）、`dist\installer\MediaLibrary-Setup-1.5.0.exe`（78.6 MB，SHA-256 `2D770DF8F7F816422733470913EFB023DD67F65CF58EC2D7F35DB0E040FB0DA3`）；旧 1.4.2 dist 已删；构建日志 `.local\verification\stage21_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v150` 自检 exit 0（version 1.5.0、schema 11、schema_at_least_11 true、ok）、GUI 正常启动关闭；`.local\install-verify-v150` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage21_install_verify_variant.log`）。验证时真实安装注册表仍为 `Media Library 1.3.0 @ C:\MediaLibrary`（未触碰）。
- **Step 4 未完成项**：文件监听 / 新媒体队列、封面缩略图缓存与大库基准、备份 / 恢复 / 导出、音轨 / 字幕 / 倍速 / A-B 循环；本版只完成播放位置记忆。实际续播在本机用 FakeEngine 验证，未对真实音频 / 视频点验续播（已有 libmpv 测试未改）。

## v1.6.0 实测摘要（2026-12-15，Step 4 第二项：备份 / 导出 / 恢复）

- **版本 / 测试**：**1.6.0**（minor）；schema 仍 v11、settings schema 2 未变。完整 **170 passed**（新增 `tests/test_backup.py` 3 项 + 设置页存储按钮 UI 测试 1 项），Ruff 通过（107 文件）。
- **改动**：新增 `backup.py::BackupService`（`AppContext.backup_service`）：`VACUUM INTO` 备份到 `data/backups/library-*.db` + integrity / 必需表 / schema 校验 + 原子替换；元数据 JSON 导出到 `data/exports/metadata-*.json`（不含 metadata_cache）；`restore_database` 校验源文件、自动创建 `library-pre-restore-*.db` 安全备份，再以 SQLite backup API 覆盖并迁移到 v11。设置页 940×860 新增“存储与备份”卡片（立即备份 / 导出元数据 JSON / 从备份恢复…）；恢复需确认并提示重启。离屏截图 `stage15_settings_preview.png` 已重渲染、`docs/screenshots/settings.png` 更新并检查。
- **产物**：`dist\MediaLibrary-1.6.0-portable.zip`（106.7 MB，SHA-256 `E4B3DB627B1D92F1F7AFF129E6C622D31FFD41EE8F99121C558F8A33438EFC85`）、`dist\installer\MediaLibrary-Setup-1.6.0.exe`（78.6 MB，SHA-256 `52BB4AE562E85564B71B8A024CE41FA55CA4385CC1E0754F66ED765F958C1A67`）；旧 1.5.0 dist 已删；构建日志 `.local\verification\stage22_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v160` 自检 exit 0（version 1.6.0、schema 11、ok）、GUI 正常启动关闭；`.local\install-verify-v160` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage22_install_verify_variant.log`）。验证时真实安装注册表仍为 `Media Library 1.3.0 @ C:\MediaLibrary`（未触碰）。
- **限制 / 未验证**：恢复后不自动重载内存中的上下文，界面提示用户重启；真实用户数据上的恢复操作未点验（只用 `.local`/tmp 测试）；备份体积未压缩（约等于数据库大小）；已选备份文件不存在时的提示仅走服务层 / UI 状态行。Step 4 仍未全部完成（文件监听 / 缩略图 / 音轨倍速等）。

## v1.7.0 实测摘要（2026-12-15，Step 4 第三项：封面缩略图缓存）

- **版本 / 测试**：**1.7.0**（minor）；schema 仍 v11、settings schema 2 未变。完整 **173 passed**（新增 `tests/test_thumbnails.py` 3 项 + 主窗口 delegate 绑定断言），Ruff 通过（109 文件）。
- **改动**：`AppPaths.thumbs_dir`（运行时创建 + 可写探针）；新增 `thumbnails.py::ThumbnailCache`：惰性 480×270 JPEG 到 `data/thumbs/<sha256[:32]>.jpg`，key 含路径 / mtime_ns / 大小 / 目标尺寸 / 版本，临时文件 + 原子替换，缺失 / 损坏返回 None，`clear()` 仅删缓存；`AppContext.thumbnails` 由 bootstrap 创建；`LibraryCardDelegate.thumbnails` 接入，paint 优先缩略图、失败回退原图；未实现后台预取 / 大库 benchmark。
- **产物**：`dist\MediaLibrary-1.7.0-portable.zip`（106.7 MB，SHA-256 `5ABA900CD2F860BE7756BC41F8D256BCE5664D66916A0228C64EE538AF941823`）、`dist\installer\MediaLibrary-Setup-1.7.0.exe`（78.6 MB，SHA-256 `8D0BCDF1154D233F5C8EECE286FE7FB47765D8A3FE00F80105E21691AFB08410`）；旧 1.6.0 dist 已删；构建日志 `.local\verification\stage23_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v170` 自检 exit 0（version 1.7.0、schema 11、ok、data/thumbs 存在）、GUI 正常启动关闭；`.local\install-verify-v170` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage23_install_verify_variant.log`）。验证时真实安装注册表仍为 `Media Library 1.3.0 @ C:\MediaLibrary`（未触碰）。
- **未验证 / 待后续**：真实网格图片缩放效果 / 大库性能未点验；后台预取、1k/10k benchmark、音轨 / 字幕 / 倍速 / A-B 循环、文件监听未做。

## v1.8.0 实测摘要（2026-12-15，设置页版本概要与使用指南）

- **版本 / 测试**：**1.8.0**（minor）；schema 仍 v11、settings schema 2 未变。完整 **174 passed**（新增设置页版本概要 / GuideDialog / 引导按钮测试），Ruff 通过（110 文件）。
- **改动**：设置页右侧内容迁移到 `QScrollArea#settingsScroll`，新增“版本概要与使用指南”卡片（版本 / GPL-3.0-only / schema 概要 / 私有测试状态 / `打开软件功能与使用指南` 按钮）；新增 `ui/guide_dialog.py::GuideDialog`（880×760，9 章节可滚动文本，中英双语 key `guide.*` / `settings.about.*`）；主题 QSS 新增 guide / scroll / aboutVersionLabel；`docs/screenshots/settings.png`、`guide.png` 更新；`.local\verification\stage24_guide_preview.png` 已检查。
- **产物**：`dist\MediaLibrary-1.8.0-portable.zip`（106.7 MB，SHA-256 `C1A90FFC7F6BFFBAFE2534D304E5C835707858902B670E9D7DE172E1B6BCD233`）、`dist\installer\MediaLibrary-Setup-1.8.0.exe`（78.6 MB，SHA-256 `F2A3D8BF024857A6D423018F619AFEAF38ABF1BAB37F3B2CFF6834A68958D367`）；旧 1.7.0 dist 已删；构建日志 `.local\verification\stage24_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v180` 自检 exit 0（version 1.8.0、schema 11、ok）、GUI 正常启动关闭；`.local\install-verify-v180` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage24_install_verify_variant.log`）。验证时真实安装注册表仍为 `Media Library 1.3.0 @ C:\MediaLibrary`（未触碰）。
- **未验证 / 待后续**：指南文本覆盖此前已实现功能，不含尚未实现的后台预取、文件监听、音轨 / 倍速 / A-B 循环；设置页滚动条为系统默认样式。Step 4 仍未全部完成，自检优化尚未做。

## v1.9.0 实测摘要（2026-12-15，Step 4：目录监视 / 后台预取 / 大库基准）

- **版本 / 设置**：**1.9.0**（minor）；schema 仍 v11；settings schema **3** 新增 `watch_folders=False`。完整 **178 passed**（新增 watcher 去抖 / 禁用、设置页监视开关 / watcher 启用与保存、TaskCenter 后台缩略图预取测试），Ruff 通过（114 文件）。
- **改动**：新增 `tasks/watcher.py::LibraryWatcher`（QFileSystemWatcher + 3 秒单次防抖；监视在线根目录）；MainWindow 接入 watcher、扫描完成后刷新路径、关闭停止；`SettingsController.set_watch_folders` + `MainWindow.set_watch_folders`；设置页网络卡片新增 QCheckBox `_watch_checkbox`；`TaskCenter.prefetch_thumbnails` + `_ThumbnailPrefetchWorker`（最多 200 个，后台生成缩略图）；MainWindow `_reload_items` 按封面签名触发预取；新增 `scripts/benchmark_large_library.py` + `docs/BENCHMARK.md`（10k 全量列表 0.166s、搜索 0.014s）。guide 设置章节更新目录监视说明。
- **产物**：`dist\MediaLibrary-1.9.0-portable.zip`（106.7 MB，SHA-256 `263B6DB028CC95FC43965CC2BCFE619ADCBBBB030688C24272FF899920E8A41B`）、`dist\installer\MediaLibrary-Setup-1.9.0.exe`（78.6 MB，SHA-256 `5228E58303A715196B67EBB01EDE4506A91C86E4D31FFFA3B9AC121BF029E488`）；旧 1.8.0 dist 已删；构建日志 `.local\verification\stage25_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v190` 自检 exit 0（version 1.9.0、schema 11、ok）、GUI 正常启动关闭；`.local\install-verify-v190` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage25_install_verify_variant.log`）。验证时真实安装注册表仍为 `Media Library 1.3.0 @ C:\MediaLibrary`（未触碰）。
- **未验证 / 待后续**：真实目录事件未在真实安装上用 CUA 点验（watcher 用 `_on_directory_changed` 单元测试与 QFileSystemWatcher 路径注册验证）；10k benchmark 只测服务层 SQLite 列表 / 搜索，不含 Qt 绘制；播放器音轨 / 字幕 / 倍速 / A-B 循环、自检优化仍未做。

## v1.10.0 实测摘要（2026-12-15，Step 4 完成 + 自检优化）

- **版本 / 测试**：**1.10.0**（minor）；schema 仍 v11；settings schema 3 未变。完整 **179 passed**（新增播放器音轨 / 字幕 / 倍速 / A-B 选项测试；自检断言增强），Ruff 通过（114 文件）。
- **播放器选项**：`MpvEngine` 新增 `speed` / `set_speed` / `set_track` / `set_ab_loop` / `clear_ab_loop`（python-mpv 属性赋值；真实 libmpv smoke test 速度 1.0→1.5、A-B set/clear 成功）；`PlayerDialog` 右侧“播放选项”（音轨 / 字幕下拉、倍速循环 0.5×–2×、A-B 设置 / 清除 / 状态行，B 需晚于 A ≥0.5s，切换文件 / 停止清除）；QSS 新 `playbackOptions` 等；FakeEngine 测试覆盖。
- **自检优化**：`--self-check` `report_version=2`，新增 `database_integrity` / `_ok`、`library_items`、`metadata_cache_entries`、`translations_complete` / `translation_key_count`、`settings_schema` / `settings_language` / `settings_theme` / `watch_folders`、`data_writable`、`thumbs_dir_ready`、`pending_tasks_readable` / `pending_metadata_failures`、`python_version` / `platform`；required 增补 DB 完整性 / 翻译完整性 / 数据可写 / thumbs 就绪。实际便携包自检 exit 0：ok、version 1.10.0、schema 11、report_version 2、integrity ok、translations true、settings_schema 3。
- **产物**：`dist\MediaLibrary-1.10.0-portable.zip`（106.7 MB，SHA-256 `262948F401A98DB592477C91C56271CD1A76766A926C8AF061EB8C65AA542171`）、`dist\installer\MediaLibrary-Setup-1.10.0.exe`（78.6 MB，SHA-256 `97D73EA4CE5ACA8FF2B82E18A8E3B59D6D148EA58053BBF13CAA2D7E037E1ECF`）；旧 1.9.0 dist 已删；构建日志 `.local\verification\stage26_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v1100` 自检 exit 0、GUI 正常启动关闭；`.local\install-verify-v1100` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage26_install_verify_variant.log`）。验证时真实安装注册表仍为 `Media Library 1.3.0 @ C:\MediaLibrary`（未触碰）。
- **未验证 / 限制**：播放器音轨 / 字幕下拉和 A-B 循环 UI 仅 FakeEngine 单元测试（真实 mpv 只 smoke test speed / ab-loop 属性，未在真实视频上点验字幕切换与 A-B 画面）；`--self-check` 在便携包 / 安装验证中实测，未在真实安装上运行；Step 5 可选生态项未启动。

## v1.11.0 实测摘要（2026-12-16，Endfield 工业机能风 UI 重构）

- **版本 / 测试**：**1.11.0**（minor）；schema 仍 v11、settings schema 3。完整 **182 passed**（新增 `tests/test_endfield_theme.py` 3 项：色板 token、card palette / QSS override、Saira 字体 + OFL 打包检查），Ruff 通过（116 文件）。
- **设计重构**：新增 `ui/endfield.py` 两套 Endfield 风格 token + `endfield_override` / `endfield_card_palette`；`theme.py` 的 `style_for` 在 app/lab/player/metadata 后追加 override，`card_palette` 改用新色板，`apply_app_style` 注册打包 Saira；`branding.py` 品牌标改黄底墨色播放符号；主窗口三色条、`//` 眉标、深色命令栏侧栏 + 黄色当前导航、黄块页面标题、直角细线按钮 / 输入框 / 面板；`LibraryCardDelegate` 直角卡片 + `No.001 / 分类` 元数据 + 无渐变封面占位 + 黄底选中；详情占位封面直角灰块；设置 / 指南 / 元数据 / 标签 / 移动 / 书签 / 根目录对话框 override；播放器追加 Endfield 深色终端覆盖；设置文案去掉 Steam 字样。
- **字体**：`src/media_library/assets/fonts/Saira.ttf`（483,700 字节）与 `Saira-OFL.txt` 来自 `hhikr/endfield-ui-skill` 开源字体；加入 pyproject package-data 与 PyInstaller spec；dist 与 portable 包内 `_internal/media_library/assets/fonts/Saira.ttf` 存在；`docs/THIRD_PARTY.md` 加 UI 字体许可说明。未使用任何游戏官方素材或 YHMX 的图片 / 模型 / 标志；只参考设计语言（YHMX 代码 MIT、视觉素材 CC BY-NC 未复制）。
- **预览**：默认浅色 / 黑暗主窗口、浅色设置 / 指南均已离屏渲染检查；`docs/screenshots/{default-light,dark,settings,guide}.png` 更新；`.local/verification/stage15_default_preview.png`、`stage15_dark_preview.png`、`stage27_settings_light.png`、`stage27_guide_light.png` 为最新截图。
- **产物**：`dist\MediaLibrary-1.11.0-portable.zip`（106.7 MB，SHA-256 `1E7BFA9F1678B47BDE9BB76F1F117732C39ED8E8C113AB6FFA3E85802B6D9CBF`）、`dist\installer\MediaLibrary-Setup-1.11.0.exe`（78.6 MB，SHA-256 `577F2F6450E4ABEB93D4F669E5B9579B60A864B46E6554406928DF9F9396BB3B`）；旧 1.10.0 dist 已删；构建日志 `.local\verification\stage28_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v1110` 自检 exit 0（version 1.11.0、schema 11、ok；`_internal/media_library/assets/fonts/Saira.ttf` 483,700 字节）、GUI 正常启动关闭；`.local\install-verify-v1110` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage28_install_verify_variant.log`）。验证时真实安装注册表为 `Media Library 1.10.0 @ C:\MediaLibrary`（用户自行升级，未触碰）。
- **限制 / 未验证**：Endfield 化为主要表面与对话框 override，个别极深弹窗 / Qt 原生提示仍可能保留旧基础样式；未在真实安装 / 真实显示器上点验字体渲染、DPI 缩放与全部对话流程。Qt QSS 不支持 CSS 多边形切角，按钮采用直角块 + 黄强调而不是物理切角；已保留实用性布局，未加装饰动画。

## v1.12.0 实测摘要（2026-12-16，QSS → QPainter 自绘控件）

- **版本 / 测试**：**1.12.0**（minor）；schema 仍 v11、settings schema 3。完整 **183 passed**（新增 `test_chamfer_button_paints_transparent_cut_corner`：离屏渲染确认切角透明、主体非空），Ruff check / format 通过（117 文件）。
- **自绘控件**：新增 `ui/endfield_widgets.py`：`ChamferButton`（`QPushButton` 子类，主窗口 / 设置 / 指南按钮别名替换；自绘导航编号 + 黄底选中 + chevron、主按钮墨底纸字 → hover 黄底、次按钮灰块 → hover 黄、主题选择块、右下切角、焦点虚线、禁用态）、`CommandRail`（侧栏深色命令栏 + 底部斜线纹）、`TechBackdrop`（纸面 + 右上开放等高线 + 左下斜线块）、`CornerPanel`（详情面板 / 设置卡片右下切角、详情顶部 5px 墨线页签）。`LibraryCardDelegate` 卡片右下切角。`SettingsDialog` 卡片换 `CornerPanel`，主题切换刷新子控件；`GuideDialog` 按钮换 `ChamferButton`。`endfield_tokens()` 默认按当前 active_theme 解析（修复 dark 主题切角 / 背景误用浅色 token）。
- **QSS 仍保留**：输入框、下拉框、列表、滚动条、播放器、元数据 / 标签 / 书签等复杂弹窗与旧控件继续以 QSS 为兼容基础；主窗口 / 设置 / 指南按钮、导航、背景、卡片、详情与设置面板由 QPainter 控制。
- **预览**：默认浅色 / 黑暗主窗口、浅色设置 / 指南重新渲染；`docs/screenshots/{default-light,dark,settings,guide}.png` 更新；`.local/verification/stage15_default_preview.png`、`stage15_dark_preview.png`、`stage27_settings_light.png`、`stage27_guide_light.png`。
- **产物**：`dist\MediaLibrary-1.12.0-portable.zip`（106.7 MB，SHA-256 `DF31B9E9BFF8FB6225748379B60409385258ECDF5C1CE3FD3414576ADEE86DC3`）、`dist\installer\MediaLibrary-Setup-1.12.0.exe`（78.6 MB，SHA-256 `F20EA86619F961A6E417ADA25FD636BE5E6641F1A6B768191201266DCBEA2835`）；旧 1.11.0 dist 已删；构建日志 `.local\verification\stage29_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v1120` 自检 exit 0（version 1.12.0、schema 11、ok）、GUI 正常启动关闭；`.local\install-verify-v1120` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage29_install_verify_variant.log`）。验证时真实安装注册表仍为 `Media Library 1.10.0 @ C:\MediaLibrary`（未触碰）。
- **限制 / 未验证**：自绘测试仅覆盖按钮切角与 theme token 静态断言；无真实显示器上的 DPI 缩放 / 点击 hover 截图；设置 / 指南部分按钮用自绘、其余弹窗（元数据、标签、书签、根目录等）仍保留 QSS 旧样式，视觉统一是渐进过程。无新增动效（本轮仅静态切角与 hover 状态）。

## v1.13.0 实测摘要（2026-12-16，全量去 QSS + 多来源元数据）

- **版本 / 测试**：**1.13.0**（minor）；schema 仍 v11、settings schema 3。完整 **193 passed**（新增 `tests/test_online_metadata.py` 9 项与源码无 QSS 测试），Ruff check / format 通过（122 文件）。
- **全量去 QSS**：`theme.py` / `endfield.py` 删除所有 QSS 字符串和 `style_for`；`playback/lab.py` 也移除 `LAB_STYLE`；源码无 `setStyleSheet`。新增 `ui/endfield_style.py`（`EndfieldStyle(QProxyStyle)`：按钮 / 复选框 / 输入 / 列表项 / 滚动条 / 滑块 / 下拉框 / ToolButton / 进度条 + `endfield_palette`）和 `ui/endfield_polish.py`（程序化字体 / 语义色 / palette / 滚动区底色）；`endfield_widgets.py` 新增 `AccentTitle`、`BadgeLabel`、`CoverLabel`、`RailNote`、`ThemedFrame`、`VideoSurface`。所有 UI 文件的 QPushButton 均使用 `ChamferButton`（`player_dialog.py` 用 `ThemedFrame`，强制深色 `endfieldTheme`）；`LanguageComboBox` 删除手绘双箭头。
- **预览检查**：主窗口（浅 / 深）、设置（浅 / 深）、指南（浅 / 深）、元数据 / 标签 / 书签 / 根目录 / 标签管理弹窗、播放器均离屏渲染检查；修复切主题 rail 标签色、对话框按钮截断、双箭头、播放器 theme 等。`docs/screenshots/{default-light,dark,settings,guide,metadata,player}.png` 更新。
- **多来源元数据**：新增 `metadata/online_sources.py`：`SteamProvider`（`storesearch` + `appdetails`，名称匹配 / HTML 清洗）、`BangumiProvider`（搜索 + v0 subject 详情 / infobox）、`VndbProvider`（Kana v2 POST）、`TmdbProvider`（环境变量 key / bearer 可选）；`online_registry()` 接入 app；`MetadataQuery.language`、`MetadataMatcher.search(provider_ids, strict)`。元数据对话框来源下拉（DLsite 识别本地 / Steam / Bangumi / VNDB / 全部在线 / TMDB 可选）＋ 后台线程查询＋状态提示；所有候选仍必须手动确认才绑定，手动字段优先。限速 0.8–0.9 秒、12 秒超时、900 秒内存缓存、动态代理；不登录、不读本地 Steam 库、不自动批量。
- **实测**：真实 VNDB 搜索返回 4 个候选（Everlasting Summer）；真实 Steam / Bangumi 从本机请求超时（网络环境，外部可达性未验证）；其余自动化测试使用 Fake HTTP。`docs/METADATA_SOURCES.md` 记录同类 GitHub 刮削调研。
- **产物**：`dist\MediaLibrary-1.13.0-portable.zip`（106.7 MB，SHA-256 `1BDF9A87CF542B143FD26C5BDEC5B0C4C1D3E59C2A4FCD37E2B02E8702EFE6B0`）、`dist\installer\MediaLibrary-Setup-1.13.0.exe`（78.6 MB，SHA-256 `257EBF4165DA58A422D48A21134E6D26A9C13453869551083C395F06EDBF7DEC`）；旧 1.12.0 dist 已删；构建日志 `.local\verification\stage31_build.log`。
- **便携 / 安装验收**：`.local\packaging-verify\portable-v1130` 自检 exit 0（version 1.13.0、schema 11、ok）、GUI 正常启动关闭；`.local\install-verify-v1130` 隔离身份安装→自检→重装→卸载 PASS（`.local\verification\stage31_install_verify_variant.log`）。验证时真实安装注册表仍为 `Media Library 1.10.0 @ C:\MediaLibrary`（未触碰）。
- **限制 / 未验证**：UI 未在真实显示器上做 DPI 缩放 / hover / 键盘焦点全流程点验，只有离屏截图与单元测试；TMDB 未用真实 key 实测；Steam / Bangumi 在本机网络超时；多来源搜索缓存为进程内（重启清空），未写入 DLsite 的持久化缓存；未实现本地 Steam 库导入 / 评论 / SteamGridDB；IGDB 保持未配置占位。发布仍待用户授权。


## v1.14.0 实测摘要（2026-12-16，猫娘 Logo + 元数据工作流 + 搜索筛选 + 标签层级/评分）

- **版本 / 测试**：**1.14.0**（minor）；数据库 schema **v12**、settings schema **v4**。**219 passed**；Ruff check / format 通过。
- **图标**：`src/media_library/assets/branding/catgirl_icon_rounded_dark.ico` 通过 PyInstaller `icon=` 嵌入 `MediaLibrary.exe`，并以 `SetupIconFile` 嵌入安装器；`catgirl_icon_transparent.png`（48×48 左上角）与 ICO 均作为 datas 打入应用。提取构建后的 exe 与安装器图标核对为猫娘图。素材署名见 `assets/branding/README.md` 与 `docs/THIRD_PARTY.md`（提供者：迅猛攀登 / RapidClimb；Google Gemini 生成）。
- **安装器**：`[Tasks]` 的 `desktopicon` 移除 `unchecked`，默认勾选；`.iss` 保留 UTF-8 BOM。为不污染真实桌面，隔离验证用的临时身份变体在 `.local/verify-variant/variant.iss` 中单独禁用 desktopicon，仓库内 `.iss` 仍为默认勾选。
- **构建产物**：`dist\MediaLibrary-1.14.0-portable.zip`（113,718,159 B，SHA-256 `1D3BF74BD172537F935E576CC038F9BBB026F5FF5E2F6FCDA230D7F122A0E3E4`）、`dist\installer\MediaLibrary-Setup-1.14.0.exe`（84,398,304 B，SHA-256 `8A949D1FB3213426DD009475B521BE9A0FB80BEFD23B7026FB389686D3C9E44A`）；旧 1.13.0 dist 已删；构建日志 `.local\verification\v114_build.log`。
- **便携验收**：解压到 `.local\packaging-verify\portable-v1140`；`app\MediaLibrary.exe --self-check` exit 0（version 1.14.0、schema 12、settings schema 4、ok=true、libmpv_loaded=true、home 指向便携根）；offscreen GUI smoke 启动后进程存活并 responding=True，日志正常初始化并扫描 5 个默认目录。日志 `.local\verification\v114_portable_selfcheck.log`、`v114_portable_gui_smoke.log`。
- **隔离安装验收**：`.local\verify-variant\MediaLibrary-Setup-1.14.0.exe`（临时 AppId 与显示名 MediaLibraryVerify）对 `.local\install-verify-v1140` 完成静默 安装→自检→升级（保留 data/视频 sentinel、移除旧 app 残留）→卸载（删除 exe、保留数据与分类目录）**PASS**；日志 `.local\verification\v114_install_verify_variant.log`。仓库内 `verify_install.ps1` 的真实安装保护未改动，仅使用 `.local\verify-variant\verify_variant.ps1` 副本进行变体验证。验证时只读检查到用户真实安装为 `Media Library 1.13.0 @ C:\MediaLibrary`，未触碰。
- **未验证 / 限制**：真实用户升级安装与桌面快捷方式实际观感由用户完成；无代码签名；未在真实显示器做全量键盘/DPI 点验（离屏 125% 截图与单测已做）。GitHub 推送 / tag 见交接文档。


## v1.14.1 实测摘要（2026-12-16，空状态换行修复）

- **版本 / 测试**：**1.14.1**（patch）；数据库 schema v12、settings schema v4 不变。**220 passed**；Ruff check / format 通过。新增 `tests/test_empty_state_layout.py`（空书签 / 空图片目录 / 长路径 / 放大窗口后的宽高）。
- **修复**：`MainWindow._fit_empty_state_text()`（按 `_empty_state` 可用宽度给 `_empty_description`（上限 580）、`_empty_roots`（上限 600）设置明确宽度并 adjustSize；在 `_update_empty_state()`、切换到空状态后以及 `resizeEvent` 调用）。修复 `AlignHCenter` 布局项不按 heightForWidth 分配高度、导致说明和目录路径只显示前一两行/被右侧截断。
- **产物**：`dist\MediaLibrary-1.14.1-portable.zip`（113,717,247 B，SHA-256 `8223D931F89F67537A647262624B808FB1DFBB8AF0ACAF6B748A4BDF9EA33C49`）、`dist\installer\MediaLibrary-Setup-1.14.1.exe`（84,396,029 B，SHA-256 `9B82764C77C41E8ABFD8455FBBB19966781B734560F5E957C07DA60CE0AB0CF3`）；旧 1.14.0 dist 已删；构建日志 `.local\verification\v1141_build.log`。
- **便携验收**：`.local\packaging-verify\portable-v1141`；`--self-check` exit 0（1.14.1 / schema 12 / settings 4 / ok=true / libmpv=true）；offscreen GUI smoke alive + responding=True；日志 `.local\verification\v1141_portable_selfcheck.log`、`v1141_portable_gui_smoke.log`。
- **隔离安装验收**：临时身份变体（`.local\verify-variant\MediaLibrary-Setup-1.14.1.exe`，仅 `.local\verify-variant\variant.iss`）在 `.local\install-verify-v1141` 安装→自检→升级→卸载 **PASS**；日志 `.local\verification\v1141_install_verify_variant.log`。仓库 `verify_install.ps1` 与真实安装未改动/未触碰。


## v1.15.0 实测摘要（2026-12-16，在线元数据来源设置 + 公开准备审计）

- **版本 / 测试**：**1.15.0**（minor）；数据库 schema **v12** 不变，设置 schema **v4 → v5**（新增 `online_metadata_sources`、`tmdb_api_key`；旧 v3/v4 配置自动默认启用四来源、无 Key）。**226 passed**；Ruff check / format 通过；`pip check` 无冲突；`compileall` 通过。
- **新功能**：设置页新增「在线元数据来源」卡片：Steam / Bangumi / VNDB / TMDB 四个开关，TMDB API Key / Read Access Token 密码输入（可切换显示），保存后立即生效。被停用的来源不出现在单条 / 批量来源下拉，也不参与「全部在线来源」；显式指定也被忽略。`OnlineMetadataProvider.source_enabled` 动态读取设置，`ProviderStatus.enabled/state=disabled`；TMDB v4 Token 走 Bearer 头、v3 Key 走查询参数；环境变量优先于设置页密钥；`normalize_api_key` / `normalize_online_metadata_sources` 校验并截断（≤512、无空白控制字符）。
- **安全修复**：在线 provider 传输异常不再把 URL / 原始异常文本带入错误字符串（避免 TMDB v3 `api_key` 进入日志/界面；`from None` 避免异常链回显）；在线候选缓存与导出不含凭据；API Key 仅保存在本机 `data/config.json`（明文，已在 UI 与文档明确说明，环境变量可覆盖）。
- **公开准备修复**：补齐 `pyproject` package-data `assets/branding/*`（wheel 验证包含 branding / fonts / locales）与 `[project.urls]`；移除 UI About、README、CONTRIBUTING 的“私有测试版/未公开”文案；更新 guide（在线来源设置、批量入口）；新增 `SECURITY.md`；更新 issue 模板；将 README 顶部加入“当前功能概览（v1.15.0）”并修正阶段 3/6/7 过时描述；清理文档当前树中的本地绝对路径与 Windows 用户名；新增 [PUBLIC_RELEASE_AUDIT.md](PUBLIC_RELEASE_AUDIT.md)。
- **公开审计（详见审计报告）**：重写前的历史与当前树扫描未发现 GitHub PAT / AWS / OpenAI / Google / JWT / 私钥 / 字面量 API Key 等泄漏；无 `.env`、`config.json`、DB、日志、`.local`、`dist` 进入历史；提交作者仅 GitHub noreply 身份；最大历史 blob 为 1.23 MB PNG（全部 806 个 blob 已核对，无 >1.5 MB）。`ruff --select S` 的 21 条均人工复核为固定 SQL 标识符 / 占位符 / 常量 URL / 测试子进程（无可利用的用户输入拼接）。**2026-12-16 用户批准并完成历史重写脱敏**：全部提交中移除 `docs/HANDOFF*.md`，用 `git filter-repo --replace-text` 把本地开发者路径 / 安装盘路径 / Windows 用户名与旧“私有仓库 / 发布红线”措辞替换为通用内容；所有 tags 与 main 已随重写更新并强推，重写后全历史扫描无这些敏感项（详见 [PUBLIC_RELEASE_AUDIT.md](PUBLIC_RELEASE_AUDIT.md)）。
- **干净检出测试**：用当前文件导出到不含 `.local/`、`.venv/`、`dist/` 的目录，以 `PYTHONPATH=src` 跑全量测试：**219 passed, 7 skipped**（7 项因缺少本地 libmpv 跳过；完整开发环境 **226 passed**）。
- **产物**：`dist\MediaLibrary-1.15.0-portable.zip`（113,729,505 B，SHA-256 `88BD961B67F7DBF2EF23A08E01B77DA3CC81B7E9B321CB45975FFA46E211FA74`）、`dist\installer\MediaLibrary-Setup-1.15.0.exe`（84,403,300 B，SHA-256 `83F86B1A8175B1521DF611C1AC66246CF8DD992DE55A52BC5AB0743A9848D0EA`）；旧 1.14.1 dist 已删；构建日志 `.local\verification\v115_build.log`。
- **便携验收**：`.local\packaging-verify\portable-v1150`；`--self-check` exit 0（version 1.15.0 / schema 12 / settings 5 / ok=true / libmpv_loaded=true）；offscreen GUI smoke alive=True responding=True；`app\THIRD_PARTY.md` 已含 v1.15.0 核对段；`_internal/media_library/assets/branding` 含 ico/png/README。日志 `.local\verification\v1150_portable_selfcheck.log`、`v1150_portable_gui_smoke.log`。
- **隔离安装验收**：临时身份变体 `.local\verify-variant\MediaLibrary-Setup-1.15.0.exe` 在 `.local\install-verify-v1150` 完成安装→自检→升级→卸载 **PASS**（仓库 `verify_install.ps1` 与真实安装未改/未触碰）；日志 `.local\verification\v1150_install_verify_variant.log`。
- **公开前仍需用户处理 / 非代码阻塞**：① `.github` 仓库设置（公开后）建议开启 Secret scanning + Push protection、Dependabot、Private vulnerability reporting、分支保护并核对 License 识别；② GitHub Actions 尚未在远端实际观察到运行（GitHub 仓库未验证）；③ 代码签名 / 自动更新未实现；④ 分发二进制前请按 `THIRD_PARTY.md` 复核 libmpv (LGPL) 与 PySide6 等第三方许可，必要时提供源码 / 许可文本；⑤ 强推后 GitHub 旧提交对象 / 缓存的最终清除时间由 GitHub 决定，如需最强保证请考虑公开前删除重建仓库或联系 GitHub 支持。


## v1.15.1 实测摘要（2026-12-16，下拉弹窗与快捷方式图标修复）

- **版本 / 测试**：**1.15.1**（patch）；数据库 schema **v12**、settings schema **v5** 不变。**227 passed**（新增 `test_menu_and_combo_popup_items_use_base_style_size`：CT_MenuItem 与真实 QComboBox 弹出列表项高度；更新安装器测试断言显式快捷方式 ICO）；Ruff check / format 通过。
- **下拉弹窗修复**：`ui/endfield_style.py::EndfieldStyle.sizeFromContents` 从未处理内容类型直接返回调用方占位 QSize（QComboBox 弹窗 / QMenu 走 `CT_MenuItem`，调用方传入 640×480）→ 每个弹窗选项 640×480，导致排序、设置 → 界面语言等下拉无法正常选择。现在 else 分支委托 `self.baseStyle().sizeFromContents(contents_type, option, size, widget)`；QComboBox popup 行高恢复为 29px（原 480px），键盘 Down/Return 可选择。
- **桌面快捷方式图标**：`packaging/MediaLibrary.iss` `[Files]` 新增强制安装 `..\src\media_library\assets\branding\catgirl_icon_rounded_dark.ico` → `{app}\MediaLibrary.ico`；`[Icons]` 开始菜单 / 桌面两条捷径均显式 `IconFilename: "{app}\MediaLibrary.ico"; IconIndex: 0`。用临时身份变体验证：开始菜单快捷方式 `IconLocation` 为 `<test root>\MediaLibrary.ico,0`，`ExtractAssociatedIcon` 提取图标为猫娘（32×32）；测试后卸载并清理。实际桌面图标待用户安装后查看（可能需刷新 Explorer 图标缓存）。
- **产物**：`dist\MediaLibrary-1.15.1-portable.zip`（113,728,572 B，SHA-256 `D08EFDDDD219F901070675B54C8BB4B7CB3EF7517B69A092C14E119A9EAF772E`）、`dist\installer\MediaLibrary-Setup-1.15.1.exe`（84,525,926 B，SHA-256 `6DFE6F79B47AB5BE4037E450980A7850B43BD6EDD620733F81086C09EA4E3724`）；旧 1.15.0 dist 已删；构建日志 `.local\verification\v1151_build.log`。
- **便携验收**：`.local\packaging-verify\portable-v1151` `--self-check` exit 0（1.15.1 / schema 12 / settings 5 / ok=true / libmpv_loaded=true）；offscreen GUI smoke alive=True responding=True；日志 `.local\verification\v1151_portable_selfcheck.log`、`v1151_portable_gui_smoke.log`。
- **隔离安装验收**：临时身份变体 `.local\verify-variant\MediaLibrary-Setup-1.15.1.exe` 在 `.local\install-verify-v1151` 安装→自检→升级→卸载 **PASS**；日志 `.local\verification\v1151_install_verify_variant.log`。快捷方式验证另用 `.local\verify-shortcut` 变体把快捷方式重定向到测试安装根（不写真实桌面），确认 IconLocation 指向 `MediaLibrary.ico`；仓库 `verify_install.ps1`、真实安装与真实桌面未触碰。

## v1.15.2 实测摘要（2026-12-16，全仓精简、健壮性修复与发布准备）

- **版本 / 测试**：**1.15.2**（patch）；数据库 schema **v12**、settings schema **v5** 不变。**233 passed**；`python -m pytest -q -W error` 同样 **233 passed**（无 `ResourceWarning`）；Ruff check / format、`compileall`、`git diff --check` 通过。新增回归覆盖元数据 partial 警告、图片查看器中文路径省略、畸形过滤值、备份父目录、缩略图 / 书签图标 `DecompressionBombError`、DLsite 数字时间戳、封面限流停队列、批量对话框运行中锁、标签别名事务回滚、书签临时图标清理。
- **精简与修复**：清理无引用符号 / 只写属性；新增 `json_store.write_json_atomic()` 合并 3 处原子 JSON 写入；合并元数据匹配器、标签子树、设置页网络校验的重复实现；修复 `LibraryFilterState.from_dict` 遇 unhashable `tag_match` 的 TypeError、`BackupService.backup_database(destination=...)` 未建父目录、缩略图 / 书签图标未捕获 `DecompressionBombError`、DLsite 数字时间戳分支不可达、封面 403/429 被 `_apply_work` 吞掉、批量元数据对话框运行中仍可绑定 / 重查、标签别名非事务写入、书签取消后遗留临时图标；测试 sqlite 连接改用 `contextlib.closing`。
- **产物**：`dist\MediaLibrary-1.15.2-portable.zip`（113,728,980 B，SHA-256 `6A8C928216C70DE3F00D9671A3F2140744747E78E0E057512EB88A230AC5CECF`）、`dist\installer\MediaLibrary-Setup-1.15.2.exe`（84,523,758 B，SHA-256 `B6119090D9E43F121656D579D62CDCDD00B3C4C9A882F5B82AD080FA086EDFC7`）；旧 1.15.1 dist 已删；构建日志 `.local\verification\v1152_build.log`。
- **便携验收**：`.local\packaging-verify\portable-v1152` 解压后 `app\MediaLibrary.exe --self-check` exit 0（version 1.15.2 / schema 12 / settings 5 / ok=true / frozen=true / libmpv_loaded=true / translations_complete=true）；offscreen GUI smoke `alive=True responding=True`，日志 `Application initialized` 版本 1.15.2、5 roots / 0 errors；临时图标、locales、branding 与 `THIRD_PARTY.md` 均在包内。日志 `.local\verification\v1152_portable_selfcheck.log`、`v1152_portable_gui_smoke.log`。
- **隔离安装验收**：临时身份变体 `.local\verify-variant\MediaLibrary-Setup-1.15.2.exe` 在 `.local\install-verify-v1152` 完成安装→自检→升级（app 替换、data / 视频 sentinel 保留）→卸载（exe 删除、数据与分类目录保留）**PASS**；日志 `.local\verification\v1152_install_verify_variant.log`。仓库 `packaging\verify_install.ps1` 与真实安装未改动 / 未触碰。
- **快捷方式验收**：临时身份变体 `.local\verify-shortcut\MediaLibrary-Setup-1.15.2.exe`（桌面快捷方式重定向到测试根，不写真实桌面）安装后 `MediaLibrary.ico` 为 115,762 B，快捷方式 `IconLocation` = `<test root>\MediaLibrary.ico,0`，Target 指向测试安装的 exe；卸载后 exe / ICO / 快捷方式均移除。日志 `.local\verification\v1152_shortcut_verify.log`。

## v1.15.3 实测摘要（2026-12-16，Pillow 13.0.0 依赖安全更新）

- **版本 / 依赖**：**1.15.3**（patch）；`pyproject.toml` 的 Pillow 固定版本由 `12.3.0` 升到 `13.0.0`，`__version__` 同步为 1.15.3；数据库 schema v12、settings schema v5 不变。GitHub Dependabot 对 1.15.2 的默认分支曾有 43 条 Pillow 告警（5 critical / 24 high / 14 medium），全部标记在 13.0.0 修复。
- **测试**：在 Pillow 13.0.0 下 `python -m pytest -q -W error` → **233 passed**；Ruff check / format、compileall 通过。v1.15.3 构建 / 验证时优先使用本次新产物；旧 1.15.2 资产仅作为历史保留在 GitHub Release，不建议使用。
- **产物**：`dist\MediaLibrary-1.15.3-portable.zip`（117,800,973 B，SHA-256 `BC8ABECD453CE0E5D97BACAB3CF37F0FA765C326EAEDF246688D2CE682F76EB0`）、`dist\installer\MediaLibrary-Setup-1.15.3.exe`（86,147,438 B，SHA-256 `F66D628DBEB477385092586BCA1E92920224C20955AA90D1375C55BC0AB8A0DA`）；旧 1.15.2 dist 已删；构建日志 `.local\verification\v1153_build.log`。
- **便携验收**：`.local\packaging-verify\portable-v1153` 解压后 `app\MediaLibrary.exe --self-check` exit 0（version 1.15.3 / frozen=true / schema 12 / settings 5 / ok=true / libmpv_loaded=true / translations_complete=true）；offscreen GUI smoke alive=True responding=True，日志初始化 1.15.3、5 roots、0 errors；日志 `.local\verification\v1153_portable_selfcheck.log`、`v1153_portable_gui_smoke.log`。
- **隔离安装 / 快捷方式**：临时身份变体 `.local\verify-variant\MediaLibrary-Setup-1.15.3.exe` 在 `.local\install-verify-v1153` 安装→自检→升级→卸载 PASS（`.local\verification\v1153_install_verify_variant.log`）；快捷方式变体 `.local\verify-shortcut\MediaLibrary-Setup-1.15.3.exe` 重定向桌面链接，验证 `IconLocation=<test root>\MediaLibrary.ico,0`、ICO 115,762 B、卸载移除（`.local\verification\v1153_shortcut_verify.log`）。仓库 `verify_install.ps1` 的安全守卫未改；真实安装 / 真实桌面 / 真实媒体未触碰。

## v1.16.0 实测摘要（2026-12-17，稳定性与发布工程）

- **版本 / schema**：**1.16.0**（minor）；`__version__` 为唯一版本来源，`pyproject.toml` 改为动态版本；数据库 schema **v12** 不变，设置 schema **v5 → v6**（TMDB 凭据移出 `config.json`）。版本、CHANGELOG 小节、`docs/releases/v1.16.0.md` 由 `tests/test_version.py` 与 `scripts/check_release.py` 校验。
- **变更**：新增脱敏诊断包导出（`src/media_library/diagnostics.py` + 设置页预览 / 导出）；TMDB 凭据改存 Windows 凭据管理器（`src/media_library/credentials.py`，旧明文自动迁移）；设置页 DLsite / 在线候选缓存统计与清除的数据库异常改为本地化提示并禁用按钮；CI 改为 Windows Python 3.12 + 3.13 矩阵并加 `-W error`；新增 `scripts/release.ps1` 与 [CODE_SIGNING.md](CODE_SIGNING.md)（未签名，仅评估）。
- **测试与静态检查（本地）**：Python 3.14.6（项目 `.venv`）下 `python -m pytest -q -p no:cacheprovider -W error` → **255 passed**；Ruff check、`ruff format --check`（149 files）、`compileall`、`git diff --check` 通过。GitHub Actions 的 Python 3.12 / 3.13 矩阵已在 release commit `6af0bb0` 通过：branch main 的 run `50009027917`，tag 的 run `50009347654`（本地无 3.12 / 3.13 解释器）。本地无真实 TMDB key 外部网络验证；凭据的 Windows API 读写用随机临时 target 做过一次真实凭据管理器往返验证并已删除。
- **产物与校验**：GitHub Release `v1.16.0`（id `486047448`，2026-12-17T08:33:18Z 发布）的三个资产为 `MediaLibrary-Setup-1.16.0.exe`（**86,163,418 B**，SHA-256 `7a88e7d13ef1408fe93800e19ccb9a5b0b8c1b67bb8ac94957834e48ff3403a4`）、`MediaLibrary-1.16.0-portable.zip`（**117,821,054 B**，SHA-256 `2d3cf88b821716ce2b7e2eb51697e8fe369ccc0f2845f120cfa369710a61adbf`）与 `SHA256SUMS.txt`（两行 basename 校验和）。发布脚本在 `-Publish` 中重新构建并回读自检 `dist\SHA256SUMS.txt`，上传后校验了资产名称 / 大小 / GitHub digest；本地 `dist\` 中的哈希与上述一致。PyInstaller / Inno Setup 的本地重新构建会改变哈希（时间戳等），所以核对已发布资产请以 Release 的 `SHA256SUMS.txt` 为准。本地候选构建的验收日志在 `.local\verification\v1160_*`（不提交）；旧的 1.15.3 本地产物仍留在 `dist\`，未删除。
- **便携验收**：`.local\packaging-verify\portable-v1160` 解压后 `app\MediaLibrary.exe --self-check` 生成报告：app_version `1.16.0`、frozen `true`、ok `true`、schema `12`、settings_schema `6`、libmpv_loaded `true`、translations_complete `true`、translation_key_count `751`（`.local\verification\v1160_portable_selfcheck.log`）。`.local\packaging-verify\portable-v1160-gui` 离屏 GUI smoke：进程存活且 Responding=`True`，日志 `Media Library 1.16.0 initialized | schema=v12`、5 roots、0 entries、0 errors；离屏窗口无原生主窗口可正常 CloseMainWindow，验证后强制结束进程（`.local\verification\v1160_portable_gui_smoke.log`）。
- **隔离安装 / 升级 / 卸载**：临时身份变体 `.local\verify-variant\MediaLibrary-Setup-1.16.0.exe`（编译日志 `.local\verification\v1160_installer_variant_compile.log`）在 `.local\install-verify-v1160` 完成安装 → 自检（`1.16.0`、`ok=True`、`settings_schema=6`）→ 重装 / 升级（保留 data 与分类 sentinel）→ 静默卸载（保留用户数据与分类目录）PASS（`.local\verification\v1160_install_verify_variant.log`）。安装器 / 快捷方式定义未改动，本轮未重复 v1.15.3 的快捷方式专项变体；真实安装目录 / 真实媒体 / 真实桌面快捷方式未触碰。
- **发布状态**：已发布。release commit `6af0bb0`，annotated tag `v1.16.0`，GitHub Release <https://github.com/RapidClimb/media-library/releases/tag/v1.16.0>；CI 与校验和以 GitHub 为准。

## v1.16.5 发布摘要（2026-12-18，已发布）

- **版本 / schema**：**1.16.5**；`src/media_library/__init__.py` 的 `__version__` 为唯一版本来源，`pyproject.toml` 保持动态版本。数据库 schema **v12 → v18**（迁移 v13 `maintenance_fingerprints_scan_rules`、v14 `virtual_collections`、v15 `playback_completion`、v16 `reading_positions`、v17 `game_actions`、v18 `fingerprint_freshness`；启动时先在 `data/backups/` 自动创建并校验 `library-pre-migration-v<旧>-to-v<新>-<时间>.db` 快照再迁移，备份失败则中止启动且不迁移；已有数据保留）；设置 schema **v6 → v8**（v7：`auto_build_fingerprints` 默认 `true`，旧配置缺省开启；v8：`online_metadata_sources` 末尾加入 `dlsite`，旧 schema<8 自动补上、默认开启）。版本、CHANGELOG 小节、`docs/releases/v1.16.5.md` 由 `tests/test_version.py` 与 `scripts/check_release.py` 校验。
- **变更**：新增馆藏体检（根状态 / 根重定位、`file-v1` / `tree-v1` 指纹扫描后自动后台建立 / 更新、按大小 / 修改时间快照判定过期、设置开关与状态行进度、缺失条目的同分类指纹候选归位 / 撤销）、迁移前自动备份、导入预览（只读分析，确认后添加 / 复用根并扫描）、虚拟合集与统计、继续观看 / 完播状态 / 完成度筛选、图片查看器增强、音频播放模式与 LRC 歌词、TXT / EPUB / CBZ（ZIP）阅读器与阅读位置、GameAction 多启动动作与 4 种跟踪方式；修复 `QMessageBox` 等标准按钮文字被截断为「…」；清理技术债（统一缺失判定、共享根目录解析、全仓 mypy 通过、抽出 `ToolDialog` 公共对话框基类）；UI P0/P1（archive 暖纸变体、保留品牌 logo、语义色/对比度修复、Saira 宽度轴与等宽数字、按钮擦入与卡片选中动效并尊重减少动态效果、焦点可见性与快捷键、播放器/根目录/标签管理杂色清理）与性能精简（token/font 缓存、封面 LRU、局部重绘）；P3 视觉（工具栏收紧为搜索 + 继续观看 + 工具菜单 + 扫描、1120×800 搜索框 112→516px、纸面混合字号读数带、3px 三色条、去装饰黄条、设置页五项目录/细线分区去卡片化、1120×680 最小高度与对话屏幕适配）；中文按钮字体修复（CJK 按钮标签用 regular 500，避免 13px 雅黑粗体笔画粘连）；P3 收尾（页眉标题列固定 288×82px 使读数带切分类/中英文不位移；设置在线来源新增 DLsite 开关——默认开启，取消只停在线取数并协作取消在途任务，不影响本地 RJ 编号识别；设置 schema 8）。详见 `docs/CHANGELOG.md` 与 `docs/releases/v1.16.5.md`。
- **测试与静态检查（本地，release commit 前）**：Python 3.14.6（项目 `.venv`）下 `pytest -q -W error -p no:cacheprovider` → **754 passed, 3 skipped**；`ruff check .` 与 `ruff format --check .` 通过（196 files）；`mypy --ignore-missing-imports src/media_library` → Success（96 source files）。
- **CI**：release commit `faab749f00b0b76d9243953fd5dd2089132e71a5` 的 Windows Python 3.12 / 3.13 矩阵均通过——`main` run `50269119783`（<https://github.com/RapidClimb/media-library/actions/runs/50269119783>）、tag `v1.16.5` run `50269128042`（<https://github.com/RapidClimb/media-library/actions/runs/50269128042>），两者 conclusion 均为 `success`。
- **正式产物与校验（GitHub Release）**：Release `v1.16.5`（id `487682635`，2026-12-18T09:51:38Z 发布，非 draft / 非 prerelease）：<https://github.com/RapidClimb/media-library/releases/tag/v1.16.5>
  - `MediaLibrary-Setup-1.16.5.exe` — **86,460,904 B** — SHA-256 `ada8bc4eeb705f1cf873b61bd747f63ff96ca084a397c12f55e6f14981c6df77`
  - `MediaLibrary-1.16.5-portable.zip` — **118,116,075 B** — SHA-256 `e5e0e7f4e27156ece87a49ee185bb01d197f1ff8bedca9cf8a968b4324916c28`
  - `SHA256SUMS.txt` — 195 B — GitHub digest `sha256:d4fe106f0891ccbe303945fe61ac9bdc638616ac293c788c8bf3a4d32dddfd54`（两行 basename 校验和）
  - `scripts/release.ps1 -Publish` 从干净工作树（release commit + annotated tag `v1.16.5`）重新运行 Ruff / pytest、PyInstaller、Inno Setup，生成并回读自检 `dist/SHA256SUMS.txt`，以 draft → 上传 → publish 流程发布，并回查资产名称 / 大小 / GitHub digest 一致；本地 `dist/` 与 Release 三个资产哈希一致。上次 `-AllowDirty` 本地候选构建（旧哈希 `5ed801…` / `7d3464…`）只作历史测试用途，已被本次正式构建替换，不要使用旧测试包。
- **发布后便携验收**：官方 `MediaLibrary-1.16.5-portable.zip` 解压到 `.local/ui-work/release-verify-1165` 后 `app\MediaLibrary.exe --self-check` 退出码 0：`ok true`、`app_version 1.16.5`、`frozen true`、`schema 18`、`settings_schema 8`、`translations_complete true`、`translation_key_count 1104`、`libmpv_loaded true`（mpv 1.0.8）、`database_integrity_ok true`、`auto_build_fingerprints true`。离屏 GUI smoke（`QT_QPA_PLATFORM=offscreen`）：进程存活 8 秒；日志记录初始化 1.16.5 / schema v18、5 roots、0 entries、0 errors，扫描与指纹刷新完成（0 considered），随后按 PID 强制结束。验证后已删除该临时解压目录。本轮未做安装 / 升级 / 卸载专项与真实桌面人工验收。
- **发布状态**：**已发布**。release commit `faab749f00b0b76d9243953fd5dd2089132e71a5`，annotated tag `v1.16.5`（tag object `7275719aa8b044683bce2b54e4f1c8992405476c`），GitHub Release <https://github.com/RapidClimb/media-library/releases/tag/v1.16.5>（id `487682635`，2026-12-18T09:51:38Z 发布）；后续只有 `main` 上的文档/记录提交，tag 与 Release 资产不变。

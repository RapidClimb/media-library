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
- 安装程序默认目录为 `{localappdata}\Programs\MediaLibrary`（每用户，无需管理员），允许改到其他本机可写目录。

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

1. 读取 `media_library.__version__`（如 `1.0.0`），校验 libmpv。
2. 运行 PyInstaller：`packaging\media_library.spec` 采用 **onedir + windowed**（`console=False`），入口 `packaging\entry.py`，收集 `src\media_library\locales\*.json` 到 `_internal\media_library\locales`，`hiddenimports=['mpv']`，排除 pytest / ruff / imageio_ffmpeg 等开发工具。
3. 复制 libmpv 运行库与许可 / 来源文件到 `dist\MediaLibrary\libmpv\`，复制 `THIRD_PARTY.md`。
4. 生成便携 zip 到 `dist\MediaLibrary-<version>-portable.zip`（根下 `app\`、`README-PORTABLE.txt`）。
5. 调用 Inno Setup 编译 `packaging\MediaLibrary.iss`，输出 `dist\installer\MediaLibrary-Setup-<version>.exe`。

常用参数：`-SkipInstaller`（只做程序目录 / 便携包）、`-SkipPortable`、`-SkipLibmpvHashCheck`、`-InnoCompiler <path>`。

构建产物：

- `dist\MediaLibrary\MediaLibrary.exe` 等 — 可直接运行的 app 目录（`dist` 不是正式安装布局时根目录推导为 `dist`，请用便携 zip 或安装器验收）。
- `dist\MediaLibrary-<version>-portable.zip` — 解压后运行 `app\MediaLibrary.exe`，首次启动在 zip 根目录创建 `data\` 与分类目录。
- `dist\installer\MediaLibrary-Setup-<version>.exe` — Inno 安装器。

## 安装器行为（MediaLibrary.iss）

- `AppId` 固定，用于同一程序的升级 / 卸载关联；`PrivilegesRequired=lowest`，默认每用户安装；`DefaultDirName={localappdata}\Programs\MediaLibrary`，`UsePreviousAppDir=yes`。
- `[Files]` 只把 `dist\MediaLibrary\*` 安装到 `{app}\app`；`[InstallDelete]` 升级时只清空 / 替换 `{app}\app`（程序目录）。
- `[Dirs]` 创建 `data`、`待整理`、`游戏`、`番剧`、`视频`、`图片`、`音声`，均带 `uninsneveruninstall`；卸载不删除这些目录及其内容。`[UninstallDelete]` / `[UninstallRun]` 未使用。
- 快捷方式：开始菜单（卸载移除），可选桌面图标（默认不勾选）。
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

Windows 的 windowed EXE 不显示 stdout；结果写到当前 home 的 `data\self-check.json`，并用退出码 0 / 1 表示成功 / 失败。开发模式也可 `.\.venv\Scripts\python.exe -m media_library --self-check`。报告包含：版本、是否 frozen、home、schema、是否 ≥ v8、中英文翻译是否加载、默认根数量、libmpv 目录、mpv 版本、标签 / 书签数量；任何一步异常写入 `error` 与 `traceback`。`selfcheck.py` 是后续诊断命令的稳定入口。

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
- 如新增数据库迁移：更新 `selfcheck.py` 的最低 schema 断言与测试；不要改 `AppId`，否则升级会变成新程序。版本只需改 `pyproject.toml` 与 `__init__.py` 的 `__version__`，构建脚本自动读取并命名产物；安装器文件版本也使用该版本（`{#AppVersion}.0`）。
- 安装器会在 `dist\MediaLibrary\.media-library-install` 写受管标记；不要删除或重命名它，否则升级时安装器会拒绝覆盖该目录，同时也不会自动清理旧 app 文件。
- 发布前请复核 `THIRD_PARTY.md` 中 libmpv 的 LGPL 版本 / 许可文本与替换库方式；本阶段只携带现有 `LICENSE.LGPL` / `build-details.md`，不构成法律意见。
- 安装器只测试本机隔离目录；未在第二台干净电脑 / 无 Python 环境验证。正式分发前建议在干净的 Windows 虚拟机测试。

# 媒体库改进架构与分阶段计划

日期：2026-12-15。基线版本：v1.3.1（schema v9，144 tests）。本文把“与 Bakabase / Neokikoeru / dlsite-async 等相比的不足”转成可逐步推进的架构改造顺序。原则：**先可靠性，后自动化，最后才扩展生态**；每一阶段都能独立验收、可回退，保持本地优先与不修改媒体文件。

> **发布说明（2026-12-15 用户明确要求）**：先不公开发布，等用户认为可以发布再发布，不要擅自发布。未获用户明确授权前：不把 GitHub 仓库改为公开、不创建 GitHub Release / 上传安装包或 zip 到 Releases、不发公告 / 不对外宣传、不提交许可证以外的公开发布准备（许可证已由用户选定为 GPL-3.0-only，2026-12-15）。可以继续在GitHub 仓库提交代码与文档，并在本地 `.local` / `dist` 构建与验证。Step 1 中的“发布工程”拆成“GitHub 仓库内可做”与“等用户授权再做”两部分；下方带 `[发布门禁]` 的条目须用户明确说“可以发布”之后才执行。

## 0. 目标架构（逻辑分层）

```text
┌──────────────────────────────────────────────────────────────┐
│ UI 层  ui/                                                   │
│  MainWindow 壳 · LibraryPage · DetailPanel · SettingsPage    │
│  ThemeManager（default/dark tokens） · TaskProgressBar       │
└───────────────┬──────────────────────────────────────────────┘
                │ Qt signals / controller APIs（不在 UI 里写 HTTP / SQL）
┌───────────────▼──────────────────────────────────────────────┐
│ 应用/任务层  tasks/ + controllers                            │
│  TaskCenter：scan / metadata-new / refetch / full / import   │
│  · 单一队列、取消事件、进度(done,total,current)、结果汇总       │
│  · 持久化失败任务（可重试），关闭窗口可恢复                    │
└───────────────┬──────────────────────────────────────────────┘
┌───────────────▼──────────────────────────────────────────────┐
│ 领域服务层  library / tagging / metadata / playback / games  │
│  · MetadataGateway：Provider 接口（主源 null-base，占位后备）  │
│    - fetch(rj) -> NormalizedWork；能力声明（description 长度、 │
│      是否提供声优/画师、封面、语言）                            │
│    - 结果缓存（按 RJ + provider，TTL / 失败原因 / 冷却期）       │
│    - 统一错误模型：unavailable / rate_limited / network / parse │
│    - 请求策略：串行、间隔、退避、403/429 全局冷却、取消           │
└───────────────┬──────────────────────────────────────────────┘
┌───────────────▼──────────────────────────────────────────────┐
│ 基础设施层 infra/                                             │
│  AppPaths · Database（迁移）· SettingsStore（schema v2）       │
│  HttpTransport（代理策略、超时、Retry-After、日志）             │
│  ThumbnailCache · BackupService · Release/Version             │
└───────────────┬──────────────────────────────────────────────┘
┌───────────────▼──────────────────────────────────────────────┐
│ 存储  SQLite(WAL)：library / metadata / tags / bookmarks /    │
│  playback / bookmarks / game / move 记录；data/covers/        │
│  data/thumbs/（新增）· data/backups/（新增）                  │
└──────────────────────────────────────────────────────────────┘
```

### 关键架构改造点

1. **拆 `main_window.py` 巨类**：先抽 `MetadataController`（现有按钮/进度/信号）、`ThemeManager`（theme 应用与 QSS 刷新）、`SettingsController`；主窗口只保留导航与装配。目标：新功能不再往 2000+ 行主窗口叠加。
2. **统一任务中心 `TaskCenter`**：现有 `_ScanWorker` 与 `_MetadataSyncWorker` 合并为带类型的任务；UI 只订阅 `progress(done,total,current)`、`itemUpdated`、`finished(report)`。支持取消、失败明细、持久化待重试列表。进度条泛化到扫描 / 获取 / 导入。
3. **元数据网关 + Provider 层**：`MetadataGateway` 不依赖 UI；`NullBaseProvider` 是当前主源；`ProviderCapabilities` 声明数据完整度；可选后备 provider；响应按 `(provider, rj)` 缓存在 `metadata_cache` 表（迁移 v10），缓存优先 + 手动刷新；403/429 写入全局冷却时间，启动时不清除；错误信息中文可读（连接拒绝 / 超时 / SSL / 429 / 404）。**失败默认不回退直连 DLsite**，仅当设置显式启用才尝试。
4. **网络设置与统一代理**：`HttpTransport` 读取设置页里的 `proxy_mode`（system / none / custom）与 `proxy_url`，替代目前只靠系统代理 / `MEDIA_LIBRARY_METADATA_PROXY`；设置页新增“网络与元数据”卡片：代理模式、地址、测试连接（1 次 HEAD/POST 检查）、上次状态；所有出站请求（元数据、封面、未来更新检查）共用。
5. **设置模型 v2**：`AppSettings` 增加 `proxy_mode="system"`, `proxy_url=""`, `metadata_cache_ttl_days=30`, `auto_scan_on_start=True`, `confirm_full_fetch=True`; `SETTINGS_SCHEMA_VERSION=2` 带 v1→v2 兼容读取；`SettingsDialog` 左侧分类变为“外观与语言 / 网络与元数据 / 存储与备份 / 关于”。
6. **封面缩略图缓存与性能**：生成 `data/thumbs/<provider>_<id>_<w>.jpg`，`LibraryCardDelegate` 读缩略图而非原图；异步预取（worker + QCache）；`LibraryService.list_items` 分页 / 索引审查；新增 1k / 10k / 50k 合成条目基准测试；启动 scan 只做增量 upsert（已有）。
7. **自动监听与导入队列（可选开启）**：`watchdog` 或 Qt `QFileSystemWatcher` 监听注册根目录，去抖 3–5 秒后触发增量 scan；新条目进入“新媒体待获取”队列；不自动联网，需点击“获取新媒体”或在设置中显式允许新条目自动获取（默认仍半自动）。
8. **播放位置记忆 / 播放增强**：新表 `playback_positions(item_id, file_relative_path, position_s, duration_s, updated_at)`；打开视频/音声自动续播；mpv engine 暴露音轨/字幕轨选择、倍速、A-B 循环状态；播放器 UI 增加对应按钮；仍不改变外层 PotPlayer 风格。
9. **数据安全与可迁移**：设置页“备份/恢复/导出”按钮：VACUUM INTO 生成带时间戳的 `library-YYYYMMDD-HHMMSS.db`；导出元数据 JSON；导入前校验 schema 并在失败时回滚；移动/删除仍先备份 / 可撤销（移动历史已有，可加 Undo）。
10. **发布工程**：`LICENSE`（需用户选）、`.github/workflows/ci.yml`（Windows：ruff + pytest；无 libmpv 的测试需 skip）、Release 流程（构建 → 安装器 / 便携 zip → `SHA256SUMS` → GitHub Release 资产 → 版本说明）、代码签名、`CONTRIBUTING.md`、Issue 模板、截图进 `docs/screenshots/`、CHANGELOG。当前无 CI、无 LICENSE、dist 不入库、未签名。
11. **UI 向 Steam 靠拢的下一步**：设置页已达标的基础版本；后续可做 Steam 风顶部栏（设置已左下）、库页左侧收藏/分类分组、选中项 Hero 区、详情侧栏布局密度、设置页增加分类与搜索；主题支持“跟随系统”与自定义强调色（当前 default = 浅色，dark = Steam 深色，亮度反转生成浅色 QSS）。
12. **可选生态扩展（不优先）**：只读 Web 视图（FastAPI/Bottle，局域网单用户）、多设备同步、插件化 Provider、下载中心 / 自动重命名（Bakabase 式功能；与“不动媒体文件”原则冲突，需单独开关并明确风险）。

## 1. 分阶段路线（每一步可独立提交 / 验收）

### Step 0（已完成，v1.3.1）：基线
- 版本号 / 设置页 / 默认与黑暗主题 / 设置左下；`docs/IMPROVEMENT_ARCHITECTURE.md` 本文。

### Step 1（已完成，v1.3.2，P0）：发布工程与工程基线
目标：让别人能从 GitHub 下载并信任，让每次改动有自动门禁。**公开发布仍未授权，以下完成项均只进入GitHub 仓库 / 本地构建。**
- [x] **许可证**：2026-12-15 用户选定 **GPL-3.0-only**；新增根 `LICENSE`（GNU GPL v3.0 官方文本）和 `pyproject.toml` 的 SPDX/`license-files` 声明；打包脚本把 `LICENSE` 复制进 `app/`。
- [x] **GitHub 仓库 CI**：新增 `.github/workflows/ci.yml`（只跑测试/检查，不发布、不上传资产）：Windows runner、Python 3.12、安装 `.[dev]`、`ruff check .`、`ruff format --check .`、`pytest -q`；`test_selfcheck` 在无 libmpv 的 runner 上 `pytest.skip`（`test_playback` 已有 skip）。**GitHub Actions 尚未在该GitHub 仓库实际触发（需要在 GitHub 页面启用并 push 后确认）**。
- [x] **文档/贡献**：新增 `CONTRIBUTING.md`、`.github/ISSUE_TEMPLATE/bug_report.md`、`feature_request.md`；把 `stage15_*` 截图复制到 `docs/screenshots/` 并在 README 顶部放使用截图；README 增加许可证 / 贡献说明；把 `SQLite v8` 陈旧描述改为 v9。
- [ ] **[发布门禁，暂缓]** 新增 `scripts/release.ps1`（或扩展现有 build）：构建 → 生成 `SHA256SUMS.txt` → 创建 GitHub Release；未获用户明确授权前不创建 GitHub Release、不上传安装器或便携 zip。
- 验收：`[发布门禁]` 用户明确说“可以发布”后，Actions 绿；从 Releases 下载安装器，`--self-check` / 安装 / 升级 / 卸载通过。
- 决策点：许可证、发布时机、是否启用 GitHub Release、是否接受 GitHub Actions 云端构建（不上传 libmpv 二进制则 CI 仅跑纯测试）。

### Step 2（已完成，v1.4.0，P1）：元数据可靠性与网络设置（最高用户价值）
- [x] schema v10：`metadata_cache(provider_id, provider_item_id, payload_json, fetched_at, last_error, error_code, PRIMARY KEY)`；`app_meta` 存 `metadata_cooldown_until` / `metadata_cooldown_reason`；`settings` schemaVersion 升 2（旧 v1 配置自动默认值）。
- [x] 缓存与错误：`metadata/cache.py::DlsiteMetadataCache`；`DlsiteMetadataSync.sync(..., prefer_cache=True)` 用于“获取新媒体”（缓存新鲜则不请求；过期或失败时回退旧缓存），`重新获取` / `全量获取` 仍优先联网刷新；错误与成功分开存储；403/429 后 60 秒冷却写入 `app_meta`，重启仍生效，冷却期再次获取直接跳过整批（界面沿用“请求受限，已停止自动查询”）。**未拆出独立 MetadataGateway 类**，缓存直接嵌入现有 `DlsiteMetadataSync`，Provider 接口留到 Step 5。
- [x] 设置页“网络与元数据”卡片（`SettingsDialog` 940×760）：代理模式（系统 / 不使用 / 自定义）+ 地址 + `测试连接`（1 次 `RJ01123467` 请求，超时 8 秒）+ `应用网络设置`（写 config + 热更新当前 client）+ 缓存统计 / 清除缓存；保留 `MEDIA_LIBRARY_METADATA_PROXY` 优先。`DlsiteOnlineClient` 新增 `proxy_mode` / `proxy_url` / `set_proxy` / `check_connection`，API 与封面共用代理；仅 HTTP/HTTPS，不支持 SOCKS。
- [x] 缓存统计：设置页显示“元数据缓存：可用 X · 失败 Y · 共 Z”；清除缓存保留限流冷却。
- 验收（已测）：新鲜缓存零网络请求、过期缓存网络失败回退、错误记录不覆盖 payload、429 冷却 60 秒内不再发请求 / 过期后恢复、代理模式与自定义 URL、环境变量优先级、设置页保存 / 非法地址 / 测试连接 / 主窗口热更新；**156 passed**。真实联网验证沿用 v1.2.2 的三条成功记录，本轮未重复请求。
- 说明：不默认直连 DLsite；其他来源（Bangumi/Steam/IGDB/TMDB）留到后面单独设计合规与 KEY 管理。

### Step 3（已完成，v1.4.1 / v1.4.2）：任务中心与主窗口解耦
- [x] `tasks/center.py::TaskCenter`：统一持有 `_ScanWorker` / `_MetadataWorker` 与信号；`start_scan` / `start_metadata` 单并发；`cancel_metadata()`；`metadata_active` / `scan_active` / `metadata_worker`。`ui/metadata_controller.py::MetadataController` 接管元数据状态、新 / 全量 / 单条 / 取消、进度与完成信号；`MainWindow` 只留按钮与 UI 刷新。**`ThemeManager` 尚未抽出。**
- [x] `tasks/pending.py::PendingTaskStore`：失败任务原子写入 `data/pending_tasks.json`（item_id / rj / category / code / message / failed_at）；`apply_metadata_result` 合并 touched；损坏文件安全为空；工具栏 **重试失败（N）** 按钮加载并重试（`prefer_cache=False`），成功后清除。
- [x] **`ui/settings_controller.py::SettingsController`**：语言 / 主题 / 网络设置的校验、保存、应用与失败回滚迁出主窗口；网络应用失败时恢复旧配置与客户端设置；MainWindow 保留 `_settings` / `_settings_store` 只读 property。
- [x] **按用户修订的验收标准**：用户 2026-12-15 明确“不用太执着代码行数，只要程序简洁可读，鲁棒性和稳定性较好就可以”。不再以 `<1200` 行作为硬指标；`main_window.py` 约 2136 行，剩余 UI 装配（详情面板、游戏计时等）后续按可读性逐步拆分。`ThemeManager` 由 `ui/theme.py` 的现有函数 + `_apply_theme` 承担，未另建类；更细的 metadata_sync 日志沿用原记录 + 控制器状态。
- 验收：**161 passed**；`tests/test_tasks.py` 覆盖 pending 存储、失败落盘 + 新控制器重试、并发互斥 / 取消；UI 重试按钮测试；设置控制器网络应用失败回滚测试。Step 3 完成。

### Step 4（已完成，v1.5.0–v1.10.0）：自动化与播放体验
- [x] **设置页版本概要与软件使用指南（v1.8.0，用户追加）**：设置页增加“版本概要与使用指南”卡片（版本 / GPL-3.0-only / schema / 私有测试状态摘要 + 打开按钮）；新增可滚动 `ui/guide_dialog.py::GuideDialog`，9 个章节覆盖快速开始、馆藏、播放续播、DLsite 网络规则、标签书签、待整理、备份恢复、设置、常见问题，中英双语；设置页右侧改为 `QScrollArea`；测试 174 passed。
- [x] **可选文件监听（v1.9.0）**：`tasks/watcher.py::LibraryWatcher`（QFileSystemWatcher + 3 秒防抖）；设置 `watch_folders` 默认关闭；设置页复选框即时保存并更新 watcher；触发 `_start_scan()`，仍不自动联网。所谓“新媒体队列”继续使用动态 `new_media_targets()` 计数（无独立队列）。
- [x] **播放位置记忆（v1.5.0，Step 4 第一项）**：schema v11 `playback_positions`；`PlaybackPositions` 服务、`is_resumable`（≥3 秒且距结尾 ≥3 秒）；`PlayerDialog` 打开时定位上次文件并续播，播放中约每 2 秒及关闭 / 停止 / 切文件保存，EOF 清除；“重新播放”忽略续播并清除；测试 166 passed。**Step 4 尚未全部完成，版本暂用 v1.5.0。**
- [x] **播放器音轨 / 字幕 / 倍速 / A-B 循环（v1.10.0）**：MpvEngine 新增 `speed` / `set_speed` / `set_track` / `set_ab_loop` / `clear_ab_loop`（mpv 属性赋值）；PlayerDialog 右侧“播放选项”含音轨 / 字幕下拉、倍速循环按钮（0.5×–2×）、A-B 设置 / 清除与状态提示（B 晚于 A ≥0.5s，切文件 / 停止清除）；测试 179 passed；真实 libmpv smoke test 通过速度 / A-B 循环。
- [x] **自检优化（v1.10.0）**：`--self-check` report_version 2，新增 DB integrity、library_items / metadata_cache_entries、translations_complete / key_count、settings schema / language / theme / watch_folders、data_writable、thumbs_dir_ready、pending_tasks_readable / count、python_version / platform；required 增补 database_integrity_ok / translations_complete / data_writable / thumbs_dir_ready。Step 4 完成。
- [x] **封面缩略图缓存（v1.7.0）**：`thumbnails.py::ThumbnailCache` 惰性生成 480×270 JPEG 到 `data/thumbs`（key 含路径 / mtime / size / 尺寸），`LibraryCardDelegate` 优先读缩略图并在失败时回退原图；`AppPaths.thumbs_dir`；测试 173 passed。
- [x] **后台缩略图预取 + 大库基准（v1.9.0）**：`TaskCenter.prefetch_thumbnails`（最多 200 个一批，QThreadPool 后台）；MainWindow 按当前列表封面签名触发；`scripts/benchmark_large_library.py` + `docs/BENCHMARK.md`（10k 全量列表 0.166s / 搜索 0.014s）；`list_items` 仍无分页。
- [x] **备份 / 恢复 / 导出（v1.6.0）**：`backup.py::BackupService`，`VACUUM INTO` 备份到 `data/backups/library-*.db`（完整性 / 必需表 / schema 校验、原子替换）；元数据 JSON 导出到 `data/exports/metadata-*.json`（条目 / 元数据 / 标签 / 书签 / 游戏目标 / 播放位置）；恢复前校验 + 自动 `library-pre-restore-*.db` 安全备份，SQLite backup API 写回并迁移；设置页新增“存储与备份”卡片（备份 / 导出 / 恢复按钮，恢复后提示重启）。测试 **170 passed**。
- 验收：关播再开从上次位置续播（已测）；10k 条目扫描/滚动无明显卡顿（未做）；备份 DB 能在新 home 恢复（已测 `restore_database`）。Step 4 仍未全部完成（文件监听 / 缩略图 / 音轨倍速等）。

### Step 5（v1.7+ / 2.0 可选）：工作流与生态
- [ ] 批量标签 / 批量移动 / 撤销；导入规则模板（可选）。
- [ ] 其他元数据 provider（Bangumi/TMDB/Steam/IGDB 需 API key，设置页保存于系统凭据）；多语言标题 fallback。
- [ ] 只读 Web / 局域网多设备（单独可选服务）；插件 / 主题包；自动更新与代码签名。
- 验收：只有用户明确优先才做，不把可选项塞进核心。

## 2. 重点不足 → 对应步骤

| 不足 | 对应步骤 |
|---|---|
| 无 LICENSE / CI / Releases / 未签名 / 文档偏开发向 | Step 1 |
| 元数据单一来源、无缓存、失败不可重试、代理只能环境变量 | Step 2 |
| main_window 巨类、worker 分散、失败任务不持久 | Step 3 |
| 无文件监听、无播放位置记忆/选轨/倍速、封面无缩略图缓存、大库未压测 | Step 4 |
| 批量 / 撤销 / 多源 / 远程 / 插件 / 自动更新 | Step 5 |

## 3. 测试与验收策略（每步遵守）
- 单元测试（pytest）+ Qt offscreen UI 测试 + 新功能至少一条主窗口集成测试。
- `ruff check .` / `ruff format --check .` 必须通过。
- 大功能后重建 `dist`（`packaging\build.ps1`）、跑新版本 `--self-check`、便携启动与隔离身份安装器验证；旧 dist 删除。
- 更新 `README.md` / `docs/ROADMAP.md` / `docs/PACKAGING.md` / `docs/HANDOFF.md`，记录实测截图与未验证项。
- 不把真实 `C:\MediaLibrary` 用户数据用于测试；只用 `.local` 合成 home。

## 4. 下一步
1. 许可证已定：**GPL-3.0-only**。
2. 下一步：**Step 2（v1.4.0）元数据缓存 + 设置页网络 / 代理设置 + 错误重试**；公开发布仍等用户明确授权。

## 5. 用户追加：Endfield 工业风 UI 重构（v1.11.0，2026-12-16）

- 参考 `hhikr/endfield-ui-skill`（规则、token、Saira 字体）与 `Yhmx6/YHMX`（深色终端 / 黄黑工业语言）；仅参考风格，不使用游戏官方素材或 YHMX 的图片 / 模型 / 标志。
- `ui/endfield.py`：浅色（`#F4F4F2` paper / `#161616` ink / `#FFFA00` signal）与黑暗（`#191919` / `#222222` / `#EDEDED`）完整 token；`endfield_override` 注入 app/lab/player/metadata 样式；`card_palette` 改为直角纸墨黄配色；`branding.py` 黄底墨色标记；`theme.py` 打包并注册 Saira（`assets/fonts/Saira.ttf` + OFL）；主窗口三色条、`//` 眉标、深色命令栏侧栏 + 黄底当前项；卡片 delegate `No.xxx / 分类` 编号 + 选中黄底；详情占位直角灰块；设置 / 指南 / 主要对话框 override；播放器深色终端覆盖；文案去 Steam 字样。
- 测试：新增 `tests/test_endfield_theme.py`（3 项）；全套 **182 passed**；构建 / 便携 / 隔离安装验收见 PACKAGING v1.11.0。
- 未使用游戏素材；Saira 及 OFL 已随包附带（`docs/THIRD_PARTY.md`）。Qt QSS 无多边形切角，按钮为直角块 + 黄填充，功能布局不变。

## 6. 用户追加：QSS → QPainter 自绘（v1.12.0，2026-12-16）

- 新增 `ui/endfield_widgets.py`：`ChamferButton`（主窗口 / 设置 / 指南按钮全部替换；按 objectName 自绘导航编号、黄底选中、悬停 / 按下、右下切角、焦点虚线）、`CommandRail`（深色侧栏 + 斜线纹）、`TechBackdrop`（纸面 + 等高线 + 短斜线）、`CornerPanel`（详情面板 / 设置卡片切角 + 顶线）。
- `LibraryCardDelegate` 卡片加右下切角；`theme.py` 的 `endfield_tokens()` 动态读当前主题修复 dark 切换；主窗口主题切换刷新所有自绘控件；设置对话框 `QFrame` 卡片换 `CornerPanel`。
- QSS 仍作为输入 / 下拉 / 列表 / 复杂弹窗的兼容回退；测试 **183 passed**；构建 / 便携 / 隔离安装见 PACKAGING v1.12.0。

## 7. 用户追加：全量去 QSS + 多来源元数据（v1.13.0，2026-12-16）

- 彻底删除全部 QSS 与 `style_for`：新增 `ui/endfield_style.py`（`EndfieldStyle(QProxyStyle)`：按钮 / 复选 / 输入 / 列表 / 滚动条 / 滑块 / 下拉 / ToolButton / 进度条自绘，`endfield_palette`）；`ui/endfield_polish.py`（程序化字体 / 语义色 / palette）；`endfield_widgets.py` 增 `AccentTitle` / `BadgeLabel` / `CoverLabel` / `RailNote` / `ThemedFrame` / `VideoSurface`。所有弹窗按钮使用 `ChamferButton`；主窗口 / 设置 / 指南 / 播放器 / 标签 / 书签 / 元数据 / 根目录均不再调用 `setStyleSheet`；`playback/lab.py` 同步迁移。`LanguageComboBox` 去掉重复箭头绘制；命令栏标签和滚动区底色由 polish 正确处理。
- 多来源元数据：新增 `metadata/online_sources.py`：`SteamProvider`（storesearch + appdetails，按名称）、`BangumiProvider`（搜索 + v0 subject 详情 / infobox 创作者）、`VndbProvider`（Kana v2 POST）、`TmdbProvider`（可选环境变量 key / bearer token）；在线源显式查询、后台线程、限速 0.8–0.9 秒、12 秒超时、内存缓存 900 秒、动态读取代理；无登录 / 无 cookie / 不扫描本地 Steam 库 / 不自动批量。`online_registry()` 接入 app；`default_registry()` 保持旧测试接口。`MetadataQuery.language`、`MetadataMatcher.search(provider_ids, strict)`；元数据对话框来源下拉 + 异步信号 + 错误 / 成功状态，所有候选仍须手动确认绑定，手动字段优先。
- 调研记录见 [METADATA_SOURCES.md](METADATA_SOURCES.md)。测试新增 `test_online_metadata.py` 9 项：provider 字段映射、缓存、错误、strict 匹配、source 限定、TMDB 可选、异步 UI 绑定；全套 **193 passed**，Ruff 通过。


## 8. 用户追加：v1.14.0 猫娘 Logo、元数据工作流、搜索筛选、标签层级与评分（2026-12-16）

- 新模块：`ui/paint_kit.py`、`ui/main_window_chrome.py`、`ui/dialog_utils.py`、`ui/metadata_batch_dialog.py`、`ui/metadata_health_dialog.py`、`filters.py`、`search_index.py`、`online_cache.py`、`metadata_health.py`。
- schema v12：`library_items.rating`（0–5，仅媒体）、`tags.parent_id`、`tag_aliases`、`saved_filters`、`online_metadata_cache`、FTS5 trigram `library_search`、重建 `item_metadata_fields` 以接受 artists / voice_actors。settings schema v4 增加 `view_state`。
- 元数据：批量多源匹配（≤30，后台线程，手动绑定）、`MetadataMatcher.search_partial` 错误汇总、持久缓存 7 天、绑定后封面下载、画师/声优字段、资料体检。仍不登录、不读 cookie、不自动绑定、不自动批量联网。
- 搜索：FTS5 ≥3 字符；短查询 / FTS 故障回退 LIKE（扩展到生效元数据、标签名、别名）；索引缺失/损坏时按需重建。
- 标签：单父树（同 kind、防环、父筛选含后代、合并转移/防环、删除解除父子）；别名全局唯一并可搜索；树形 UI。
- 评分：`StarRating` 自绘；`set_rating`；筛选与排序；书签不参与。
- 稳定性附加修复：CJK 字形回退度量导致的复选框 / 单选 / 下拉 / 自绘按钮文字截断；`text_width` / CJK-aware `elide`。
- 验证：219 passed；schema/settings 自检；便携自检 exit 0；隔离身份安装→自检→升级→卸载 PASS；真实安装（当时 1.13.0 @ C:\MediaLibrary）未触碰。
- 下一迭代（用户已确认延后）：媒体维护（去重、缺失 relink、批量重命名/移动）；可继续考虑单条元数据对话框的失败明细分来源展示、不可读扫描条目保留、插件/主题与外部集成。

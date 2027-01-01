# 源码级扩展指南（EXTENDING）

本文说明在本项目源码中增加分类、媒体类型、页面、命令、主题 token、设置字段、数据库迁移与完整备份字段时的唯一入口、必改 / 可改 / 禁止改文件、最小步骤与验证命令。本文覆盖当前 `1.17.3` 开发线上的真实接口；当前正式发布仍为 v1.17.2。

> **不提供插件系统。** 本项目不加载第三方插件包，也没有公开的插件入口点。所有扩展都通过修改仓库源码、测试与三语文案完成，并服从现有质量门禁。

先读：[ARCHITECTURE.md](ARCHITECTURE.md)、[DEPENDENCIES.md](DEPENDENCIES.md)、[DECISIONS.md](DECISIONS.md)、[DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)、[TASK_BOUNDARY.md](TASK_BOUNDARY.md)、[SECURITY_MODEL.md](SECURITY_MODEL.md)、[SCHEMA_V26.md](SCHEMA_V26.md) 与 [CONTRIBUTING.md](../../CONTRIBUTING.md)。

## 0. 当前基线

- 数据库 schema **v26**、设置 schema **v13**、界面状态 schema **v2**、三语 locale 各 **2,401 keys**、完整备份格式 **v2**（兼容读取 v1）。
- 数据库 v26 由阶段 1 的 D1 一次性建立；后续新增结构必须使用新的递增迁移，禁止再次发出 v26 迁移。
- 三语文件：`src/media_library/locales/zh_CN.json`、`en.json`、`ja.json`；键集合与占位符必须完全一致。
- 当前可用的源码级契约：
  - `categories.py`：`CategorySpec` / `CategoryRegistry` / `DEFAULT_CATEGORY_REGISTRY` / `PRODUCTION_CATEGORY_SPECS`（E1）。
  - `ui/command_registry.py` 与 `ui/main_window_commands.py`：`CommandSpec` / `CommandRegistry` / `ToolCommandMeta` / `TOOL_COMMANDS`。
  - `ui/features/shell/surfaces.py`：`SurfaceSpec` / `SurfaceRegistry` / `SurfacePageContract` / `build_surface_registry()` / `DEFAULT_SURFACE_REGISTRY`（E2）。
  - `ui/features/shell/chrome_model.py` 与 `app_shell.py`：不可变 `ChromeAction` / `ChromeModel` 与 `AppShell`（`render_model()`、动作 / 命令转发、重译与主题刷新；U1 试点页面 `UnavailablePage` / `ImageBrowserWidget` 可注入 `chrome_shell_factory`）。
  - `ui/dialog_base.py`：`CenteredDialog` 统一对话框生命周期（`register_cleanup` / `register_timer` / `register_task`，`accept` / `reject` / `done` / `closeEvent` / `finished` / `destroyed` 幂等 LIFO 清理，单个回调失败只记日志不阻断其余清理；U4）。
- `ui/features/common/decode_runtime.py`：应用级具名解码 `QThreadPool`（`decode_pool("image_view" | "image_compare" | "comic")` / `active_decode_threads(...)`），对话框只持取消令牌与桥，不拥有运行中的池；`ui/fulltext_search_dialog.py` 的 `_BodySearchRuntime` 以应用级池运行可取消的全文搜索任务（F-02/F-08）。
  - `errors.py` 与 `boundary_contracts.py`：`AppError` / `ErrorInfo` / `to_app_error` / `format_error_for_user` 与冻结边界 DTO（B5）；`errors.py` 同时是旧领域异常类的叶子定义处（原领域模块保留重导出）。
  - 模块导入规则：[DEPENDENCIES.md](DEPENDENCIES.md) —— 入口分层、UI 边界、叶子合同与 worker 边界由 `scripts/check_architecture.py --check` 强制；新增模块不得让 `app.py` / 服务导入 UI；`ui/` 对 `AppContext` 的引用维持仅 `TYPE_CHECKING` 类型导入，不得新增非 UI 循环。
  - `user_data.py`：`UserDataSpec` / `USER_DATA_SPECS` 持久资产唯一清单。
  - `ui/features/theme/spec.py` / `manager.py`：不可变 `ThemeSpec` / `ThemeRegistry` / `DEFAULT_THEME_REGISTRY` / `DEFAULT_THEME_LAYOUT` / `DEFAULT_THEME_MOTION`，以及 U10 的 `LayoutSpec` / `BreakpointSpec` / `DEFAULT_LAYOUT_SPEC` / `DEFAULT_BREAKPOINTS` 与 U12 `ThemeManager`（单一切换入口、弱引用注册 / 注销、缓存失效）；`ui/endfield.py`、`ui/theme.py`、`ui/paint_kit.py`、`ui/endfield_style.py` 保留旧主题 token 与字体 / 间距读取 API，名称统一经注册表解析，迁移模块的布局常量由 `DEFAULT_LAYOUT_SPEC` / `DEFAULT_BREAKPOINTS` 派生。
  - `tests/support/`：`TestWorld` / `AppContextBuilder` 与 `FakeExtensionFactory`（B7）；假分类 / 假 Surface / 假命令 / 假主题 / 假 error / 假服务只存在于测试支持代码，不注册生产。`tests/support/page_driver.py` 提供仅测试用的 `PageDriver` / `PageActionView` / `PageDriverError`（U2）：通过公开 `view_snapshot()` / `view_state()` 语义快照、公开 `chrome_shell` 文本 / 按钮接口、公开页面方法与公开信号驱动 / 观察页面，不暴露页面内部控件；已迁移 `test_shell_chrome.py` 的两个 U1 试点页面与新增 `test_page_driver.py`。
  - `ui/features/common/error_presenter.py`：`ErrorPresenter` / `ErrorScope` / `ErrorAction`（U7，唯一错误与状态反馈入口；详见 §4.1 与 DECISIONS §25）。
- **尚未实现、不要在文档或代码中假设可用的契约**：
  - 除上述已落地能力外，无；U2 `PageDriver` 与 U8 `ViewState` / `CommandSnapshot` / `QueryState` 已实现（`ui/features/shell/view_state.py`），不得再新增并行的状态快照或未登记契约。现有 `theme_manager` 统一入口（`set_active_theme` / `apply_app_style` 兼容适配，缓存失效，Qt `theme_changed` 信号 + 弱引用 `register(component, callback)` 组件通知，`dispose` / 关闭清理自动注销）与 `ErrorPresenter` 已实现，不得再新增旁路实现或半成品注册表。

## 通用验证环境（PowerShell）

```powershell
Set-Location 'D:\Projects\media-library'
$py = '.\.local\v1.17.2\release-env\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = 'src;tests'
$env:QT_QPA_PLATFORM = 'offscreen'
$fonts = '.local\v1.17.2\ci-fonts'
if (Test-Path -LiteralPath $fonts) { $env:QT_QPA_FONTDIR = (Resolve-Path -LiteralPath $fonts).Path }
else { $env:QT_QPA_FONTDIR = 'C:\Windows\Fonts' }
$env:MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE = '1'
```

所有 pytest 命令必须保留 `-q -W error -p no:cacheprovider` 并使用离屏模式；测试只用临时目录、合成样本和 fake，不读取或改写真实媒体库、真实安装目录、真实凭据或真实在线服务。

## 1. 新增文件夹分类、媒体扩展名与动作

**唯一来源**：`src/media_library/categories.py` 的 `PRODUCTION_CATEGORY_SPECS` 与 `DEFAULT_CATEGORY_REGISTRY`。`CategorySpec` 为不可变冻结声明，包含 `id`、`order`、`folder_name`、`extensions`、`action`、`label_key`、`cover_key`、`nav_group`、`supports_roots`、`movable`、`classifies_extension` 等字段。`all`、`bookmarks`、`mixed`、`inbox` 是导航 / 表面，不是文件夹分类，禁止混入分类 spec。

**必改文件**

- `src/media_library/categories.py`：在 `PRODUCTION_CATEGORY_SPECS` 增加或调整唯一的 `CategorySpec`；扩展名集合、动作（`ACTION_PLAY` / `ACTION_VIEW` / `ACTION_LAUNCH_GAME`）、排序、文件夹名与 `nav_group` 都从这里派生，不要在其他模块维护第二份。
- `src/media_library/locales/zh_CN.json`、`en.json`、`ja.json`：为分类补齐 `nav.<id>` 与 `library.cover.<id>`（若采用自定义 key，必须同步更新 `CategorySpec.label_key` / `cover_key` 及三语文件）；日语用字遵循 [JAPANESE_UI_TERMINOLOGY.md](JAPANESE_UI_TERMINOLOGY.md)。
- `tests/test_category_registry.py`：现有测试会自动读取注册表；按新能力补充断言（扩展名识别、动作、排序、旧常量兼容、导航分组、locale key）。
- `tests/test_extension_guide.py`：自动校验每个生产分类的必要能力、三语 label / cover key、导航唯一出现，并校验本文存在与索引入口。

**可改文件**

- `src/media_library/ui/main_window_chrome.py`：仅在需要改变导航分组策略时改动 `build_nav_groups()` / `build_cover_keys()` 的派生逻辑；默认由注册表自动生成 `NAV_GROUPS` 与 `COVER_KEYS`。
- `src/media_library/ui/main_window.py` / `ui/catalog_controller.py`：仅当新分类需要特殊页面行为、筛选或动作时改动；通用文件夹分类由现有馆藏视图驱动。
- `src/media_library/media_files.py`、`library/`：只做注册表派生或兼容导出，禁止在这里成为新的硬编码来源。
- `docs/architecture/ARCHITECTURE.md`、`docs/architecture/DECISIONS.md`、`docs/reference/PROJECT_MAP.md`、`docs/CHANGELOG.md`、`docs/ROADMAP.md`：同步当前事实与决策记录；计数指标交给 `scripts/repo_metrics.py --write`。

**禁止**

- 禁止把 `all` / `bookmarks` / `mixed` / `inbox` 当作文件夹分类加入 `FOLDER_CATEGORIES` 或 `CategorySpec`。
- 禁止在 UI、扫描器或测试中另建一份硬编码扩展名 / 文件夹名 / 排序表。
- 禁止测试中的假分类写入 `DEFAULT_CATEGORY_REGISTRY` 或生产常量；假分类只能通过 `CategoryRegistry.with_spec(fake)` 创建隔离注册表，测试结束不得污染生产。
- 禁止为已有分类偷偷改变旧常量的含义或破坏 `CategorySpec` 不可变约束。

**最小步骤**

1. 在 `categories.py` 写一条新 `CategorySpec`，确认 `id`、`order`、`folder_name`、`extensions`、`action` 唯一且合法。
2. 三个 locale 文件补齐 `label_key` 与 `cover_key` 文案。
3. 如新增动作或扩展名归类，补充 `tests/test_category_registry.py` 与相关媒体扫描测试。
4. 运行 `tests/test_category_registry.py`、`tests/test_extension_guide.py` 与馆长扫描相关定向测试。
5. 若改动了用户可见行为，同步 `ARCHITECTURE.md` / `DECISIONS.md` / `CHANGELOG.md` 并按需运行 `repo_metrics.py --write`。

**反例**

- 只在 `media_files.py` 的 `VIDEO_EXTENSIONS` 里加扩展名，却没有在 `categories.py` 登记对应能力与三语 key。
- 把 `mixed` 加进 `FOLDER_CATEGORIES`，导致文件夹扫描 / 布局 / 数据库分类语义全部错位。
- 在测试中直接 `DEFAULT_CATEGORY_REGISTRY.register(...)` 修改全局表，导致后续测试被污染。

## 2. 新增页面 / Surface

**当前真实状态**：E2 已实现于 `src/media_library/ui/features/shell/surfaces.py`。`SurfaceSpec` 是单个表面的不可变声明（`key`、`title_key`、`group`、`order`、可选 `factory(context, parent)`、`shortcut`、`lazy`、`command_surfaces`、`tooltip_key`、`signals`、`results_text`，以及 `library_view` / `filter_view` / `compact_view` / `full_width` / `search_enabled` / `transient` / `bookmark_view` / `catalog_source` 等标志）；`SurfaceRegistry` 保持 key 唯一且不可变，提供 `nav_groups()` / `nav_entries()` / `command_surfaces()`，并以 `with_surface()` / `with_specs()` 返回隔离扩展；`SurfacePageContract` 是可选协议（`refresh(query)` / `retranslate()` / `apply_theme()` / `view_snapshot()` / `dispose()`），页面只需实现自己关心的钩子。生产注册表 `DEFAULT_SURFACE_REGISTRY` 由 `build_surface_registry(category_registry)` 从分类注册表派生：browse 为 `all` → 上级分类（`games` / `anime` / `videos` / `images` / `voice`）→ `bookmarks`，organize 为 `mixed` → `inbox` → 其余分类，`unavailable` 隐藏导航、仅命令面板入口。`images` / `mixed` / `unavailable` 通过惰性工厂创建页面，其余 catalog surface 走共享馆藏栈（`factory=None`）。`MainWindow` 据此生成导航按钮、`nav.<key>` 命令 / 快捷键、页面创建与刷新 / 重译 / 主题 / 关闭清理；旧常量与 `_image_page` 等兼容层保留；`CommandRegistry` 仍是命令元数据（标题、快捷键、可用表面与启用条件）的唯一来源，`nav.*` 命令从 SurfaceSpec 生成，不另写第二份。

U1 已在 `ui/features/shell/chrome_model.py` 与 `app_shell.py` 提供不可变 `ChromeModel` / `ChromeAction` 与 `AppShell`：页面用 `ChromeModel` 声明 `surface_id`、标题 / 眉题键、统计 `summary_key` + 参数、主次动作、`inline` / `stacked` 布局、空 / 加载 / 错误状态、选中项与可用命令，再通过 `AppShell.render_model()` 渲染；`AppShell` 只负责摆放、翻译与动作 / 命令转发，业务回调留在页面。`UnavailablePage` 与 `ImageBrowserWidget` 为已迁移试点，构造器可注入 `chrome_shell_factory` 换布局外壳，旧公开 / 私有属性与信号仍兼容；新页面按需复用该模型与外壳，不要把业务逻辑塞进 `ChromeModel` 或 `AppShell`。

**必改文件**

- `src/media_library/ui/features/shell/surfaces.py`：在 `build_surface_registry()` 注册新的 `SurfaceSpec`（key 唯一、`title_key` / `tooltip_key` 三语齐全、`group` / `order`、`shortcut`、`command_surfaces`、必要时 `factory` / `signals` / `results_text`）；新页面模块放入 `ui/features/<slice>/` 并包含 `__init__.py`（禁止新增平铺 UI 模块）。
- `src/media_library/locales/zh_CN.json`、`en.json`、`ja.json`：补齐 `title_key` 与 `tooltip_key`（日语用字遵循 [JAPANESE_UI_TERMINOLOGY.md](JAPANESE_UI_TERMINOLOGY.md)）。
- `tests/test_surface_contract.py`（或同等专用契约测试）：覆盖 key 唯一 / spec 不可变 / 三语 label、工厂可解析、导航与命令一致、惰性创建、刷新 / 重译 / 主题 / 关闭清理与异常可观测日志。
- 若改动分类导航，同步 `src/media_library/categories.py` 与 `tests/test_category_registry.py`。

**可改文件**

- `src/media_library/ui/main_window_chrome.py` / `ui/main_window_commands.py` / `ui/main_window.py`：只保留 registry 派生与兼容层，不为单个新页面增加硬编码分支或特判；跨 mixin 的新调用在 `ui/main_window_base.py` 的仅类型共享面声明。
- 新页面模块自身（构造参数 `context, parent`，实现可选的 `SurfacePageContract` 钩子）、对应三语 × 双主题布局审计测试。
- `app.py`（仅在需要新增服务装配时，保持 `_wire_*` 有序 wiring 与 `AppContext` 兼容）、`gui.py`（仅桌面入口适配，不承载服务装配）、`ui/catalog_controller.py`（复用馆藏行为时）、`docs/architecture/ARCHITECTURE.md` / `DEPENDENCIES.md` / `PROJECT_MAP.md` / `CHANGELOG.md`。

**禁止**

- 禁止另建第二份 Surface 列表、硬编码页面 key 分支或在 `main_window_catalog.py` 为单个页面加特判。
- 禁止绕过 `CommandRegistry` 重复维护命令标题 / 快捷键 / 表面；禁止把测试用假 Surface 写入 `DEFAULT_SURFACE_REGISTRY` 污染生产注册表。
- 禁止绕过 `MainWindow` 生命周期自行创建裸线程或直接构造服务；禁止新增 QSS、抢焦点或在页面加载时阻塞 UI 线程；禁止在页面加载时触碰真实媒体库。
- 禁止在工厂 / 生命周期钩子失败时吞掉异常或让主窗口崩溃；失败必须记录可观测日志并保持窗口可用。

**最小步骤**

1. 在 `surfaces.py` 的 `build_surface_registry()` 登记 `SurfaceSpec` 与可选惰性工厂；如为导航表面提供快捷键，可用 `shortcut` 覆盖默认值（默认按可见导航顺序分配 `Ctrl+1..9`，序号仍按导航顺序递增）。
2. 三个 locale 文件补齐标题与工具提示 key。
3. 页面实现需要的 `SurfacePageContract` 钩子（无需全部实现），通过 `signals` / `results_text` 声明页面联动。
4. 在 `tests/test_surface_contract.py` 或专用测试中用假 Surface 验证导航入口、命令、惰性创建、刷新、翻译、主题更新与关闭清理，不访问 `MainWindow` 私有字段。
5. 运行 `tests/test_surface_contract.py`、`tests/test_window.py`、`tests/test_window_chrome.py`、`tests/test_ui_stage6_commands.py`、`tests/test_ui_shortcuts.py`、`tests/test_extension_guide.py`、`scripts/check_architecture.py --check` 与 `scripts/repo_metrics.py --check`。

**反例**：在 `_reload_items` 为 `unavailable` / 新页面追加 key 特判而不注册 `SurfaceSpec`；在 `SurfaceSpec` 和 `CommandSpec` 各写一份标题 / 快捷键导致漂移；在页面构造函数里同步执行 I/O 或直接启动 `QThread`；用硬编码中文标题代替 `title_key`。

## 3. 新增命令 / 菜单项

**唯一来源**：`src/media_library/ui/command_registry.py` 的 `CommandSpec` / `CommandContext` / `CommandRegistry`，以及 `src/media_library/ui/main_window_commands.py` 的集中注册。`CommandSpec` 字段包括 `id`、`title_key`、`group`、`action`、`shortcut`、`keyword_keys`、`surfaces`、`destructive`、`enabled`、`disabled_reason_key`、`checked`、`title`；`CommandRegistry.register()` 对重复 `id` 抛 `ValueError`。

**必改文件**

- `src/media_library/ui/main_window_commands.py`：在 `_install_commands()` 中注册唯一的 `CommandSpec`，或为工具菜单添加 `ToolCommandMeta` 到 `TOOL_COMMANDS` 并提供对应 handler 方法。菜单、右键菜单、命令面板与快捷键帮助都从同一注册表解析，禁止各自维护文案。
- `src/media_library/locales/zh_CN.json`、`en.json`、`ja.json`：补齐标题、提示、禁用原因（如适用）与关键词 key；占位符保持一致。
- `tests/test_ui_stage6_commands.py`：覆盖命令可解析、分组排序、表面过滤、启用 / 禁用原因、快捷键与 destructive 过滤；新增工具时补菜单 / 命令面板入口测试。

**可改文件**

- `src/media_library/ui/command_registry.py`：只在确实需要新字段或新表面常量时修改，并同步 `GROUP_ORDER` / `DEFAULT_GROUP_KEYS` 与测试。
- `src/media_library/ui/main_window_chrome.py`：工具菜单展示分组（`TOOLS_GROUPS`）或导航派生。
- 相关对话框 / 服务与 `docs/architecture/ARCHITECTURE.md`、`PROJECT_MAP.md`、`CHANGELOG.md`。

**禁止**

- 禁止绕过 `CommandRegistry` 直接创建仅菜单可见的 `QAction` 文案，或重复注册同一 `id`。
- 禁止破坏性命令省略 `destructive=True`，或把异步工作放进同步槽。
- 禁止硬编码用户可见文案、使用 `·` 中间点或引入 QSS。

**最小步骤**

1. 在 `main_window_commands.py` 添加 `CommandSpec`（工具类加入 `ToolCommandMeta` 与 handler）。
2. 三语补齐 key，确认占位符一致。
3. 补充命令与菜单 / 命令面板测试。
4. 运行 `tests/test_ui_stage6_commands.py`、相关 UI 测试与 `tests/test_extension_guide.py`。

**反例**：同一个“打开重复页检测”动作在菜单写一份中文、在命令面板另写一份英文且没有注册表条目；新增工具菜单项时硬编码 title 而不是 `title_key`。

## 4. 新增主题 token / ThemeSpec

**当前真实状态**：U3/U10 已提供 `src/media_library/ui/features/theme/spec.py` 的不可变 `ThemeSpec`（`name` / `label_key` / `is_dark` / 语义颜色 `colors` / 布局引用 `layout: ThemeLayout` / 动效引用 `motion: ThemeMotion`）与 `ThemeRegistry`（`DEFAULT_THEME_REGISTRY` 仅注册 `default` / `dark`，`with_spec()` / `with_specs()` 返回隔离副本，不污染生产）。颜色 token 唯一来源为 spec 内的 `_DEFAULT_SPEC` / `_DARK_SPEC` 定义；布局 / 状态 / 密度 token 唯一来源为 `DEFAULT_LAYOUT_SPEC`（`LayoutSpec`），断点为 `DEFAULT_BREAKPOINTS`（`BreakpointSpec`），动效缓动 / 淡入 / 退出下限扩展在 `ThemeMotion`。`ui/endfield.py` 的 `END_LIGHT` / `END_DARK`、`endfield_tokens(theme)`、`token_color(key, theme)`、`endfield_card_palette(theme)` 与 `ui/theme.py` 的 `THEMES` / `set_active_theme` / `active_theme`、`ui/paint_kit.py` 的 `widget_theme` / `widget_token` 保持旧 API 兼容，主题名字符串统一经注册表解析（未知 → 活动主题 / 默认主题）。`TYPE_SCALE` / `SPACE_SCALE` / `DIALOG_*` / `FOCUS_*` 由 `DEFAULT_THEME_LAYOUT` / `LayoutSpec` 派生；`paint_kit`、`main_window_chrome`、`library_grid_view`、`game_fullscreen_cards`、`main_window`、`endfield_chrome`、`endfield_buttons`、`endfield_style` 的几何、切角、边框与焦点常量读取这些 token；`motion.py` 的时长、缓动控制点、淡入起点与退出下限由 `DEFAULT_THEME_MOTION` 派生。`ui/endfield_polish.py` 的 `_LABEL_FONTS` / `_MUTED` 仍登记动态 `objectName` 标签角色。U12 `ThemeManager` 统一重绘通知已实现（`theme.py::theme_manager` / `ThemeManager`，单一切换入口 + 弱引用组件注册 + 缓存失效）；不提供插件主题机制。

**必改文件**

- `src/media_library/ui/features/theme/spec.py`：在 `ThemeSpec` 定义中同时补齐 `default` 与 `dark` 的语义颜色角色，键集合必须与 `COLOR_ROLES` 完全一致且值为 `#RRGGBB`；如需调整共享刻度 / 布局 / 断点 / 动效引用，同步 `LayoutSpec` / `BreakpointSpec` / `DEFAULT_THEME_LAYOUT` / `DEFAULT_THEME_MOTION` 及不可变 / 正数校验；通过 `with_spec()` 编写隔离测试或目录预览，不向 `DEFAULT_THEME_REGISTRY` 增加未交付主题。
- `src/media_library/ui/endfield.py`：保持旧 token 读取 API 与 `END_LIGHT` / `END_DARK` 兼容（派生自注册表，不复制十六进制色值）；绘制处用 `token_color` / `widget_token` / `card_palette` 读取。
- `src/media_library/ui/paint_kit.py` / `endfield_polish.py`：仅当新增间距 / 字体角色时加入 `SPACE_SCALE` 或 `_LABEL_FONTS` / `_MUTED`；中文宽度使用 `text_width` / `elide` / `elide_middle`，不用 `QFontMetrics` 估算。
- `scripts/ui_component_catalog.py`：新增 / 调整核心控件目录场景；运行 `--output <dir>` 生成 3 语言 × 2 主题 × 100/125/150% 截图基线与 `manifest.json`（含 `layout_tokens` 快照）并审计 0 finding（开发 / 审计工具，不进生产入口）。
- `tests/test_theme_system.py` / `tests/test_design_tokens.py` / `tests/test_theme_manager.py`（及 `test_endfield_theme.py` / `test_style_focus.py` / `test_tone_semantics.py` / `test_ui_typography.py` 中相关项）：覆盖 `ThemeSpec` / 注册表不可变与校验、旧主题 API 兼容、硬编码色值与字面量主题名守卫、`LayoutSpec` / `BreakpointSpec` / `ThemeMotion` 不可变校验与响应式行为、迁移模块 token 派生、ThemeManager 广播 / 缓存失效 / 弱引用注销 / 销毁对象隔离、组件目录 18 组基线 0 finding 与可重复生成、三语 × 双主题布局。
- `docs/architecture/DESIGN_SYSTEM.md`：同步 token 或字体规则。

**可改文件**

- `src/media_library/ui/theme.py`：仅在 `THEMES` 或公共切换 API 确实变化时修改；默认主题仍为 `default`。
- `src/media_library/ui/endfield_style.py`、`endfield_widgets.py`：自绘控件按新 token 绘制时同步。
- 使用该 token 的页面 / 对话框及其布局测试。

**禁止**

- 禁止只改亮色不改暗色、禁止在绘制处硬编码颜色 / 字体 / 间距；除 `ui/branding.py`、`ui/endfield_telemetry.py`（`SignalBar` 三色标记）与 `ui/features/theme/spec.py`（主题定义）外，UI 源码不得出现十六进制色值或非透明 `QColor(r, g, b)` 字面量，也不得在核心主题模块中分支字面量主题名（`tests/test_theme_system.py` 守卫）。
- 禁止引入 QSS（`setStyleSheet(`、`style_for(`、`QStyleSheetStyle`）、圆角、阴影；保留切角、纯色、无圆角与无阴影规则（`LayoutSpec` 中 `corner_radius` / `shadow_blur` / `shadow_offset_y` 显式为零）。
- 新增 UI 代码禁止写裸布局 / 切角 / 边框 / 焦点 / 命中区 / 动效魔数，必须从 `DEFAULT_LAYOUT_SPEC` / `DEFAULT_BREAKPOINTS` / `LayoutSpec` / `ThemeMotion` / `SPACE_SCALE` / `TYPE_SCALE` 读取（评审检查 + `test_design_tokens.py` 守卫迁移模块）；组件需要响应主题切换时注册到 `theme_manager` 并用返回 disposer 在 U4 清理 / `dispose()` 中注销，禁止直接改模块全局 `_active_theme` 或绕开 `ThemeManager` 广播；禁止假造公共插件主题目录；新增主题只改 `ThemeSpec` 定义与组件目录，不逐个修改业务页面；禁止空白硬编码字体绕过 `paint_kit`。

**最小步骤**

1. 在 `ThemeSpec` 的 `default` 与 `dark` 定义中同时添加语义 token 或调整共享引用，保持 `COLOR_ROLES` 键集合一致；布局 / 断点 / 动效扩展集中到 `LayoutSpec` / `BreakpointSpec` / `ThemeMotion` 并加入正数与范围校验。
2. 在绘制处通过 `widget_token` / `token_color` / `card_palette` 与 `DEFAULT_LAYOUT_SPEC` / `DEFAULT_BREAKPOINTS` 读取，必要时登记 `_LABEL_FONTS` / `_MUTED`；旧 API 与 `THEMES` 保持兼容。组件响应切换时 `theme_manager.register(component, component.apply_theme)`，在 `dispose()` / U4 清理中调用 disposer，组件销毁后弱引用自动丢弃。
3. 在 `scripts/ui_component_catalog.py` 同步组件场景并保持 `layout_tokens` 快照，运行 `python scripts/ui_component_catalog.py --output <dir>` 并确认 18 组 0 finding。
4. 补充亮 / 暗主题、旧 API 兼容、ThemeManager 广播 / 缓存失效 / 销毁隔离、硬编码 / token 守卫与三语布局测试；运行主题、焦点、排版与布局相关定向测试，并按需更新 `DESIGN_SYSTEM.md`。

**反例**：给新按钮在 `paintEvent` 里写死 `#FFFA00`，导致深色主题仍用亮色文字；在 `paint_kit` 外写 `if theme == "dark"` 分支；向 `DEFAULT_THEME_REGISTRY` 塞入测试主题导致生产可见；新增动态 objectName 标签不登记 `_LABEL_FONTS` 导致字体角色不一致。

### 4.1 错误与状态反馈（ErrorPresenter，U7）

**当前真实状态**：`ui/features/common/error_presenter.py::ErrorPresenter` 是统一错误 / 状态呈现入口，已迁移设置保存、设置存储页备份恢复导入导出诊断、更新检查、全文索引失败、导入预览、阅读器、图片查看 / 图片页 / 游戏启动 / 移动计划 / 媒体打开等路径；完整已迁移 / 待迁移清单见 [DECISIONS.md](DECISIONS.md) §25。

**必改文件**

- `src/media_library/ui/features/common/error_presenter.py`：仅在此维护错误作用域 / 动作 / 消息框构建与回调语义；不在页面里新增旁路消息框。
- 新增或修改的 UI 错误路径：调用 `ErrorPresenter(translate).present(...)` 或 `.describe()`，传入三语 `message_key`、`scope`（对话框 / 内联 / 状态）、`parent` / `title`、可选 `retry` / `cancel`；保留可操作重试与必要路径信息，技术 detail 只在脱敏后用于诊断。
- `tests/test_ui_error_presenter.py`：三语 / 脱敏 / 回调 / 无障碍 / 迁移守卫。

**禁止**

- 禁止直接向用户显示 `str(exc)` 或用原始异常拼消息；禁止为了新功能另建第二套消息框 / `ErrorPresenter`。
- 禁止丢失可操作重试回调或以改变成功文案 / 布局方式破坏既有行为；不新增 locale key 以外的运行时依赖或 QSS。

**最小步骤**

1. 在调用点把 `BaseException` / `ErrorInfo` / 现有错误字符串交给 `ErrorPresenter(translate)`，选择作用域并传 `message_key`；对话框传 `title` 与可用的 `retry` / `cancel`，内联 / 状态传 `target`。
2. 对无法立即迁移的旧 `QMessageBox` / 字符串调用，登记到 DECISIONS §25 待迁移清单，不复制新实现。
3. 运行 `tests/test_ui_error_presenter.py`、`tests/test_error_contract.py` 与受影响 UI 定向测试，并核对三语 `message_key` 完整。

**反例**：在对话框 catch 中继续 `QMessageBox.warning(self, title, str(exc))`；把原始异常写进可见标签；忘记传入 `parent=self` 或重试回调；绕过 `ErrorPresenter` 在页面自行弹框。

## 5. 新增设置字段、数据库迁移与完整备份字段

### 5.1 设置字段（schema v13）

- **必改文件**：`src/media_library/settings.py`（`AppSettings` 字段、默认值、`SettingsStore.load` 的保守解析 / 损坏回退、`SettingsStore.save` 的校验与 `write_json_atomic` 持久化）；`src/media_library/ui/settings_controller.py`（经 `SettingsContext` 校验并保存，不让 UI 直接写文件）；`ui/settings_dialog_*.py` 的控件与 `MainWindow` 应用新设置的入口（如需要热应用）；三语 locale 的标签 / 提示 / 成功失败 key；`tests/test_settings.py` / `tests/test_settings_v13.py` 与相关 UI 测试。
- **凭据规则**：`config.json` 不保存凭据；TMDB / 代理密码等通过 `credentials.py` 存入 Windows 凭据管理器。新增敏感配置必须沿用此路径，不得写入设置 JSON 或日志。
- **schema 升级**：若确需升版，必须修改 `SETTINGS_SCHEMA_VERSION`、在 `SettingsStore.load()` 保留旧版本兼容迁移，并同步所有当前事实锚点（`CONTRIBUTING.md`、`docs/architecture/ARCHITECTURE.md`、`docs/STATUS.md`、`docs/reference/PROJECT_MAP.md`、`docs/ROADMAP.md`、`docs/architecture/DESIGN_SYSTEM.md` 等）后通过 `scripts/check_release.py`；不要只改常量而不处理旧配置。
- **禁止**：在 UI 层直接 `json.dump` 配置文件；把凭据写入 `config.json`；读取损坏设置时删除文件或丢失已存凭据；未经兼容读取就提升 schema。

### 5.2 数据库迁移（当前 schema v26）

- **唯一入口**：`src/media_library/schema_migrations.py` 的 `MIGRATIONS`（只追加 `Migration(version, name, sql)`，版本严格递增）与 `src/media_library/database.py::apply_migrations()`（每个迁移单事务执行）。已发布迁移永不改写；v26 已由 D1 一次性建立，禁止重复发 v26。
- **迁移前快照**：启动流程在 `Database.connect()` / `Database.initialize()` 应用迁移前调用 `BackupService.backup_before_migration()`；该方法以只读原始连接 `VACUUM INTO` 生成并校验 `<backups>/library-pre-migration-vX-to-vY-*.db`，失败时阻止迁移。新增迁移不得绕过此流程或提前调用 `Database.connect(force_migrate=True)` 破坏旧 schema。
- **必改文件**：`schema_migrations.py` 新迁移；对应表访问代码 / 查询；`tests/test_database.py`（升级、旧库兼容、幂等）与 `tests/test_pre_migration_backup.py`（备份生成 / 失败阻断）；`tests/test_selfcheck.py` 或自检最低 schema 断言（如涉及）；`docs/architecture/SCHEMA_V*.md` 当前 schema 说明、`ARCHITECTURE.md`、`DECISIONS.md`、`CHANGELOG.md` 与所有 schema 事实锚点（`check_release.py` 必须通过）。
- **禁止**：改写已发布迁移；同一版本重复注册；在迁移中读写真实用户媒体文件；绕过迁移前备份；把 schema 版本号提前写成未发布事实。

### 5.3 完整备份字段（格式 v2，兼容 v1）

- **唯一清单**：`src/media_library/user_data.py` 的 `USER_DATA_SPECS`（`UserDataSpec`：`id`、`relative_path`、`kind`、`is_user_asset`、`backup_inclusion`、`min_backup_version`、`restore_policy`、`optional`、`validator`、`sensitivity`、`cleanup_owner`）。`backup.py::BackupService.backup_full()`、`restore_full_backup()`、`diagnostics.py`、`selfcheck.py` 与图标目录均从该清单派生；未登记资产会被 `tests/test_user_data.py` 发现。
- **备份格式**：当前完整备份为 `.mlfull.zip`，`manifest.json` 字段 `format`、`version`、`app_version`、`created_at`、`schema_version`、`files`（每个成员 `size` / `sha256`）；`FULL_BACKUP_VERSION` 当前为 2，必须继续兼容读取 v1（`SUPPORTED_FULL_BACKUP_VERSIONS` / `full_backup_specs(version)`）。新字段 / 新资产先新增 `UserDataSpec`，必要时递增 `FULL_BACKUP_VERSION` 并补 `min_backup_version`，旧包读取路径不得退化。
- **必改文件**：`user_data.py`（新 spec / 验证器 / 归属）；`backup.py`（若新格式或恢复策略需要）；`ui/settings_dialog_storage.py`（若新增用户入口）；三语 locale；`tests/test_user_data.py`、`tests/test_backup.py`、`tests/test_full_backup_v2.py`、`tests/test_full_backup_and_metadata_import.py`、`tests/test_restore_atomicity.py`、`tests/test_metadata_import_bounds.py`。
- **安全约束**：完整备份只打包清单中 `backup_inclusion` 允许的资产；凭据、日志（`logs`）、备份目录本身不进包；恢复必须先验证 manifest / 哈希 / 路径边界并在临时目录暂存后再替换目标，失败不得触碰清单外文件；元数据导入保持有界读取与校验。
- **禁止**：绕过 `USER_DATA_SPECS` 直接把新文件加入 zip；把敏感凭据、真实媒体目录或未声明路径写入备份；破坏 v1 读取；恢复失败后留下半替换数据；新增无校验器的用户资产。

**完成命令**

```powershell
& $py -m pytest -q -W error -p no:cacheprovider tests\test_settings.py tests\test_settings_v13.py tests\test_database.py tests\test_pre_migration_backup.py tests\test_user_data.py tests\test_full_backup_v2.py tests\test_full_backup_and_metadata_import.py tests\test_restore_atomicity.py tests\test_metadata_import_bounds.py tests\test_selfcheck.py
& $py scripts\check_release.py
& $py scripts\repo_metrics.py --write
& $py scripts\repo_metrics.py --check
```

**反例**：新增 `data/foo.json` 却未登记 `USER_DATA_SPECS`；在 `SettingsStore.load` 里 `raw.get("new_field", True)` 不做类型校验；写一个 v26 重复迁移导致旧库升级失败；恢复备份时直接解压覆盖目标目录。

## 6. 新增测试、契约守卫、三语文案与无障碍

**必改文件**

- 新增 / 修改 `tests/` 中对应功能测试；回归修复必须先写失败测试并确认在当前代码上为红，再实现转绿。
- 涉及分类、命令、主题、设置、状态契约、数据库、备份或文档索引时同步契约守卫：`tests/test_category_registry.py`、`tests/test_extension_guide.py`、`tests/test_theme_system.py`、`tests/test_design_tokens.py`、`tests/test_theme_manager.py`、`tests/test_page_driver.py`、`tests/test_view_state.py`、`tests/test_ui_stage6_commands.py`、`tests/test_service_contracts.py`、`tests/test_error_contract.py`、`tests/test_ci_alignment.py`、`tests/test_world_invariants.py`、`tests/test_architecture_guard.py`、`tests/test_version.py`（按需）。
- `scripts/check_architecture.py --check` 守卫 UI 直接 SQL / 阻塞 I/O、平铺 UI 模块与功能切片、新增 mixin、私有控件测试引用基线、`MainWindowMixinBase` 的 `Any` 声明以及公共异常 / DTO 约束；基线 `scripts/architecture_baseline.json` 只能下降不能增加，私有引用基线与未来的 U11 共用同一份数据。确需调整基线时用 `--write-baseline` 并审查差异，不要手改 JSON 放宽限制。
- 三语文件 `src/media_library/locales/{zh_CN,en,ja}.json` 键集合与占位符一致；禁止 `·`（U+00B7）中间点（日文允许 `・`）；日语废弃写法 0 命中且片假名字符占比 ≤20%，遵循 [JAPANESE_UI_TERMINOLOGY.md](JAPANESE_UI_TERMINOLOGY.md)。
- 无障碍：新交互控件设置可翻译的 `accessibleName` / `toolTip`，键盘可聚焦可达，快捷键与说明从命令注册表 / locale 派生；新增界面需覆盖三语 × 双主题及最小 / 常规尺寸布局审计。
- 测试驱动（U2 / U8）：UI 测试优先通过 `tests/support/page_driver.py::PageDriver(page)` 驱动和观察页面，不新增 `window._xxx` / `dialog._xxx` 私有属性引用（`scripts/check_architecture.py` 私有引用基线只降不升）。Driver 暴露语义状态（`surface_id` / `title_key` / `state_name` / `selection` / `available_commands` / `heading_visible` / `summary_visible`）、动作查询（`action` / `action_ids` / `action_text` / `action_enabled`）、`click(action_id)`（禁用动作返回 `False` 不点击，未知动作抛 `PageDriverError`）、`summary_text()` / `heading_text()` / `shell_visible()`、`connect_signal(公开信号名, callback)`、`open_collection()` / `open_root()` 与 `retranslate()` / `apply_theme()` / `dispose()`；U8 起 `driver.snapshot` 只返回 `ViewState`（`ui/features/shell/view_state.py`），`driver.commands` 为 `CommandSnapshot` 元组，`driver.query` 为 `QueryState | None`；示例已用于 `tests/test_page_driver.py` 与 `tests/test_view_state.py`。新页面必须实现 `view_state()` 返回 `ViewState`；旧页面保留 `view_snapshot() -> ChromeModel` 兼容并可由 `view_state_from_chrome` / `view_state_for_page` / `legacy_page_view_state` 适配，不要求一次迁移全部旧页面。需要像素审计时仅用少量布局审计 helper，不在 Driver 暴露内部 widget。
- 页面状态（U8）：`ViewState` / `CommandSnapshot` / `QueryState` 为冻结、可 JSON 序列化、无 Qt 控件依赖的纯数据；`CommandSnapshot` 由 `CommandRegistry.resolve` 经 `snapshot_from_resolution` / `command_snapshots` 生成，不复制命令定义；`QueryState` 的排序与视图模式与 `ui_state` 的 `FILTER_SORTS` / `LAYOUT_VIEW_MODES` 对齐；`ui_state.surface_state_key` / `layout_state_key` 与 `UiState.layout_for_surface` / `with_surface_layout` 按稳定 surface id（兼容 `nav.*` 与旧 `collections` 别名）保存 / 恢复布局，界面状态 schema 仍为 v2。
- 假扩展只存在于 `tests/`：假分类只通过 `CategoryRegistry.with_spec` 建隔离注册表；假命令只在测试自建 `CommandRegistry` 注册；测试 fake 不进入生产常量、不写真实配置 / 凭据 / 媒体目录。

```python
from support.page_driver import PageDriver

driver = PageDriver(page)
assert driver.surface_id == "unavailable"
assert driver.snapshot.surface_id == driver.surface_id
assert all(isinstance(command, CommandSnapshot) for command in driver.commands)
assert driver.action_text("relocate") == "重新定位…"
driver.connect_signal("relocateRequested", lambda: calls.append("relocate"))
assert driver.click("relocate") is True
driver.retranslate()
```

**禁止**

- 禁止减少测试、跳过或 xfail 现有测试、放宽断言或门禁；禁止引入 xdist 或其他新运行时 / 测试依赖。
- 禁止修改两个必需 CI job 名称：`Test (Windows, Python 3.14)` 与 `Package and frozen self-check (Windows, Python 3.14)`。
- 禁止在测试中联网、读取真实媒体 / 安装目录 / 凭据，或写死机器路径。
- 禁止新增功能但不登记三语 key、无障碍名称与布局守卫。

**完成命令**

```powershell
& $py -m pytest -q -W error -p no:cacheprovider tests\test_category_registry.py tests\test_extension_guide.py tests\test_ui_stage6_commands.py tests\test_error_contract.py tests\test_service_contracts.py
& $py -m pytest -q -W error -p no:cacheprovider tests\test_i18n.py tests\test_version.py
& $py -m ruff check .
& $py -m ruff format --check .
& $py -m mypy --ignore-missing-imports src
& $py scripts\repo_metrics.py --write
& $py scripts\repo_metrics.py --check
& $py scripts\check_release.py
```

**反例**：用 `pytest.skip` 绕过新分类的三语缺失；在测试里直接写 `DEFAULT_CATEGORY_REGISTRY._specs.append(...)`；在 UI 控件上省略 `accessibleName`；仅改 `zh_CN.json` 后直接提交。

## 7. 完成命令与提交门禁

完成任一源码扩展后至少执行：

```powershell
& $py -m pytest -q -W error -p no:cacheprovider <相关定向测试文件>
& $py -m ruff check .
& $py -m ruff format --check .
& $py -m mypy --ignore-missing-imports src
& $py scripts\repo_metrics.py --write
& $py scripts\repo_metrics.py --check
& $py scripts\check_architecture.py --check
& $py scripts\check_release.py
& $py -m pytest -q -W error -p no:cacheprovider tests\test_version.py
git add <变更文件>
& $py scripts\check_repo_hygiene.py
```

- 小模块 / 单一工作项收口默认使用定向测试与快速门禁；阶段 / 批次总收口、发布前或大范围重构才重跑全量 pytest、quick UI 与原生三档冒烟（记录在 `docs/STATUS.md` 与风险登记册）。
- `scripts\repo_metrics.py --write` 自动更新 `docs/STATUS.md` 的计数块；不要手改文件计数。
- 任何门禁失败、已确认功能异常、未解决高风险或规格冲突都必须停下报告，不绕过门禁或降级方案。
- 本指南本身由 `tests/test_extension_guide.py` 守卫：文档索引与相对链接、当前数据库 / 设置 / 界面状态 schema、locale key 数量、完整备份版本、分类能力与三语 key 都必须保持同步；`tests/test_architecture_guard.py` 与 `scripts/check_architecture.py --check` 守卫本指南所列的当前边界与基线只降不升。


## 8. 卡片与列表绘制层（U6）

- 纯几何、文本省略（`elide_text`）、网格卡片 / 全屏卡片 / 列表行布局、徽标与状态胶囊矩形、选中 / 焦点边框样式集中在 `ui/rendering/`，返回 dataclass 与 `QRectF`，只依赖 `PySide6.QtCore` / `PySide6.QtGui`。
- Delegate / Widget 保留为壳：读取模型与状态、调用 `ui/rendering` 计算几何并绘制；不得在 `ui/rendering` 中导入 `QtWidgets`、业务服务、数据库或 `main_window*`（`check_architecture.py::rendering_layer_violations` 守卫）。
- 新增卡片视觉或徽标时，先扩展 `ui/rendering` 的纯函数 / 数据类并补 `tests/test_renderer_layer.py` 的几何与省略测试，再由对应 Delegate / Widget 调用；保持三语 × 浅 / 深主题 × 100/125/150% 审计与大文件不直接拼装重复绘制逻辑。

## 9. UI 测试去私有依赖（U11）

- 测试优先通过 `tests/support/page_driver.py` 的 `PageDriver`、`ViewState` / `CommandSnapshot` 公开快照、公开命令 / 动作 id、`accessibleName` 与 `objectName` 边界断言业务语义；不再用 `window._xxx` / `dialog._xxx` / `page._xxx` 作为默认接口。
- 需要新增公开能力时，在控件 / 页面上提供语义明确的方法或属性（例如 `ImageBrowserWidget.card_keys` / `card_titles` / `activate_card`、`ImageViewerDialog.current_name_text`），并在迁移后保持同样的业务断言，不得删除断言、跳过测试或降低覆盖。
- 私有引用计数由 `scripts/check_architecture.py::private_reference_violations` 从 `scripts/architecture_baseline.json` 逐文件守卫，只降不增：迁移后运行 `scripts/check_architecture.py --write-baseline` 下调基线并提交；少数像素 / 布局审计直接访问控件时须在测试内注明原因。
- 试点迁移见 `tests/test_image_ui.py`（从 10 处私有引用降为 0，改走公开卡片契约与查看器公开名称）。


## 10. UI 功能切片组织（U9）

- 新 UI 功能一律放入 `src/media_library/ui/features/<feature>/`，切片内约定：页面 / 对话框 view、纯 Python viewmodel/state、命令 / 描述符、局部 helper、feature 专属测试分别归位；禁止再向平铺 `ui/` 顶层新增页面或对话框（`ui_layout_violations` 以平铺清单基线只减不增守卫）。
- 每个切片必须有带说明的 `__init__.py`，对外只经稳定入口暴露页面 / surface / command 注册入口；在 `ui/features/__init__.py` 的字面量 `FEATURE_SLICES` 清单登记切片名与入口模块（如 `"demo": ("page",)`），不要只建目录不登记。
- 依赖方向：切片可依赖 `ui/features/common` 与 `ui/features/shell` 的公开契约，不得导入 `main_window*` 私有实现；`check_architecture.py::feature_slice_violations` 校验清单一致性、入口文件存在、`__init__.py` 文档字符串与非法导入。
- 现有 `common` / `images` / `mixed` / `shell` / `storage` / `theme` 切片保持并作为示例；旧平铺功能按“触碰即迁”逐步迁入，单次只迁一个功能，保留旧 imports / 测试兼容。测试示例见 `tests/test_feature_slices.py` 的临时 fake feature（只存在测试，不为示例写生产空壳）。

## 11. 不可信媒体解析 worker（W1）

- 解析入口分为可信内置资源（图标 / 字体 / 主题 / 测试夹具，可直接解码）与用户媒体（经 `media_parse.py` 门面提交到 `MediaWorkerClient`）。新增或迁移不可信媒体解析时：
  1. 在 `media_worker.ALLOWED_OPS` 与 `handle_request` 增加白名单操作，只接受绝对路径 / 受限基本类型，校验路径长度、页名、上限值与输出大小；不得接受任意代码、表达式、URL 或写文件路径。
  2. 在 `MediaWorkerClient` 增加带结果校验的公开方法，并在 `media_parse.py` 暴露门面；错误保留 `ReaderError` / `SourceTooLarge` / `SourceUnsupported` 等既有类型，父进程负责脱敏与 UI 反馈。
  3. 协议是 4 字节大端长度前缀 + UTF-8 JSON（请求 ≤ 1 MiB、响应 ≤ 16 MiB），带 `protocol_version`、`request_id`、`op`、`params`；不要回传无上限 blob，临时文件只能由父进程写入其缓存目录。
  4. 冻结入口：开发态 `python -m media_library.media_worker`，冻结态 `MediaLibrary --media-worker`（`gui.main` 在创建 QApplication 前识别；原 `app.main` 已拆出为独立 Qt 入口）；新增模块必须加入 `packaging/media_library.spec` hiddenimports。
  5. 测试：协议 / 版本 / 未知 op / 超限 / 路径校验、超时 kill 与崩溃后重启、并发、输出预算、与直调解析结果一致性；worker 是崩溃 / 资源隔离边界，不是 OS 权限沙箱，不得宣称安全沙箱。现有白名单操作：`ping` / `load_book` / `extract_source` / `read_comic_page` / `probe_comic_pages` / `render_thumbnail` / `parse_local_media` / `decode_image` / `image_dhash` / `scan_pages` / `pdf_probe` / `pdf_render_page` / `normalize_cover` / `bookmark_icon` / `read_lrc`；`parse_local_media` 支持 `nfo_file` / `comicinfo_file` / `lrc_file` 等 kind。
  6. 不迁移范围：仅用户不可信媒体走 worker；网络提供方响应字节、自检合成内置资源、派生缓存读取与应用自有备份 / 导出 ZIP 可留在主进程，但须在 `SECURITY.md` 写明理由与输入上限。

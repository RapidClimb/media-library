# 设计系统与界面约定

> 适用于 `src/media_library/ui/` 与所有用户可见文案。设计基线：工业机能风的秩序感与层级 / 对比 / 间距原则；**项目既有约定优先**。

## 1. 视觉方向

- 直角 / 切角几何、细线分隔、清晰的功能分区；不做圆角卡片、投影、发光与装饰性渐变。
- 当前变体为 **archive（暖纸）**：浅色主题使用暖纸底与墨色文字，深色主题保持高对比；两套主题必须同时可读。
- **单一强调色 `signal` 只做填充**：浅色主题下禁止把 `signal` 当文字或线条；线条 / 焦点用 `trace`，状态文字 tone 只用 `ink / muted / attention`。
- **红色只留给删除 / 危险操作**；不引入彩色“成功”徽标，成功反馈复用状态行的短时淡入后清空。
- 文案简洁、动词明确，不用中间点 `·`；徽标使用 `// UPPERCASE` 同值样式。

## 2. 绘制与实现规则

- **禁止 Qt 样式表**：源码不得出现 `setStyleSheet(`、`style_for(`、`QStyleSheetStyle`。所有控件通过 `QPainter` / `QPalette` 与 `EndfieldStyle` 绘制。
- 设计系统模块分工：
  - `ui/features/theme/spec.py`：U3/U10 不可变 `ThemeSpec` / `ThemeRegistry`（语义颜色角色、`ThemeLayout` 字体 / 间距 / `LayoutSpec` / `BreakpointSpec` 引用、`ThemeMotion` 动效时长 / 缓动 / 淡入 / 退出下限引用）；生产注册表仅含 `default` / `dark`，`with_spec()` 返回隔离扩展，不提供插件主题机制。
  - `ui/features/theme/manager.py` / `ui/theme.py`：U12 `ThemeManager` 是唯一主题切换入口（持有当前 `ThemeSpec`，切换时清空主题派生缓存并经 Qt 信号 + 弱引用组件钩子广播；`register(component, callback)` 返回注销 callable，`shutdown()` 清空，已销毁 QObject 自动丢弃）。`ui/endfield.py` / `ui/theme.py` 旧主题读取 API 兼容层（`endfield_tokens` / `token_color` / `endfield_card_palette` / `card_palette` / `THEMES`）与活动主题切换，名称统一经注册表解析并回落到 `default`。
  - `ui/paint_kit.py`：字体栈 `ui_font` / `button_font`、文本测量 `text_width` / `elide` / `elide_middle`、`TYPE_SCALE` / `SPACE_SCALE` / `DIALOG_*` / `FOCUS_*`（由 `DEFAULT_THEME_LAYOUT` / `LayoutSpec` 派生）与 `widget_token`（经活动 `ThemeSpec` 取色）。中文宽度必须用 `paint_kit` 测量，不用 `QFontMetrics` 直接估算。
  - `ui/endfield_style.py`：`EndfieldStyle` 自绘控件（按钮、输入框、下拉、滚动条、复选框等）；未处理内容类型必须委托 Fusion 基线，避免尺寸计算错误。
  - `ui/endfield_widgets.py`：通用自绘控件与块级绘制辅助（`endfield_buttons` / `endfield_chrome` / `endfield_labels` / `endfield_telemetry` 为 N-19 拆出的内聚模块）。
  - `ui/endfield_polish.py`：统一字体角色、标签 tone、控件调色板与空态。
  - `ui/dialog_scaffold.py`：`DialogHeader`、`EmptyState` 等对话框骨架。
  - `ui/list_rows.py`：两级行控件与 `RowWidgetDelegate`（带 `ROW_WIDGET_ROLE` 的行跳过默认文本绘制，避免文字重影）。
  - `ui/status_feedback.py`：状态行成功提示短时淡入后清空。
  - `ui/features/common/error_presenter.py`：U7 统一错误与状态展示入口（`ErrorPresenter` / `ErrorScope` / `ErrorAction`）；按模态框 / 内联条 / 状态反馈展示三语消息，技术 detail 仅在对话框详情或脱敏状态中，不展示原始异常串；调用方提供重试 / 取消回调并遵守 U4 生命周期。已完成迁移与待迁移清单见 [DECISIONS.md](DECISIONS.md) §25。
  - `ui/motion.py`：统一动效时长（`ROW_MS` / `WIPE_MS` / `PAGE_MS` / `EXIT_RATIO` / `EXIT_MIN_MS`）与缓动控制点 / 淡入起点（`MOTION_CURVE_CONTROL1/2` / `FADE_FROM`）由 `DEFAULT_THEME_MOTION` 派生，并保留减少动态效果策略。
  - `scripts/ui_component_catalog.py`：U3 开发 / 审计用组件目录（非生产入口），以真实核心控件与 `ThemeSpec` 生成 3 语言 × 2 主题 × 100/125/150% 缩放截图基线与 `manifest.json`，并对每组运行离屏布局审计（`tests/ui_layout_audit.py`）。

## 3. 字体与排版

- 拉丁字母 / 数字 / 宽体标签使用随包 `Saira.ttf`（OFL 1.1），通过 `ui_font` / `button_font` 统一生成；含 CJK 的按钮文字使用 regular 500，避免 13px 雅黑粗体笔画粘连。
- 中文回退 Microsoft YaHei UI / Segoe UI；日语回退 Yu Gothic UI / Meiryo UI。
- 列表两级行：主行 13px / 600 `ink`，次行 11px / 400 `muted`；同级信息保持同一字号与 tone。行内文字随选中态切换（RV-7 / RV-13：列表与结果选中用 `chip` 底 + `ink` / `ink2`，不用白字压黄）。
- 动态 `objectName` 的标签字体角色必须登记到 `endfield_polish._LABEL_FONTS`，muted 角色同时登记 `_MUTED`；不得在局部硬编码字体。
- 文本换行使用 `WrappedLabel.heightForWidth` 等带宽度约束的测量；说明小字在 150% 缩放下按可用宽度夹紧后再计算高度。

## 4. 间距与布局

- 间距只用 `SPACE_SCALE = {0, 4, 8, 12, 16, 24, 32}`；`tests/test_ui_stage1_guards.py` 会检查新增字面量。
- U10 扩展布局 / 状态 / 密度 token 集中在 `DEFAULT_LAYOUT_SPEC`（`LayoutSpec`）：窗口 / 侧栏 / 页头 / 详情宽度、卡片与游戏卡片尺寸、网格列宽 / 滚动预留、窗口 / 面板 / 卡片 / 控件切角、边框 / 选中 / 焦点 / 强调条 / 命中区、对话框节奏、密度 `compact` 与控件 / 行高；圆角与阴影显式为零 token。断点集中在 `DEFAULT_BREAKPOINTS`（游戏网格 540 / 900、窄窗口 1120）；动效缓动控制点、淡入起点与退出下限扩展在 `ThemeMotion`。`paint_kit` / `main_window_chrome` / `library_grid_view` / `game_fullscreen_cards` / `main_window` / `endfield_chrome` / `endfield_buttons` / `endfield_style` 读取这些 token；新增 UI 代码禁止再写独立布局魔数（评审检查，用 `LAYOUT_TOKENS` / `DEFAULT_LAYOUT_SPEC` / `SPACE_SCALE` / `TYPE_SCALE`）。
- 主窗口最小尺寸 **1120×680**（`LayoutSpec.min_window_width` / `min_window_height`）；详情主操作固定在滚动区底部 footer，确保最小窗口与 150% 缩放下同屏可见。
- 对话框使用统一 `DialogHeader`（标题 / 说明 / 主操作）与 `EmptyState`；空态文案必须在最小对话框宽度与三语下完整换行。
- 列表 / 表单在三种语言下都不能因文案变长而截断主操作；固定宽度的输入 / 下拉需设置合理最小宽度。

## 5. 主题、语言与高 DPI

- 三语：`zh_CN` / `en` / `ja`，键集合与占位符完全一致（当前各 **2,401 keys**）；测试会检查英文无 CJK、徽标同值、键完整性。日语 UI 用字按 [JAPANESE_UI_TERMINOLOGY.md](JAPANESE_UI_TERMINOLOGY.md) 的「采用 / 废弃 / 保留 / 备注」对照表执行：废弃写法 0 命中、片假名字符占比 ≤20%（P2-4 守卫），允许日文中点 `・`，继续禁止 `·`（U+00B7）。
- 两主题：`default`（浅色 archive）/ `dark`；主题定义与注册表为 `ui/features/theme/spec.py` 的不可变 `ThemeSpec` + `DEFAULT_THEME_REGISTRY`（仅这两个生产主题），颜色角色键集合固定为 `COLOR_ROLES`，布局 / 动效引用取自 `DEFAULT_THEME_LAYOUT` / `DEFAULT_THEME_MOTION`。旧 `END_LIGHT` / `END_DARK`、`endfield_tokens`、`token_color`、`endfield_card_palette`、`card_palette`、`THEMES`、`set_active_theme` 与 `widget_theme` 保持兼容但名称统一经注册表解析。新增主题 / token 只改 `ThemeSpec` 定义与组件目录，不逐个业务页面改色；U10 扩展布局 / 断点 / 动效 token 与 U12 `ThemeManager` 统一重绘通知均已实现，不提供公共插件主题机制。主题切换只清空主题派生缓存（卡片调色板等）并由 `ThemeManager` 通知 MainWindow / 设置对话框 / AppShell / 组件目录刷新与重绘；语言切换仍由 `apply_app_language` 更新字体栈并清空 `ui_font` 缓存（主题不改变语言字体族），两条边界互不混用。`docs/screenshots/` 的主图必须来自真实重拍；深色与浅色截图必须哈希不同并目视确认。
- 高 DPI：真机检查 100% / 125% / 150% × 三语；离屏布局审计覆盖 3 窗口尺寸 × 3 语言；U3/U10 组件目录 `scripts/ui_component_catalog.py --output <dir>` 额外生成 3 语言 × 2 主题 × 100/125/150% 共 18 张 PNG 与 `manifest.json`（每项 0 finding，并记录 `layout_tokens` 快照）。视觉改动必须覆盖最小窗口、最大文本长度和 150% 缩放。
- 动效只用于直接响应用户操作或状态变化（选中行位移、短擦除等），不循环；`reduce_motion_requested()` 为真时直接跳到终态（测试可用 `MEDIA_LIBRARY_REDUCE_MOTION=1`）。

## 6. 组件语义

- **按钮角色**：主操作、次操作、危险操作（红色仅用于危险 / 删除；解除关联的移出类动作见下方「项目接受的例外」），同一区域只保留一个主操作。
- **选中态与 `signal` 面积（2026-12-22，RV-13）**：
  - `signal` 填充只用于**小块状态标记**：菜单当前 / 悬浮行、命令面板选中行、表格当前排序列、编号 / 徽标等小切角块、侧栏当前项与 `卡片 / 列表` 切换等控件级状态；不再用整行、整条标题带或整块结果铺黄表示内容选中。
  - 列表 / 全文搜索结果选中：`chip` 底 + 左缘 4 px `trace` 指示条（调色板 `Highlight = chip`、`HighlightedText = ink`），文字保持 `ink` / `ink2` 常规层级；悬浮只用 `chip` 底。
  - 卡片选中：不铺标题带；保留切角 + 2 px `trace` 边框、底边 4 px `signal` 条（随选中动画展开）与 `No.001` 编号的 `signal` 小切角块（`on_signal` 字）；`on_signal` 只用于 `signal` 填充块之上。
  - 紧凑列表选中行：`chip` 底 + 左缘 4 px `trace` 条，文字 `ink` / `ink2`；焦点括号一律用 `trace`。
- **选择与详情**：评分 / 收藏等就地更新详情，不重载列表、不丢失选中；列表刷新必须保留当前选中键与滚动位置。
- **状态反馈**：普通成功使用 `status_feedback` 短时淡入清空；错误留在可读位置并说明下一步。错误展示统一经 `ui/features/common/error_presenter.py::ErrorPresenter`：对话框用无障碍名称与默认焦点，内联 / 状态条写可读文案，技术详情只在对话框详情区且已脱敏，不把原始异常文本显示给用户。
- **只读能力**：重复 / 相似 / 磁盘统计等只读工具不提供删除或移动按钮，界面文案明确“只读参考”。
- **项目接受的例外（2026-12-23，与项目设计规范固定规则的对齐结论）**：
  - **容器级切角**：切角用于两类——交互控件（按钮、菜单项、切角图标按钮等）表示可点击；装饰性容器（详情面板 `CornerPanel(cut=18)`、`EmptyCanvas(cut=22)`、`RailNote(cut=9)`）保留切角作为 工业机能风几何语言，不表示可点击。除这三类外不新增非交互切角容器。
  - **危险红范围**：`dangerButton` 除删除外，也用于「移出所选」（合集成员）、「移出目录」（媒体目录管理）、「移除标签」（批量移除）这类**解除关联且影响面大**的动作；这些动作不删除磁盘文件，但保留红色警示。真正的删除同样使用危险样式。
  - **控件级黄色面积**：`signal` 整块填充除 RV-13 已允许的侧栏当前项与 `卡片 / 列表` 切换外，也允许设置页主题选项 `themeChoiceButton` 的选中块；内容选中仍按 RV-13 规则（`chip` 底 + 左缘 `trace` 条），不得扩展为整行 / 整块结果选中。
  - **标签数据色**：`TAG_COLOR_CHOICES`（`tagging.py`，8 个 DLsite 风格色）属于用户 / 来源数据，仅用于标签色点，不算调色板扩展，不得挪作其他界面配色。

## 7. 信息架构与命令层级

> 2026-12-21 起允许按用户任务重排主窗口与设置页；旧“不重排信息架构”的约定已由 [DECISIONS.md](DECISIONS.md) 修订。本节是目标规则，未实施部分按 [ROADMAP_HISTORY.md](../history/ROADMAP_HISTORY.md) 的 UI-1 至 UI-3 与体验工程工作包 A–G 推进；不得把规划态写成已完成或据此宣称截图已更新。

### 7.1 页面类型与优先级

- 主窗口是**控制台**：当前馆藏网格与右侧详情是主内容；设置与对话框是**阅读页**。不在工作区使用展示页的大字标或装饰性动画。
- 内容优先级固定为：当前视图的内容 > 搜索 / 筛选 / 播放或阅读 > 继续与视图选项 > 低频工具。每屏只有一个主操作，危险操作不与它竞争。
- 正常有内容时，顶部常驻操作不超过两排：第一排为搜索、全文搜索、继续、工具、扫描；第二排为 `筛选 (N) ▾`、`只看收藏`、已启用条件 chips、`筛选方案 ▾`、排序与 `卡片 / 列表` 视图切换。结果计数归入网格标题行，状态与进度只在需要时出现；chips 可逐个移除，“清除全部”为次操作。
- 卡片 ↔ 紧凑列表切换只作用于全部馆藏、五个媒体分类与网站书签，放在排序附近；图片页、混合合集页与收件箱保持专用页面，不显示切换。偏好写入 settings v13 `library_view_mode` 并重启恢复。
- 紧凑列表为七列：标题、分类、状态（可用 / 离线 / 缺失）、评分、收藏、大小、修改时间；单元格只读已加载条目，不逐行查询标签数或元数据完整度。表头点击在升序 / 降序间切换并映射现有排序键，当前排序列用 signal 填充加箭头（不只靠颜色），文本超出省略，窄窗口允许横向滚动且横向滚动条不被选中条遮挡。

### 7.2 一级与二级入口

- 左侧一级导航分两组：**浏览**（全部馆藏、游戏、番剧、视频、图片、音声、网站书签）与**整理**（合集、未分类）；设置固定在底部。
- “合集”是整理类工作区，页内二级页签为“虚拟合集 / 混合合集”；`未分类` 保留独立入口。页签只改呈现方式，不改两套合集的数据模型与归属规则。
- “工具”菜单只收纳低频能力，按“入库 / 资料与维护 / 查找与阅读”分组；每组不超过 3–4 项，不把同一层级的 7 个以上动作平铺，不再增加第三层菜单。
- 批量标签、加入合集、批量匹配元数据与标记已看完只在选中条目后出现；未选中或动作不适用时隐藏或禁用并说明原因。详情栏把非首要动作收进“更多”，保留“播放 / 阅读”和“收藏”的清晰主次。
- 卡片右键菜单只放当前条目的高频命令，并与详情“更多”共用命令定义；删除类动作不得进入卡片右键菜单。
- **阶段 6 已实现（2026-12-22，已本地提交）**：`合集` 页由 `ui/collections_workspace.py` 承载“虚拟合集 / 混合合集”两个切角二级页签，复用原 `CollectionsDialog`（嵌入模式）与 `MixedCollectionsPage`；嵌入虚拟合集在 1120×680 使用紧凑双栏并隐藏重复说明，成员 / 封面 / 评分 / 删除等全部操作保持可见。进入合集工作区时临时隐藏右侧详情与折叠按钮，离开后恢复用户原来的详情偏好。

### 7.3 菜单、空态与文案

- 工具菜单、筛选方案、卡片右键与详情“更多”统一使用 项目菜单组件：组标题 + 细线分隔、右侧真实快捷键、勾选 / 当前标记、键盘焦点与悬浮填充一致；禁止用 QSS 或未处理的基础样式充当最终外观。工具提示不能是解释动作的唯一途径。
- **阶段 6 已实现（2026-12-22，已本地提交）**：`ui/command_registry.py` 是菜单、卡片右键、详情“更多”、命令面板与快捷键帮助的唯一命令来源；`ui/endfield_menu.py` 以 QPainter / QProxyStyle 实现上述菜单外观（34 px 行高、30 px 分组标题、预留给快捷键的固定区域、checkable 方框与右侧对勾、禁用项 tooltip 原因、当前 / 悬浮 `signal` 填充 + 四角括号，无 QSS）。`Ctrl+K` 命令面板只列非破坏性命令并按当前语言显示禁用原因；`F1` 帮助按注册表分组展示快捷键，不维护第二份列表。
- 一级导航显示的统一编号必须与快捷键一致（`01–09` 对应 `Ctrl+1–9`，或 `00–08` 对应 `Ctrl+0–8`），不得混用两套起点。
- 会打开后续对话框或需要进一步输入的动作带省略号（如“管理媒体目录…”“继续阅读…”）；直接执行的动作与状态标签不带省略号。
- 同类能力使用一致术语：`元数据完整度…` 指字段与封面覆盖情况，`文件与目录体检…` 指根目录、缺失条目、指纹与维护历史；`筛选方案 ▾` 不简写为含义不明的 `方案 ▾`。日语术语统一见 [JAPANESE_UI_TERMINOLOGY.md](JAPANESE_UI_TERMINOLOGY.md)（P2-4：温和保留常用外来语，废弃写法零命中，改 `ja.json` 后复用 RV-17 文本适配与布局守卫）。
- 顶部统计（RV-12，2026-12-25 调整）：主界面标题旁只保留一行内联字段（`TelemetryBar`，28 px 高），数字回到 `TYPE_SCALE`（11 / 13 / 15 / 18 / 24 / 30 / 38），仅非零缺失项使用小块 `signal` 填充；**所有工作区页头与「全部馆藏」保持一致**——游戏 / 番剧 / 视频 / 图片 / 声音等分类、合集、网站书签、未分类、暂不可用与筛选结果页都显示同一行整库统计带，`titleColumn`（眉题 + 标题）固定左对齐，只有空库（`total == 0`）隐藏统计带（2026-12-23 曾拍板只在「全部馆藏」显示，2026-12-25 本次改回与「全部馆藏」一致的顶部 UI，撤销该限制）。
- 空态（RV-16）：`EmptyCanvas` 只保留黄顶条与明确说明 + 下一步操作，不画十字、圆环等装饰标记；空态正文与按钮同处一个空态区域。
- 空库、空结果与无记录状态不显示无效筛选、继续入口、批量动作或零值统计；空态必须包含明确下一步主操作（首次启动优先“添加已有文件夹…”，有目录但为空时为“扫描媒体库”）。空态的正文与操作都放在同一个空态区域（`EmptyCanvas`）中。

### 7.4 交互与验收

- 新增或重排的入口要有可见键盘焦点与可读的 accessible name；颜色不能是当前项、选中态或危险操作的唯一信号。
- 动效只回应操作或状态变化：出现用短 `snap`、退出用更短的 `mech`，不做循环装饰；系统减少动态效果时直接显示终态。
- 导航、工具栏或空态改动必须在 1120×680、三语、浅 / 深主题与 100%–150% 缩放下通过布局审计，并重拍受影响截图。空库、有内容、已选中与动作禁用状态都要检查，不只检查默认有内容的一屏。

### 7.5 会话、活动与阅读器

- 窗口 / 会话记忆只恢复标准范围（窗口位置 / 大小 / 最大化，并按导航分类 / 合集页分别记忆视图模式（卡片 / 紧凑）、排序键与方向、7 列紧凑列宽与详情栏开合；旧 schema 1 自动迁移，损坏或未知版本回落默认），不恢复选中条目、滚动位置、搜索词或未保存筛选。设置中的开关默认开启；关闭后清除已存窗口与布局状态、停止保存并回到默认窗口与默认布局。
- 后台长任务在单一“活动 N”入口汇总，使用真实数量、状态和可执行的取消 / 重试；整体进度条不再同时占多排空间。回执是一条可关闭的上下文条，成功数量、跳过、失败与撤销能力必须如实显示；需要时展开失败原因分组，完成后由下一条回执替换。
- 会话内撤销只保留有限令牌（默认最新 1 条），重启后清空、无重做。仅批量手动标签、虚拟合集成员、已看完状态、有序阅读 / 观看队列（N-04，成员增删 / 排序，已落地 `8cb14f3`）与游戏完成状态切换（N-12，`game_progress` 状态，已落地 `15a5597`）；标签撤销只恢复 `origin='manual'` 行、不触碰元数据行；队列撤销只恢复队列成员与顺序，不回退阅读 / 播放进度（不触碰 `reading_positions` / `playback_positions` / `playback_completion`）；游戏状态撤销恢复切换前的状态，此前无记录时移除该行；相关领域有新写入或对象被删除 / 移出时，撤销必须明确提示冲突并拒绝覆盖。元数据批处理只提供回执与重试，不显示“撤销”；整理移动继续使用持久 `move_history`。
- 可重排文本（TXT / EPUB / DOCX）的字号以显式下拉预设 + A− / A+ 微调呈现，当前字号一直可见；PDF 是固定版式，只显示缩放，不伪装成“字号”。漫画的标准 / 沉浸模式切换不丢页、不误触翻页；沉浸模式悬浮顶栏与底部单行控制，空闲自动隐藏、移动或按键重新显示，图片占满可用画布，不强制全屏。
- 漫画阅读模式（N-02，2026-12-23 落地；含 2026-12-23 阶段 9 拍板目标规则）：底部控制行容纳上一页、页码、下一页、“选项”切角按钮（`EndfieldMenu`，四节：方向 `左 → 右` / `右 → 左（漫画）`，布局 `单页` / `双页` / `漫画双页（封面单页）`，适应 `适应高度` / `适应宽度` / `原图大小`，滚动 `Webtoon 连续纵向滚动`，当前项以 checkable action 勾选）、提示句、进度与“沉浸阅读”开关；全局默认写入 settings schema 13。**标准（非沉浸）模式控制行固定位于画布下方底部**，进出沉浸切换控制行不上下跳变（既有约定，已于 2026-12-24 阶段 9B-4 / RV-30 落地：非沉浸布局按画布、间距、控制行顺序底部停靠，进出沉浸共用同一底部锚点坐标，并同步修正后布局刷新守卫与 Webtoon 页内偏移锚点恢复使当前页 / Webtoon 锚点不丢）。**Webtoon 连续滚动固定单列从上到下排列：Webtoon 激活时方向与页面布局两组 action 禁用并附三语禁用原因 tooltip，勾选值保留为分页偏好不被误写，切回分页后按该偏好恢复生效**（2026-12-23 已确定目标规则，已于 2026-12-24 阶段 9B-5 / RV-31 落地：Webtoon 下两组 action 禁用、勾选保持分页偏好并附三语原因 tooltip，`fit` 与 Webtoon 开关可用）。双页页码显示范围（如 `1-2 / 3`），RTL 反转同组左右页与左右键语义（PageUp / PageDown 不变）。Webtoon 使用自绘 `ComicWebtoonCanvas`（`ui_font(13, 500)`、无 QSS），前三项绘制 / 缓存 / 静置规则已于 2026-12-24 阶段 9B（RV-27 / RV-28 / RV-29）落地，目标矩形描边亦于 2026-12-24 阶段 9C-2（RV-34）落地：**按目标矩形保持比例绘制**、**缓存显示尺寸图并按页数（8 页）与 `sizeInBytes()` 字节预算（128 MiB）双重上限逐出（保护严格可见页与锚点；单页超字节预算时仅画布短期持有不进长期缓存）**、**静置态无解码抖动**、**有图目标矩形外缘画 1 px `rule` token 描边**（已随 RV-34 落地：分页 `_ComicPageLabel`、Webtoon `target_rect` 与看图器 `ImageViewCanvas` 均沿实际图像目标矩形用 `widget_token(widget, "rule")` 随控件主题取色描边，看图器支持 `set_bordered(False)` 供 N-10 叠加模式关闭内框；占位框颜色仍按当前活动主题取色）；每页最多一个在途解码、损坏页显示 `reader.page_error` 占位且不阻止继续滚动；滚动锚点防抖 400 ms 更新进度，关闭保存 `scroll_ratio` 重开恢复。**标准模式底部提示句按控制行实际剩余宽度动态决定：剩余宽度足够则完整显示，略紧则右侧省略（`ElideRight`）并附完整 tooltip / `accessibleDescription`，过窄（省略后不可读）则隐藏**（2026-12-23 已确定目标规则，替代原 `< 960 px` 硬阈值；已于 2026-12-24 阶段 9B-6 / RV-32 落地：底部提示改用 `Qt.ElideRight` 的 `ElidedLabel` 作为控制行唯一弹性伸缩项（`Expanding`、stretch 1、最小宽 0），按固定兄弟控件 `max(minimumWidth, sizeHint().width())` 与未省略完整原文宽（`text_width`）算出剩余宽，剩余宽 ≥ 原文宽时完整显示、达到最小可读宽 `max(120 px, 原文宽 / 3)` 时右侧省略并设完整 `toolTip` / `accessibleDescription`、否则隐藏；剩余宽计算不依赖提示当前显隐或已省略 `sizeHint`，故无显隐震荡；纯策略函数 `comic_hint_display_mode` 位于 `ui/reader_comic_options.py`），底线是三语 880×620 最小控制行与 960×640 临界点均无裁切溢出。N-02 旧离屏截图在 `<local-evidence>/v1.17.2/n02/shots/`（其中旧 Webtoon 图暴露了原图未铺满问题；9B 修复后的四象限缩放铺满、非沉浸底部控制行与菜单禁用新证据截图已重拍于 `<local-evidence>/v1.17.2/stage9/shots/` 并人工目视核对，离屏 `audit_layout` 0 finding；RV-34 白页浅 / 深描边实拍亦已重拍于该目录）。
- 漫画阅读配置记忆（N-03，2026-12-24 已确定目标规则，已落地）：手动改一项阅读偏好默认写入当前系列覆盖并立即静默生效（该字段已有条目覆盖时改条目覆盖；无系列键写条目）；「选项」菜单新增「此作品的阅读记忆」一节，含会话态「仅对本书生效」开关、「清除本书阅读配置」「清除本系列阅读配置」与「将当前阅读设置设为全局默认」——全部复用 `EndfieldMenu` 与现有切角控件，不新增打断阅读的弹窗，不新增设置页控件。覆盖只保存被改过的字段（稀疏 JSON），未改字段继续跟随上层；读取顺序为条目覆盖 > 系列覆盖 > 全局默认；全局默认仍存 settings schema 13 的五项键。`series_key` 由条目标题（空时回落名称）经 NFKC、去尾部卷 / 话标记、折叠空白与 `casefold()` 推导（不取目录路径）；无 `item_id` 的散开文件仅本次会话生效、不写库不改全局默认；坏 JSON 回落默认且可经菜单清除。
- 多图对比（N-10，2026-12-25 落地）：只读对话框承载 2–4 张图片，标题显示文件名与尺寸；顶部「并排 / 叠加滑块 / 差异」三模式（快捷键 1 / 2 / 3），叠加与差异模式的信息行显示参照 A 与当前对比对象 B（左右方向键或图标按钮在 2–4 项间循环）；缩放与平移在所有可见画布同步（`ImageViewCanvas.view_changed` + `apply_view`，支持 Ctrl+滚轮、拖动、Ctrl+0 适应窗口、Ctrl+1 实际大小）；叠加模式前后两块画布关闭内框（`set_bordered(False)`），`[` / `]` 移动滑块；差异模式按通道绝对差绘制；不写文件、关闭时取消在途解码；复用 `viewer_icons` 图标按钮与切角按钮，720×600 最小尺寸下 2–4 格并排三语双主题无布局溢出。
- 游戏大屏（N-12，2026-12-25 落地）：详情页「大屏模式」打开模态全屏对话框，所有游戏按大卡片响应式网格排列（宽度 `<540` 一列、`<900` 两列、否则三列），卡片显示封面或首字占位、标题、状态徽标、最近启动与累计时长；键盘方向键 / Tab / Home / End 与手柄方向、确认 / 返回移动焦点。卡片上确认只选中，只有焦点在「启动游戏」按钮并确认才启动，绝不自动启动；「查看历史」打开既有历史对话框，Esc / 关闭退出；手柄经 XInput 轮询且不可用时静默回退键盘 / 鼠标；不修改游戏文件、不接管 Windows 快捷方式。
- 首次启动与扫描回执（N-17，2026-12-25 落地）：无根目录且无馆藏首次启动显示三步向导（欢迎与实际边界说明 → 添加 / 拖入文件夹 → 扫描结果摘要），可关闭 / 跳过；拖入或选择只填路径，未确认不写入根、不自动扫描；已有非默认根或馆藏非空时不再打扰，完成状态存本地 `data/onboarding.json`（UI 状态，不改数据库 / 设置 schema、无遥测）。非向导扫描完成经活动任务事件在主窗口底部显示不遮挡内容的可关闭回执条：新增 / 更新 / 跳过 / 失败数量与耗时、「查看活动」「打开未分类」；错误只显示脱敏摘要并留在活动 / 原日志入口。回执条顶部 3 px `signal` 黄条是该回执的 **5 秒自动关闭倒计时**（只作纯色填充、左对齐线性收缩，无圆角 / 阴影 / 渐变、不循环、不压文案，不新增文案 key）：每次回执显示（含可见状态下被新回执替换）从满格重新计时，耗尽经既有 `dismiss_requested` 自动关闭并清空回执状态，隐藏 / 手动关闭 / 切换操作即停表。
- 阅读器落地细节（阶段 5）：字号预设 14 / 17 / 20 / 24 / 28 / 32 px，与 A± 同步；PDF 缩放预设按整页 / 宽度 / 100% / 125% / 150%；漫画两模式外边距均为 8 px、标题为 18 px `readerComicTitle`，底部一条控制行容纳上一页、页码、下一页、进度与“沉浸阅读”开关；沉浸模式顶栏与控制行是自绘 `panel` + `rule` 悬浮层（不透明表面保证浅深主题文字对比），空闲 2.5 秒自动隐藏。`docs/ROADMAP.md` G4 记录比例与三语 / 150% 审计结果。

## 8. 修改与审计流程

1. 改 UI 前先读 `endfield_polish.py`、`paint_kit.py`、信息架构约定与对应对话框 / 页面；不要引入 QSS 或新硬编码字体 / 间距。
2. 必要守卫：`tests/test_theme_system.py`（`ThemeSpec` / 注册表契约、旧主题 API 兼容、禁止 UI 新增硬编码色值与主题名字面量分支、组件目录 18 组基线 0 finding 与可重复生成）、`tests/test_design_tokens.py`（U10 扩展布局 / 断点 / 动效 token、不可变与校验、迁移模块常量派生、响应式列数、目录 `layout_tokens` 快照）、`tests/test_ui_stage1_guards.py`、`tests/test_ui_typography.py`、`tests/test_ui_layout_audit.py`、`tests/test_ui_list_rows.py`、`tests/test_status_feedback.py`、`tests/test_i18n.py`；RV-17 起 `tests/ui_layout_audit.py` 还检查普通 QLabel / `WrappedLabel` 文本适配、`QTextLayout` 缺字与主题对比度（含选中 / 禁用 / 非文本）。
3. 真机多 DPI 冒烟：`scripts/ui_layout_smoke.py`（含卡片与紧凑列表的主窗口审计，`--scales 1,1.25,1.5 --lang all --themes default,dark`）；截图审计：`scripts/ui_audit_shots.py --output <dir> --lang <zh_CN|en|ja> --theme <default|dark> --quick --tag after`（真实截图需 `QT_QPA_PLATFORM=windows`、`QT_QPA_FONTDIR=$env:WINDIR\Fonts`；本机系统显示缩放已是 150% 时**不要**再叠加 `QT_SCALE_FACTOR`，否则会出现 200% 以上的失真尺寸。阶段 7 的 `docs/screenshots/` 5 张发布图来自 `<local-evidence>/stage7/shots_default_native/` 与 `shots_dark_native/`：default-light / dark 为主窗口 1280×800→1920×1200，metadata 1120×800→1680×1200，settings 1000×820→1500×1230，player 1280×760→1920×1140；阶段 8 于 2026-12-23 以同一原生 150% 方式重拍主界面并更新 `default-light.png` / `dark.png`（来源 `<local-evidence>/stage8/8d/shots_default_native/` 与 `shots_dark_native/`，反映选中操作条单行化与详情面板折行最终态；`settings.png` 重拍后与现图逐像素一致未改动，metadata / player 不受阶段 8 影响；阶段 9D 于 2026-12-24 按同一原生 150% 方式复核 5 张发布图：仅 `player.png` 因 9C-4 右侧栏「延迟 / 归零」换行与 A-B 布局变化重拍更新（来源 `<local-evidence>/v1.17.2/stage9/closeout_9d/release_native150_default/`，`player` 强制深色，`default` / `dark` 两组候选主题外观一致），`settings.png` 与候选逐像素一致未改动，`default-light` / `dark` / `metadata` 仅状态栏临时路径省略段或时间戳瞬时差异而未改动）。
4. 更新截图后检查图片清晰、文字完整、无重叠 / 裁切，并同步 README 与相关发布说明。
5. 涉及一级 / 二级导航、工具栏、选中态、空态、会话状态、活动中心或阅读器的改动，先对照本节与 ROADMAP 的 UI 计划及工作包 A–G 验收，再提交可审阅的 diff。

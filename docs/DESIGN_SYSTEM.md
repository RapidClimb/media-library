# 设计系统与界面约定

> 适用于 `src/media_library/ui/` 与所有用户可见文案。设计基线：Endfield 工业机能风的秩序感 + `refactoring-ui` 的层级 / 对比 / 间距原则；**项目既有约定优先**。

## 1. 视觉方向

- 直角 / 切角几何、细线分隔、清晰的功能分区；不做圆角卡片、投影、发光与装饰性渐变。
- 当前变体为 **archive（暖纸）**：浅色主题使用暖纸底与墨色文字，深色主题保持高对比；两套主题必须同时可读。
- **单一强调色 `signal` 只做填充**：浅色主题下禁止把 `signal` 当文字或线条；线条 / 焦点用 `trace`，状态文字 tone 只用 `ink / muted / attention`。
- **红色只留给删除 / 危险操作**；不引入彩色“成功”徽标，成功反馈复用状态行的短时淡入后清空。
- 文案简洁、动词明确，不用中间点 `·`；徽标使用 `// UPPERCASE` 同值样式。

## 2. 绘制与实现规则

- **禁止 Qt 样式表**：源码不得出现 `setStyleSheet(`、`style_for(`、`QStyleSheetStyle`。所有控件通过 `QPainter` / `QPalette` 与 `EndfieldStyle` 绘制。
- 设计系统模块分工：
  - `ui/paint_kit.py`：颜色 token、字体栈 `ui_font` / `button_font`、文本测量 `text_width` / `elide` / `elide_middle`。中文宽度必须用 `paint_kit` 测量，不用 `QFontMetrics` 直接估算。
  - `ui/theme.py`：主题切换、`set_active_theme`、`active_theme`、颜色与调色板；`apply_app_language` 切换语义字体栈。
  - `ui/endfield_style.py`：`EndfieldStyle` 自绘控件（按钮、输入框、下拉、滚动条、复选框等）；未处理内容类型必须委托 Fusion 基线，避免尺寸计算错误。
  - `ui/endfield_widgets.py` / `endfield.py`：通用自绘控件与布局辅助。
  - `ui/endfield_polish.py`：统一字体角色、标签 tone、控件调色板与空态。
  - `ui/dialog_scaffold.py`：`DialogHeader`、`EmptyState` 等对话框骨架。
  - `ui/list_rows.py`：两级行控件与 `RowWidgetDelegate`（带 `ROW_WIDGET_ROLE` 的行跳过默认文本绘制，避免文字重影）。
  - `ui/status_feedback.py`：状态行成功提示短时淡入后清空。
  - `ui/motion.py`：统一动效时长与减少动态效果策略。

## 3. 字体与排版

- 拉丁字母 / 数字 / 宽体标签使用随包 `Saira.ttf`（OFL 1.1），通过 `ui_font` / `button_font` 统一生成；含 CJK 的按钮文字使用 regular 500，避免 13px 雅黑粗体笔画粘连。
- 中文回退 Microsoft YaHei UI / Segoe UI；日语回退 Yu Gothic UI / Meiryo UI。
- 列表两级行：主行 13px / 600 `ink`，次行 11px / 400 `muted`；同级信息保持同一字号与 tone。
- 动态 `objectName` 的标签字体角色必须登记到 `endfield_polish._LABEL_FONTS`，muted 角色同时登记 `_MUTED`；不得在局部硬编码字体。
- 文本换行使用 `WrappedLabel.heightForWidth` 等带宽度约束的测量；说明小字在 150% 缩放下按可用宽度夹紧后再计算高度。

## 4. 间距与布局

- 间距只用 `SPACE_SCALE = {0, 4, 8, 12, 16, 24, 32}`；`tests/test_ui_stage1_guards.py` 会检查新增字面量。
- 主窗口最小尺寸 **1120×680**；详情主操作固定在滚动区底部 footer，确保最小窗口与 150% 缩放下同屏可见。
- 对话框使用统一 `DialogHeader`（标题 / 说明 / 主操作）与 `EmptyState`；空态文案必须在最小对话框宽度与三语下完整换行。
- 列表 / 表单在三种语言下都不能因文案变长而截断主操作；固定宽度的输入 / 下拉需设置合理最小宽度。

## 5. 主题、语言与高 DPI

- 三语：`zh_CN` / `en` / `ja`，键集合与占位符完全一致（各 1,699 keys）；测试会检查英文无 CJK、徽标同值、键完整性。
- 两主题：`default`（浅色 archive）/ `dark`。`docs/screenshots/` 的主图必须来自真实重拍；深色与浅色截图必须哈希不同并目视确认。
- 高 DPI：真机检查 100% / 125% / 150% × 三语；离屏布局审计覆盖 3 窗口尺寸 × 3 语言。视觉改动必须覆盖最小窗口、最大文本长度和 150% 缩放。
- 动效只用于直接响应用户操作或状态变化（选中行位移、短擦除等），不循环；`reduce_motion_requested()` 为真时直接跳到终态（测试可用 `MEDIA_LIBRARY_REDUCE_MOTION=1`）。

## 6. 组件语义

- **按钮角色**：主操作、次操作、危险操作（红色仅用于危险 / 删除），同一区域只保留一个主操作。
- **选择与详情**：评分 / 收藏等就地更新详情，不重载列表、不丢失选中；列表刷新必须保留当前选中键与滚动位置。
- **状态反馈**：普通成功使用 `status_feedback` 短时淡入清空；错误留在可读位置并说明下一步。
- **只读能力**：重复 / 相似 / 磁盘统计等只读工具不提供删除或移动按钮，界面文案明确“只读参考”。

## 7. 修改与审计流程

1. 改 UI 前先读 `endfield_polish.py`、`paint_kit.py` 与对应对话框 / 页面；不要引入 QSS 或新硬编码字体 / 间距。
2. 必要守卫：`tests/test_ui_stage1_guards.py`、`tests/test_ui_typography.py`、`tests/test_ui_layout_audit.py`、`tests/test_ui_list_rows.py`、`tests/test_status_feedback.py`。
3. 真机多 DPI 冒烟：`scripts/ui_layout_smoke.py`；截图审计：`scripts/ui_audit_shots.py --output <dir> --lang <zh_CN|en|ja> --theme <default|dark> --quick --tag after`（真实截图需 `QT_QPA_PLATFORM=windows`、`QT_QPA_FONTDIR=C:\Windows\Fonts`）。
4. 更新截图后检查图片清晰、文字完整、无重叠 / 裁切，并同步 README 与相关发布说明。
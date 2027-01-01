# 交互与视觉规范入口

> 本文件是 `workflow-kit` 要求的交互与视觉规范入口；**本项目的唯一权威规范是 [DESIGN_SYSTEM.md](architecture/DESIGN_SYSTEM.md)**。
> 本文件只作指针，不复制设计系统内容，也不另立第二套规则。

- 设计 tokens、主题、字体、间距、圆角、尺寸、动态效果与共享组件：见 [DESIGN_SYSTEM.md](architecture/DESIGN_SYSTEM.md)。
- 交互模式、快捷键、空态 / 错误态、撤销和窗口尺寸：见 [DESIGN_SYSTEM.md](architecture/DESIGN_SYSTEM.md) §7。
- 视觉与布局审计：先运行 `pwsh -NoProfile -File .\scripts\workflow\check-workflow.ps1 -ProjectRoot .`，再按 `CONTRIBUTING.md` 的 UI 规则执行布局和截图验证。
- 任意 UI 变更都先更新 `DESIGN_SYSTEM.md`、tokens 和共享组件，再改页面；不得在本文件、页面或单个对话框中另起一套样式。

新增或调整规范时只修改 `docs/architecture/DESIGN_SYSTEM.md` 及其相关测试；如果希望把规范的权威内容迁回本文件，需要先由 Owner 决定并完成一次单独的方案评估。

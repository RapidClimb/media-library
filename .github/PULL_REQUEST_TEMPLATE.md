## 改了什么

<!-- 简要说明改动内容。 -->

## 为什么

<!-- 解决的问题、用户影响或背景。 -->

## 验证

- [ ] 相关测试已运行：
- [ ] `pwsh -NoProfile -File .\scripts\workflow\check-workflow.ps1 -ProjectRoot .` 通过（含文档检查）
- [ ] 涉及 PowerShell 的改动只使用 PowerShell 7（`pwsh`）
- [ ] `python scripts/check_release.py` 通过
- [ ] `python scripts/check_repo_hygiene.py` 通过
- [ ] 文档已同步（`docs/STATUS.md`、受影响链接 / 截图）
- [ ] 未提交 `.local/`、真实媒体、日志、凭据或缓存

## 风险与回滚

<!-- 兼容性影响、已知限制或回滚方式。 -->

## 发布检查

- [ ] 本 PR 未提升版本号，除非明确授权并进行发布准备
- [ ] 未修改已发布 tag / Release / 资产
- [ ] UI 改动附上更新后的截图与布局验证结果（如适用）

# 代码签名评估（v1.16.0）

> 状态：**仅评估，尚未购买证书、尚未接入签名**。本文件是工程评估，不构成法律、采购或安全认证意见；价格、资格与政策以签发机构和 Microsoft 官方页面为准（评估时间：2026-12）。

## 当前状态

- 公开的安装器 `MediaLibrary-Setup-*.exe`、便携包内的 `app\MediaLibrary.exe` 与 `app\libmpv\libmpv-2.dll` 均**未签名**。
- Windows SmartScreen 可能对首次下载的安装器显示「Windows 已保护你的电脑 / 未知发布者」。这是未签名分发的正常结果，项目不会绕过高风险提示。
- 发行方式：GitHub Releases 同时提供安装器、便携 zip 与 `SHA256SUMS.txt`；README / Release 说明提示用户核对 SHA-256。校验和只能证明下载文件与发布者提供的清单一致，不能替代签名带来的发布者身份声明。
- 签名需要自有的代码签名证书与私钥。自签名证书不会建立 SmartScreen 声誉，不适合公开分发。

## 可选方案

| 方案 | 说明 | 大致成本（以官方报价为准） | SmartScreen / 信任 | 接入与维护 |
|---|---|---|---|---|
| **OV 代码签名证书** | 组织验证（Organization Validation）；2023 年起主流 CA 的代码签名私钥需存放在硬件令牌 / 云 HSM 中，不能只导出成 PFX 文件 | 约 US$200–500/年，常见 OV 更高 | 可显示已验证发布者；声誉仍需逐步积累，不能保证首次下载立即无提示 | 需要令牌或云签名服务；CI 签名需要额外步骤与密钥保管 |
| **EV 代码签名证书** | 扩展验证（Extended Validation），身份核验更严格，通常同样使用硬件令牌 / 云 HSM | 约 US$300–700/年 | 历史上更有利于快速建立 SmartScreen 信任，但 Microsoft 的策略会调整，应以当前官方说明为准 | 成本与身份核验成本最高 |
| **Azure Trusted Signing（Microsoft）** | 微软托管的云签名服务，按订阅计费，支持 CI 中的无令牌签名；需要完成组织 / 身份验证并满足资格要求 | 约 US$10/月起（另有包含基础签名次数的档位，以官网为准） | 由受信任的 Microsoft 服务签名，展示发布者名称需完成验证 | 需要 Azure 订阅、身份验证与 CI 凭据配置；个人 / 新组织资格可能不满足 |
| **开源免费 / 优惠计划**（SignPath Foundation、Certum 开源代码签名等） | 面向符合条件的开源项目提供免费或低价代码签名，需要项目审核、公开仓库与持续维护承诺 | 免费至约 €100/年 | 取决于签发证书与 SmartScreen 声誉；审核不是自动通过 | 申请周期、资格条件与年度复审；私钥托管在服务商 |
| **自签名证书** | 自行生成证书 | 0 | **无效**：不建立可信发布者身份，不能减少 SmartScreen 警告 | 不建议用于公开分发 |

> 备注：证书价格、验证流程、SmartScreen 行为与云签名计划均可能变化；采购前请向 CA / Microsoft 确认。

## 建议

1. **短期（v1.16.0 及随后的几个版本）**：保持未签名，继续在 Release 页面提供 `SHA256SUMS.txt`，并在 README / Release 说明中明确说明未签名与 SmartScreen 提示；不把签名说成已经完成。
2. **若计划长期公开发布并愿意投入**：优先评估 **Azure Trusted Signing** 或面向开源的免费签名计划。它们在 CI 中更易维护，且不需要把硬件令牌接到构建机；先确认资格、身份核验周期与费用，再决定。
3. **仅在需要尽快建立 SmartScreen 声誉且预算充足时**才考虑 EV 证书；否则 OV 证书即可满足发布者身份声明。
4. 不论选择哪种方案，都保留 `SHA256SUMS.txt`：签名保护可执行文件，校验和帮助用户核对下载完整性，两者互补。

## 未来接入清单（尚未实施）

如果决定签名，需要同时完成以下工作（本轮未修改构建流程）：

- 在 `packaging/build.ps1` 增加可选的签名参数（例如证书主题 / 指纹或 Azure Trusted Signing 配置），默认保持未签名行为。
- 用 Windows SDK `signtool.exe` 对自有可执行文件签名，建议使用 SHA-256 摘要与可信时间戳（RFC 3161 / `/tr` + `/td sha256`）：
  - 先签 `dist\MediaLibrary\MediaLibrary.exe`（以及 PyInstaller 需要签名的自有文件），
  - 再让 Inno Setup 编译安装器，然后单独对 `dist\installer\MediaLibrary-Setup-<version>.exe` 签名。
- **不要**用自有证书重签第三方二进制（libmpv / Qt / PySide6 等）；第三方许可与签名状态见 [THIRD_PARTY.md](THIRD_PARTY.md)。
- 签名必须发生在生成 `SHA256SUMS.txt` **之前**；发布脚本的哈希与 GitHub asset digest 校验会自动覆盖签名后的产物。
- 凭据只放在构建机 / CI 的秘密存储中，不进入仓库、`.local/`、日志或截图；签名失败应中止构建或明确降级为未签名，不得静默替换。
- 在上传前用 `Get-AuthenticodeSignature` / `signtool verify /pa /v` 验证状态为 `Valid`，并在 `docs/PACKAGING.md` 与每个 Release 的说明中写明签名状态与证书主体。
- 在 CI（`.github/workflows/ci.yml`）中不要自动使用签名密钥运行 PR 构建；只在受保护的分支 / 发布任务中使用。

## 本轮结论

当前没有可用于发布的代码签名证书，因此 v1.16.0 **不启用签名**，仅交付本评估文档与 `SHA256SUMS.txt` 自动生成流程。待维护者确认预算、证书类型与身份验证方式后，再按上面的清单接入。

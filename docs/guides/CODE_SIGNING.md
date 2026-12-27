# 代码签名评估

> 状态：**仅评估，尚未购买证书、尚未接入签名**（v1.16.0 评估，v1.17.0 复核；**v1.17.1 维护者决定继续不签名**，发布不要求签名）。本文是工程评估，不构成法律、采购或安全认证意见；价格与政策以签发机构和 Microsoft 官方页面为准。

## 当前状态

- **v1.17.1（2026-12-22 决定）**：不引入代码签名，不修改 `packaging/build.ps1` / `scripts/release.ps1` 的签名流程，`release.ps1 -Publish` 不要求签名；候选与后续发布产物保持未签名。若未来重新评估，优先考察面向开源项目的 SignPath Foundation（免费，发布者显示为基金会）或 OV 证书。
- 公开的 `MediaLibrary-Setup-*.exe`、便携包中的 `app\MediaLibrary.exe` 与 `libmpv-2.dll` 均未签名；SmartScreen 可能提示“未知发布者”，项目不绕过提示。
- Release 同时提供安装器、便携 zip 与 `SHA256SUMS.txt`；应用内「检查更新…」展示资产 SHA-256。**校验和只证明下载内容与清单一致，不声明发布者身份，不能替代代码签名。**
- 自签名证书不会建立 SmartScreen 声誉，不适合公开分发。

## 可选方案

| 方案 | 大致成本（以官方为准） | SmartScreen / 信任 | 接入与维护 |
|---|---|---|---|
| OV 代码签名证书 | 约 US$200–500/年 | 可显示已验证发布者；声誉需积累 | 主流 CA 要求硬件令牌 / 云 HSM；CI 需额外步骤与密钥保管 |
| EV 代码签名证书 | 约 US$300–700/年 | 历史上更利于快速建立信任，策略可能变化 | 身份核验与成本最高 |
| Azure Trusted Signing | 约 US$10/月起 | Microsoft 托管签名，需完成身份验证 | 需 Azure 订阅与 CI 凭据；个人 / 新组织可能不满足资格 |
| 开源免费 / 优惠计划（SignPath Foundation、Certum 等） | 免费至约 €100/年 | 取决于证书与声誉 | 需项目审核、公开仓库与持续维护；私钥由服务商托管 |
| 自签名 | 0 | 无效，不建立可信身份 | 不建议公开分发 |

## 建议

1. **短期**：保持未签名，在 Release 与 README 明示未签名和 SmartScreen 提示，继续提供 `SHA256SUMS.txt`；不要把签名说成已完成。
2. **长期公开发布且愿意投入**：优先评估面向开源项目的 SignPath Foundation 等免费签名计划，其次再评估 Azure Trusted Signing 或商业 OV 证书；预算充足且急需声誉时再考虑 EV。注意 SignPath Foundation 证书发布者显示为基金会，Azure Trusted Signing 个人资格与地区受限。
3. 无论哪种方案都保留 `SHA256SUMS.txt`，两者互补。

## 未来接入清单（尚未实施）

- 在 `packaging/build.ps1` 增加可选签名参数，默认保持未签名行为；签名失败应中止构建或明确降级，不得静默替换。
- 用 Windows SDK `signtool.exe` 签名自有文件（SHA-256 + 可信时间戳）：先签 `MediaLibrary.exe` 等自有可执行文件，再编译安装器并签 `MediaLibrary-Setup-<version>.exe`。
- **不要**用自有证书重签第三方二进制（libmpv / Qt / PySide6 / Pillow 插件原生库）。
- 签名必须发生在生成 `SHA256SUMS.txt` **之前**；发布脚本的哈希与 GitHub asset digest 校验会覆盖签名后产物。
- 凭据只放在构建机 / CI 秘密存储，不进入仓库、`.local/`、日志或截图；PR 构建不使用签名密钥。
- 上传前用 `Get-AuthenticodeSignature` / `signtool verify /pa /v` 验证 `Valid`，并在 `PACKAGING.md` 与 Release 说明写明签名状态与证书主体。

## v1.17.0 复核

- 仍未取得证书，构建流程未接入签名，也未引入自签名或绕过 SmartScreen 的做法。
- 应用内「检查更新…」只在点击后读取 GitHub Releases 公开元数据与资产 SHA-256（优先 API asset `digest`，其次 `SHA256SUMS.txt`），不下载安装，也不能替代代码签名。
- `packaging/build.ps1` 已复制 Pillow 插件许可文本到 `app\licenses\`；第三方许可来源见 [THIRD_PARTY.md](../reference/THIRD_PARTY.md)。

## v1.17.1 复核

- 维护者评估后决定 **v1.17.1 不签名**；不采购证书、不接入 SignPath / Azure / signtool，也不使用自签名替代。构建脚本与发布脚本保持未签名行为，`SHA256SUMS.txt` 继续作为完整性校验。
- 本轮曾实现过可选签名方案并在工作树中撤回，最终代码不含签名参数；后续版本若改变决定，可按上文“未来接入清单”重新实施，并同步发布说明与测试守卫。

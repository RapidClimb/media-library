# DLsite 边界验证记录（阶段 6）

日期：2026-12-15

## 结论

阶段 6 **不启用 DLsite 商品页面的自动读取或抓取**。当前启用的 DLsite 能力仅限本地识别：

- 从条目名称 / 文件名或用户粘贴的文本、DLsite 作品链接中识别 6–8 位 `RJ` 作品编号；
- 生成候选并给出 0–100 的置信度（用户显式输入编号 / 链接 = 100；仅条目名称含编号 = 95）；
- 由用户手动确认后绑定来源，并保存一个规范化作品链接；
- 标题、原文标题、作者 / 社团、发售日期、简介等商品字段由用户手动录入。

本阶段没有任何 DLsite 账号、Cookie、登录、验证码或年龄确认逻辑，也没有调用非官方内部接口。`DlsiteProvider.find_candidates()` 不执行网络请求。

## 开工时的可访问性与条款核验

2026-12-15 从当前开发机做了低频、未登录的公开页面访问测试：

| 请求 | 结果 |
|---|---|
| `GET https://www.dlsite.com/robots.txt`（自定义 User-Agent、20 秒超时） | 连接超时（curl exit 28），未收到响应体 |
| `HEAD https://www.dlsite.com/maniax/`（同上） | 连接超时，未收到响应头 |
| 通过外部抓取工具读取上述 `robots.txt` | 超时，未得到内容 |

因此本机未能读取 DLsite 的 robots.txt 或官方利用条款，也未完成对公开页面可访问性的核验。同时，公开检索到的第三方资料多次指出：DLsite 没有面向普通用户的官方公开商品数据 API；R18 楼层通常会显示成人向入室确认，部分内容可能需要登录。以上为间接资料，不能替代对官方条款的最终确认。

基于“公开页面读取仅在开工后验证可访问性和条款后决定”的约定，**在可访问性和条款没有得到可靠确认之前，不把页面读取、自动匹配商品字段、下载封面等能力放进程序**。这符合宁可少做也不在边界不清时自动访问的原则。

## 本阶段实际实现

- `src/media_library/metadata/providers.py` 的 `DlsiteProvider`：
  - `configured = True`、`identify_only = True`、`online_lookup_enabled = False`；
  - 只做正则编号识别与链接构造，没有 HTTP 客户端；
  - 候选不携带标题、社团、日期、简介、封面等字段。
- `MetadataMatcher` 的结果按置信度降序排序、按 `(provider_id, provider_item_id)` 去重；单个提供方出错时只记录日志，不影响其他提供方。
- `IGDB`、`Steam`、`Bangumi`、`TMDB` 以未配置的 `PlaceholderProvider` 注册，保留接口但没有 API 凭据或网络代码。
- 元数据绑定与字段写入由用户确认触发：手动保存、选择候选后点“绑定所选候选”、解除绑定。没有自动应用候选的路径。
- 所有元数据只保存在本机 `data\library.db`；不修改文件名、路径或媒体文件，不上传任何数据。

## 以后若要启用 DLsite 在线读取，需要重新确认

1. 能否访问官方 robots.txt 与相关利用条款，并确认低频、用户触发的个人元数据读取不被禁止；
2. 先用**不需要登录、年龄确认或验证码**的公开页面确认响应、页面结构与稳定性；
3. 只做用户主动触发、单条、限速和本地缓存的请求；请求失败或遇到以下情况立即停止并由用户手动填写：
   - 重定向到登录页、年龄确认 / 入室确认页；
   - HTTP 401 / 403 / 429、验证码、挑战或异常流量提示；
   - 页面内容不明确或被阻止访问。
4. 不使用 DLsite 普通账号作为 API 凭据，不尝试绕过任何访问控制，不接入非官方内部接口。
5. 记录新的边界验证结果后再决定是否启用，并同步更新本文件。

## 相关实现与测试

- 提供方与匹配：`tests/test_metadata_providers.py`
- 手动字段、来源绑定与有效标题：`tests/test_metadata.py`
- 元数据对话框与主窗口集成：`tests/test_metadata_ui.py`
- 总测试数：79（阶段 6 完成时）

## v1.2.0 更新（2026-12-15）：仅新增条目的自动元数据

- 用户在 v1.1.0 验收后明确要求“仿照 Playnite 插件 Mysterken/DLsiteMetadata，仅查询新增的游戏、音声、番剧，其他不查，仅查询匹配的 RJ 号”，并指定字段为标题、社团 / 作者、发售日、简介、标签、封面。该指令取代阶段 6 的“完全不联网”默认。
- 实现独立于对话框的 `metadata.dlsite_online.DlsiteOnlineClient` / `metadata.dlsite_sync.DlsiteMetadataSync`，参考 Mysterken/DLsiteMetadata v1.17（MIT）：
  - 请求 DLsite 前端自身使用的 `https://www.dlsite.com/api/product/{site}/fetchProduct/{RJ}?product_id={RJ}&product_type=work&locale=ja_JP`，初始 `site=maniax`，若 `meta.code=400` 且返回 `correct.site_id` 则重试一次；响应 `product_id` 必须与请求 RJ 一致。
  - 请求头为插件的浏览器 User-Agent 与非账号 Cookie `locale=ja_JP; loginchecked=1`（不读取 / 不复用浏览器 Cookie、不使用账号登录态、不保存密码）；只请求该 DLsite 商品接口与封面 CDN，不调用其他服务。
  - 只对 `ScanReport.new_item_ids`（本次扫描新插入行）中分类为 `games` / `anime` / `voice`、`title` / `name` 中恰好有一个 `RJ` + 6–8 位编号、且尚无来源绑定的条目发起请求；视频 / 图片 / 书签 / 待整理、已有条目、多个 RJ、无 RJ 的条目都不查询。扫描不再重复查询已存在的条目。
  - 请求串行，包含换站重试在内任意两次请求至少间隔 **10 秒**（`DLSITE_MIN_INTERVAL_SECONDS = 10.0`，参考第三方 robots 快照 `Crawl-delay: 10`）；HTTP 403 / 429、`hiddenByCountry` 或 404 停止 / 跳过；遇到 403 / 429 停止整批。不做后台定时枚举、不抓列表、不解析游戏搜索页。
  - 写入 `work_name` → `title`、`maker.maker_name` → `creator`、`release_date` → JST 日期、`introductions` / description → 纯文本简介（≤6000 字）、`genres` → 元数据标签（新 kind `dlsite_genres`）、`image_main` → 本地 JPEG 封面缓存；保留手动字段、手动标签和用户已有标签的 kind / 颜色。
- **仍没有做的边界**：没有做插件里的 Nuxt 页面兜底（接口技术性失败只记失败，不再额外请求 HTML）；没有用 `PlayAPI`、登录、购买历史或下载内容；没有绕过验证码或年龄确认流程（仅使用插件同款 `loginchecked=1` 声明 Cookie）；没有凭据输入。
- **网络验证记录**：本机（与阶段 6 相同直连环境）对 `https://www.dlsite.com/api/product/maniax/fetchProduct/RJ294126?...` 的请求 20 秒超时，无 HTTP 响应；另一个工具通道也超时。因此没有在本机完成真实在线验证；实现与解析使用 Mysterken/DLsiteMetadata 仓库 MIT 许可的录制响应 fixture（`tests/fixtures/dlsite/`，7 个）离线测试。后续在能访问 DLsite 的网络（必要时使用系统代理或 `HTTPS_PROXY`）复验前，不要把在线抓取称为“真实环境已验证”。
- 相关实现：`src/media_library/metadata/dlsite_online.py`、`dlsite_sync.py`、`covers.py`；自动触发在 `ui/main_window.py` 扫描完成后；测试 `tests/test_dlsite_online.py`、`test_dlsite_sync.py`、`test_dlsite_ui.py`；界面与真实媒体文件仍不被修改。

## v1.2.1 更新（2026-12-15）：取消自动触发，改为用户点击

- 用户要求取消自动获取，因此 `MainWindow._on_scan_finished()` **不再**自动调用 metadata sync；扫描只索引并刷新按钮计数。所有联网请求都来自明确点击：详情“重新获取”（当前单条）、工具栏“获取新媒体（N）”（尚无 provider 元数据字段的符合条件条目，含新入库 / 之前失败 / 仅本地编号绑定）、工具栏“全量获取（N）”（全部符合分类 + 单 RJ 条目，确认后执行）。获取时主窗口显示“正在获取：RJ…（done/total）”进度条。
- 原有边界继续有效：仅游戏 / 番剧 / 音声、仅顶层条目 title/name 中恰好一个 RJ、串行请求且间隔 ≥10 秒、403/429 立即停止整批、仅插件同款 `locale` / `loginchecked=1` 非账号 Cookie、不使用浏览器会话、不解析搜索页、无 Nuxt 兜底、无其他元数据来源。
- 本机网络记录更新：系统代理开启后（FlClashCore 127.0.0.1:7890）新 Python 进程单次请求 `RJ01123467` 成功返回全部字段；旧运行进程在代理生效前 cached 直连 opener 而超时。实际 UI 的自动获取未用 CUA 完整点验，由 fixture / 假客户端测试与真实客户端单次请求覆盖。

## v1.2.2 更新（2026-12-15）：改用公开只读 API 与内代理

- 用户反馈“浏览器能打开、应用最后几行是目标计算机积极拒绝”，要求设置内代理并换一个链接 DL 的方案。因此不再直接请求 DLsite 的 `fetchProduct` / 商品页：
  - 元数据源改为 **`https://dlsite.null-base.com/v1/works/{RJ}`**（公开只读的社区 API；默认 maniax，404 时尝试 `?site=home`；`id` 必须与请求 RJ 相同）。映射 title / circle.name / releaseDate / description / genres / images.main / url / workType。
  - `DlsiteOnlineClient` 不再用全局 opener 缓存代理：每次请求动态读取 `getproxies()`（系统代理）并 `build_opener(ProxyHandler(...))`；`proxy` 参数或环境变量 `MEDIA_LIBRARY_METADATA_PROXY` 可指定内代理（`http://127.0.0.1:7890`；`none/direct/off` 关闭）。封面从 `images.main`（img.dlsite.jp）用同一代理感知 opener 下载；API 请求不带 Cookie。
  - 原 v1.2.0 / v1.2.1 的仅分类 / 单 RJ / 手动获取 / 进度条 / 10 秒间隔 / 403-429 停止 / 不覆盖手动字段与标签全部保留。
- **本机实测**：系统代理 127.0.0.1:7890 + 内代理动态读取时，三条测试 `RJ01123467`（0.45s，8 标签，封面 236,442 B 0.65s）、`RJ01124502`（0.70s，8 标签）、`RJ315852`（0.88s，5 标签）均成功返回标题 / 社团 / 发售日 / 简介 / 标签 / 封面。真实请求只发往 null-base API 与 img.dlsite.jp；未再直连 DLsite `fetchProduct`。
- **数据源限制**：null-base 是个人运行的免费社区服务（非官方、无 SLA）；简介是商品 `description`（比插件完整 `introductions` 短）；作者只能取 `circle.name`，不提供声优 / 画师细分；失败时不会自动回退直连 DLsite。

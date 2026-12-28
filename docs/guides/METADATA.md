# 元数据、来源与 Provider 指南

> 覆盖来源、字段优先级、DLsite 边界、标签类型、Provider 接入步骤与安全要求。

## 1. 核心原则

1. **只返回候选**：Provider 不写数据库、不改媒体文件、不在搜索阶段下载封面、不自动绑定；只有用户选择候选并点击绑定后才写入。
2. **不隐式联网**：打开元数据对话框、扫描、启动或改设置都不查询 Provider；查询只由用户点击（或明确启动批量匹配）触发。
3. **手动字段优先**：有效元数据按字段合并，优先级 `手动 > 本地只读 > Provider > 占位`；Provider 不能覆盖手动或本地值。
4. **来源可开关**：在线来源在「设置 → 在线来源」单独启用 / 停用；停用后不出现在下拉与“全部在线来源”，显式指定也不请求。
5. **凭据不落盘、不入日志**：仅来自 Windows 凭据管理器（TMDB target `MediaLibrary/tmdb-api-key`，自定义代理认证 target `MediaLibrary/proxy-credentials`）或环境变量，不写入 `data/config.json`、完整备份、日志、错误消息、测试或截图；代理 URL 本身脱敏保存，运行时才组装认证信息。

## 2. 模块与数据流

| 模块 | 职责 |
|---|---|
| `metadata/models.py` | `MetadataQuery`、`MetadataCandidate`、`MetadataLink`、`EffectiveMetadata`、字段长度上限 |
| `metadata/providers.py` | `MetadataProvider` 协议、`ProviderStatus`、`provider_available()`、`DlsiteProvider`、`PlaceholderProvider`、Registry / Matcher、RJ 编号识别 |
| `metadata/online_sources.py` | `OnlineMetadataProvider` 基类（限速、HTTP、代理、缓存、封面）与 Steam / Bangumi / VNDB / TMDB；`online_registry()` 装配 |
| `metadata/cache.py` / `online_cache.py` | 持久 SQLite 候选缓存（7 天 TTL，键为来源 + 归一化关键词 + 类别 + 语言，不含凭据）；设置页可查看 / 清除 |
| `metadata/covers.py` | 封面校验与缓存：来源封面转 JPEG（≤640px）保存到 `data/covers`；优先级 `手动 > 来源 > 本地 > 占位` |
| `metadata/service.py` | 手动字段、候选绑定、有效字段合并、本地候选确认 |
| `metadata/local_sources.py` / `local_service.py` / `derivation.py` | 本地只读解析、候选探测 / 写入、文件名 / 目录正则派生规则 |
| `metadata/dlsite_online.py` / `dlsite_sync.py` | DLsite 公开只读 API 客户端与手动同步任务 |
| `ui/metadata_dialog.py` / `metadata_batch_dialog.py` | 单条与批量（最多 30 条）候选查询 / 绑定；在线来源走后台线程 |
| `settings.py` | `ONLINE_METADATA_SOURCE_IDS`、`online_metadata_sources`、代理设置、凭据字段 |

`MetadataMatcher.search()` 汇总候选，按 `(provider_id, provider_item_id)` 去重、按 `(-confidence, provider_id, provider_item_id)` 排序，单 Provider 故障隔离；`search_partial()` 返回候选与错误映射，用于“全部在线来源”部分失败提示。

## 3. 数据契约

- **`MetadataQuery`**：`item_title`、`item_name`、`text`（用户输入，空时回退条目标题）、`category`、`language`（界面语言，仅用于响应语言）。只读，字段都可能为空。
- **`MetadataCandidate`**：`provider_id`、`provider_item_id` 非空；`confidence` 为 0–100 整数（拒绝 bool）；`source_url` / `cover_url` 只允许 http/https；字段包括 `title`、`original_title`、`creator`、`release_date`、`description`、`artists`、`voice_actors`。`name_confidence()`：完全匹配 92、包含 80、模糊最高 75（下限 20）。
- **字段上限**：`title / original_title / creator / artists / voice_actors` 300 字符，`release_date` 100 字符，`description` 6000 字符；`_candidate()` 自动清洗空白并截断。
- **Provider 协议**：`provider_id`（稳定小写，绝不复用或重命名）、`display_name`、`online_lookup_enabled`、`identify_only`、`configured` 属性、`find_candidates(query)`；`provider_available()` = `configured` 且 `source_enabled`（无该属性视为启用）。
- **状态**：`ProviderStatus.state` ∈ `disabled / unconfigured / identify_only / online / configured`，对话框按 `metadata.provider.<state>` 显示。

## 4. 当前内置来源

| 来源 | 模式 | 接口 / 行为 | 字段与备注 |
|---|---|---|---|
| `dlsite`（本地识别） | 仅识别 | 正则提取 6–8 位 `RJ` 编号，生成本地规范化链接，无网络 | 用户输入编号 / 链接置信度 100，条目名含编号 95；不含商品字段 |
| DLsite 在线同步 | 手动，经公开只读社区 API | `GET https://dlsite.null-base.com/v1/works/{RJ}`，默认 maniax，404 时尝试 `?site=home`；`id` 必须匹配 | title / circle.name / releaseDate / description / genres / images.main / url；请求串行间隔 ≥10 秒；403 / 429 停止整批；不自动回退直连 DLsite |
| `steam` | 在线，无需 key | Store `storesearch` → 前 4 个结果取 `appdetails` | 开发商 / 发行商→creator、发售日、清洗 HTML 简介、header image 封面；只按名称搜索，不读本地 VDF、不登录 |
| `bangumi` | 在线，无需 key | `search/subject` + `v0/subjects/<id>`；类别映射 games→4、anime→2、voice→3、videos→6 | `name_cn` 优先为 title，原名进入 original_title；infobox 映射创作者 / 画师 / 声优 |
| `vndb` | 在线，无需 key | Kana API `POST /vn`，最多 4 条 | title / alttitle / released / description / developers / image |
| `tmdb` | 在线，可选凭据 | `search/multi`；v3 API Key 走查询参数，v4 Token 走 `Authorization: Bearer` | 凭据顺序：环境变量 `MEDIA_LIBRARY_TMDB_API_KEY` / `MEDIA_LIBRARY_TMDB_ACCESS_TOKEN` → Windows 凭据管理器；未配置或停用不发请求 |
| `igdb` 等 | 占位 | `PlaceholderProvider`，`configured=False` | 保留接口位置，不申请凭据 |

### 在线查询通用行为

- 只用标准库 `urllib`；`OnlineMetadataProvider._request_json()` 统一加 `User-Agent`、读取当前代理、12 秒超时、4 MiB 响应上限、每次请求间隔 ≥0.8–0.9 秒，并转换 `SourceFetchError`；错误只保留异常类型，不回显 URL / 原始异常，避免泄露 `api_key`。
- 代理每次请求动态读取设置（系统代理 / 不使用 / 自定义；`MEDIA_LIBRARY_METADATA_PROXY` 优先），自定义代理凭据从 Windows 凭据管理器读取并在请求时组装；保存后立即生效。实际经 HTTPS 代理的请求由代理解析目标域名；直连以及被 `NO_PROXY` / 系统代理绕过规则排除的请求，仍由 `metadata/url_safety.py` 校验本地解析得到的地址全部为公网地址。
- 在线查询结果进入内存 TTL 缓存与 SQLite 持久缓存（7 天），不写入 DLsite 30 天作品缓存，不混入自动绑定队列。
- 批量匹配一次最多 30 条，后台线程，逐条手动绑定；自动批量 / 自动绑定不做。

## 5. DLsite 边界与历史

- **阶段 6（v1.0 前）**：开发机访问 DLsite `robots.txt` / `/maniax/` 超时，无法确认页面可访问性与条款，因此不启用页面抓取；只做本地 RJ 识别与手动录入。
- **v1.2.0**：曾尝试商品内部 `fetchProduct` 接口按新条目自动抓取；v1.2.1 取消自动触发，改为「获取新媒体 / 全量获取 / 重新获取」手动按钮 + 进度条。
- **v1.2.2 起（当前）**：改用公开只读社区 API `https://dlsite.null-base.com/v1/works/{RJ}`；每次请求动态构建代理 opener；不再直连 DLsite 商品接口，请求不带 Cookie。
- **适用范围**：仅 `games` / `anime` / `voice` 分类、顶层 `title` / `name` 恰好一个 RJ 编号的条目；视频 / 图片 / 书签 / 待整理、已有条目、多个或无 RJ 不查询；扫描不自动触发任何请求。
- **节流与停止**：请求串行，任意两次请求间隔 ≥10 秒；403 / 429 立即停止整批；404 尝试 `site=home` 后仍失败记为不可用；不重试、不解析 HTML、不绕过验证码 / 年龄确认。
- **写入规则**：标题、社团（`circle.name`）、发售日、纯文本简介（≤6000 字）、`genres` 作为 `origin='metadata'` 的 `dlsite_genres` 标签、封面转 JPEG 保存到 `data/covers`；手动字段与手动标签永远保留。
- **限制**：null-base 为个人运行的免费社区服务，非官方、无 SLA；简介比 DLsite 完整介绍短；不提供声优 / 画师细分；失败不回退直连 DLsite。

## 6. 本地元数据与派生规则

- 只读取条目目录**顶层**文件，不递归子目录：NFO、ComicInfo.xml、EPUB OPF、音频标签、LRC 与同目录侧车封面；先探测为候选，用户确认后才写入 `item_metadata_fields` / 封面缓存。
- 设置页与本地元数据对话框明确提示“仅顶层文件”；内置正则派生预设名称随界面语言显示，用户主动改名后的规则保持自定义名称。
- 手动封面优先，本地 / 来源封面不会覆盖手动封面；本地只读结果位于 `provider` 之上、`manual` 之下。

## 7. 标签类型

`tags` 为用户本机创建、维护的标签，不预装官方标签库、不联网同步。`TAG_KINDS` 固定 7 个 DLsite 分组 + 1 个导入类型：

| `kind` | 中文显示 | 来源分组 |
|---|---|---|
| `highlights` | 特色 / 卖点 | こだわり/アピール |
| `situations` | 情境 / 类型 | シチュエーション/系統 |
| `play` | 玩法 / 成人倾向 | プレイ/えっち傾向 |
| `items` | 道具 / 物品 | アイテム/道具 |
| `characters` | 角色 / 服装 | キャラクター/衣装 |
| `appearance` | 外貌 / 身体特征 | 外見/身体的特徴 |
| `mania` | R-18G / 猎奇 | R-18G/マニア |
| `dlsite_genres` | DLsite 标签（元数据） | 应用内部导入类型（API 只返回扁平 `genres`，不猜测官方分组） |

- 同名标签（忽略大小写）复用已有标签，不修改其 `kind` / 颜色 / 名称；来源关联 `origin='metadata'`，与手动标签并存。
- 重命名 / 合并 / 删除只影响数据库关联，不改媒体文件；合并保留目标标签类型 / 颜色 / 名称；手动标签不被重刮清除。
- `tags.kind` 受 SQLite CHECK 约束，新增 / 改名类型必须新增数据库迁移并更新 `tagging.py` 与三语 locale。

## 8. 新增在线 Provider

1. **实现**：在 `online_sources.py`（或新模块）继承 `OnlineMetadataProvider`，实现 `_search_source(term, query)`，最多返回 4 个候选；所有请求必须通过 `self._request_json(...)`，不得直接 `urllib`；用 `self._candidate(...)` 归一化字段、生成稳定 `provider_item_id` 与规范化 `source_url`；本地化响应可读取 `query.language`，但不要翻译候选内容。
2. **凭据**：需要凭据时覆盖 `configured`，按环境变量 → 设置 / `media_library.credentials` 读取，不直接读 `config.json`。
3. **注册**：加入 `online_registry()`（`metadata/online_sources.py`）；把 ID 加入 `settings.py` 的 `ONLINE_METADATA_SOURCE_IDS`（顺序决定设置页勾选顺序，并确认旧配置归一化）；把 ID 加入 `ui/metadata_dialog.py` 的 `_REMOTE_PROVIDER_IDS` 使其走后台线程；下拉列表会自动包含已配置且启用的在线 Provider。
4. **三语 locale**：`settings.sources.source.<id>`、`settings.sources.hint.<id>`；必要时 `metadata.source.<id>` / `metadata.provider.<state>`。三语键集合与占位符必须一致。
5. **封面**：候选提供 `cover_url`，绑定后由 `provider.cache_cover()` 按同一代理 / 限速下载，限制 4 MiB，转 JPEG ≤640px 原子写入；失败只记日志，不覆盖手动 / 本地封面。
6. **测试**：只使用 Fake HTTP / fake settings / memory credential store，不访问真实网络与凭据库。至少覆盖：字段映射与畸形 / 空响应、置信度 / 去重 / 排序、429 / 非 2xx / 超大 / 非法 JSON 的错误映射且不泄露 URL / 凭据、`source_enabled=False` 隐藏、`configured=False` 不发请求、设置往返与旧配置兼容、三语键一致、封面校验（如适用）。

## 9. 安全与礼仪清单

- 只使用公开、文档化的端点；不绕过登录、付费墙、年龄门、验证码；遵守来源条款与 robots。
- 请求间隔 ≥0.8 秒（DLsite 同步 ≥10 秒），每次最多 4 个候选，响应上限 4 MiB，使用项目 `User-Agent`。
- 不做自动批量抓取、定时轮询或后台搜索；所有查询都来自用户明确操作。
- 缓存不存 Cookie、Token 或个人数据；不要复用已有 `provider_id` 改变语义，新增来源应使用新 ID 与迁移路径。
- 所有出站请求（API 与封面）必须走 `metadata/url_safety.py` 的 `open_public_https_url` / `open_cover_url`，由调用方传入主机白名单；更新检查 API 仅允许 `api.github.com`，发布资产只接受 `github.com` 初始地址并仅允许跳转到显式 GitHub 发布 CDN 主机。重定向逐跳复核且最多 10 跳，响应读取有界；新增 provider 不得直接调用 `urllib.request.urlopen` 或自行构造 opener。
- 已知边界：直连 / 代理绕过时的本地 DNS 公网校验与实际连接之间存在 DNS 重绑定窗口，本项目未实现连接级 IP 固定；实际经 HTTPS 代理的请求由代理解析目标主机，本地 DNS 校验被有意跳过。这两项是接受的风险，不应在发布说明中描述为已完全消除。

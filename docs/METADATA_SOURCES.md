# 数据刮削调研与 v1.13.0 多来源方案

调研时间：2026-12-16。这里记录同类 GitHub 项目的常见做法、我们采用的方案与边界，不复制第三方代码或数据。

## 同类 GitHub 项目如何刮削

| 项目 | 来源与方式 | 可借鉴之处 | 注意 |
| --- | --- | --- | --- |
| [Mysterken/DLsiteMetadata](https://github.com/Mysterken/DLsiteMetadata) | Playnite 插件；直接调用 DLsite 的商品内部 JSON 接口 `fetchProduct`，按站点 / locale 取标题、社团、创作者、简介、标签、封面等 | 字段映射完整、以作品编号为锚点 | 依赖站点接口与网络可达性；易受地区、403/429 或接口变动影响 |
| [bhrevol/dlsite-async](https://github.com/bhrevol/dlsite-async) | 异步 API 封装：商品元数据覆盖多个 DLsite 站点与日 / 英文 locale；另有 DLsite Play API | 多站点与 locale 的参数整理、字段归一 | Play API 需要有效账号登录，主要用于购买列表 / 下载，不适合匿名元数据补全 |
| [yodhcn/dlsite-doujin-renamer](https://github.com/yodhcn/dlsite-doujin-renamer) | 深度扫描含 RJ 号的目录，抓取元数据并批量重命名 / 替换文件夹封面；配置有 locale、连接和读取超时、请求间隔（默认 3 秒）、HTTP 代理、`cache.db` | 限速、代理、缓存、扫描深度、模板化重命名 | 高频批量请求有条款与封禁风险；只适合个人本地库，仍需注意站点规则 |
| [anobaka/Bakabase](https://github.com/anobaka/Bakabase) | 多来源 Enhancer：README 列出 Bangumi、TMDB、DLsite 等补全封面和标签；可配置匹配规则 / 请求参数 / 优先级，有增强记录和冲突处理 | 多 provider、字段优先级、失败日志、手动修正 | 来源越多，实体匹配与字段冲突越需要 UI 让用户确认；凭据与来源规则要自行维护 |
| [JosefNemec/Playnite](https://github.com/JosefNemec/Playnite) | 游戏库管理器的元数据思路：本地平台插件读 Steam 等库文件 / 账号自有库；第三方元数据扩展（如 SteamGridDB、IGDB 等）按平台 ID 或名称补全 | 本机库发现与元数据补全分离；SteamGridDB 等做封面；扩展化 | Steam 官方 Web API 的不少接口需要 Web API key 且偏“已拥有 / 玩家数据”；商店页元数据通常走公开的 Store API，非官方稳定承诺 |
| [woctezuma/download-steam-reviews](https://github.com/woctezuma/download-steam-reviews) 等 Steam 抓取工具 | 调用 Steam Store 的 `appdetails` / `appreviews` 等公开接口；社区标签 / 历史价格常依赖 SteamSpy、SteamDB 等第三方页面 | Store API 可拿到名称、开发商、发行商、类型、发行日期、简介、截图；评论接口给汇总评分 | 第三方站点不是官方接口、口径不同、反爬更强；本库不纳入首版 |

### Steam 数据源事实

- **本地库**：通常读 `steamapps/libraryfolders.vdf`、`appmanifest_<appid>.acf` 或 `steam_appid.txt` 来找已安装 Steam 游戏的 AppID（Playnite 等本地库管理器都走类似路线）。**本轮按用户选择“只对馆藏按名称搜索匹配”没有实现本地 Steam 库扫描 / 导入**。
- **商店搜索**：`GET https://store.steampowered.com/api/storesearch/?term=<关键词>&l=<schinese|english>&cc=CN`，返回 AppID 与名称，无需 key。
- **商品详情**：`GET https://store.steampowered.com/api/appdetails?appids=<appid>&l=...&cc=CN`，返回名称、开发商、发行商、发行日期、简介等；我们的 provider 对前 4 个搜索结果逐条取详情并清洗 HTML。
- **未使用**：Steam Web API key 接口（个人库 / 成就）、`appreviews` 评论汇总、SteamGridDB 封面、SteamSpy / SteamDB 页面抓取。v1.13.0 时字段模型为 `title / original_title / creator / release_date / description` 五项；v1.14.0 增加了 `artists`（画师 / 原画等）与 `voice_actors`（声优 / CV）。

## 其他来源（公开、无需登录）

| Provider | 搜索接口 | 详情 / 字段 | 说明 |
| --- | --- | --- | --- |
| Steam | Store `storesearch` | `appdetails`：名称、开发商 / 发行商、发售日期、简介（HTML 清洗） | 仅按名称搜馆藏；不读本地 VDF、不登录 |
| Bangumi | `GET https://api.bgm.tv/search/subject/<关键词>?type=<类型>&responseGroup=large&max_results=4` | `v0/subjects/<id>`：`name` / `name_cn` / `date` / `summary` / `infobox`（开发、制作、原作等） | 需带可识别的 User-Agent；类别映射 games→4、anime→2、voice→3、videos→6 |
| VNDB | `POST https://api.vndb.org/kana/vn`，`filters: ["search","=",关键词]` | `id,title,alttitle,released,description,developers.name,developers.original` | Kana API v2，无需 key；实测返回结果（Everlasting Summer） |
| TMDB | `GET https://api.themoviedb.org/3/search/multi` | 电影 / 电视剧的 `title/name`、原文名、上映 / 首播日期、overview | **可选**：v1.15.0 起在「设置 → 在线元数据来源」填写 TMDB API Key（v3）或 Read Access Token（v4）；v1.16.0 起该值保存在 Windows 凭据管理器（`MediaLibrary/tmdb-api-key`），环境变量 `MEDIA_LIBRARY_TMDB_API_KEY` / `MEDIA_LIBRARY_TMDB_ACCESS_TOKEN` 仍可覆盖；未配置或被停用时不发请求 |
| DLsite | 本地编号 / 链接识别（既有 DlsiteProvider） | 仅识别 RJ 编号和来源链接，不在此对话框直接联网 | 批量联网补全仍走既有 null-base API 手动任务 |

## v1.13.0 实际采用的方案

- **显式来源选择**：元数据对话框新增“搜索来源”下拉：`DLsite 编号识别（本地）`、`Steam`、`Bangumi`、`VNDB`、`全部在线来源`；TMDB 配置后在列表出现。默认仍是本地 DLsite 识别，**打开对话框绝不自动联网**。
- **匹配**：Steam / Bangumi / VNDB / TMDB 用用户输入的文本；留空时用条目标题 / 文件名。返回候选全部进入既有候选列表，显示来源、ID、置信度（名称相似度 / 包含关系计算）、标题 / 作者 / 日期预览；**必须手动选中再按“绑定所选候选”** 才写入，沿用既有绑定表与 provider 字段；手动字段始终优先且不被覆盖。
- **后台查询**：在线来源用 `threading.Thread` 后台查询，结果通过 Qt `Signal(int, object, str)` 回到 UI；旧请求作废计数；查询中禁用查找按钮并显示状态；失败显示本地化错误而不是静默空白。
- **字段映射**：五个字段（标题、原文标题、作者 / 社团、发售日期、简介）统一清洗、截断到模型上限（简介 6000 字）；Steam HTML 去标签并把标签产生的空格收拢；VNDB / Bangumi 原文名写入 `original_title`；开发 / 发行 / 制作按来源优先级收敛进 `creator`。
- **网络与限速**：只用标准库 `urllib`；每个 provider 至少 0.8–0.9 秒请求间隔（每次搜索含最多 4 个详情请求，所以一次搜索可能数秒）；12 秒超时；每次响应上限 4 MiB；429 与 HTTP 4xx/5xx 转为 `SourceFetchError`，严格模式下由 UI 显示失败。
- **代理**：在线 provider 每次请求通过 `settings_supplier` 读取当前 `proxy_mode` / `proxy_url`（app 使用 `settings_store.load`），与 DLsite 客户端使用同一套：系统代理 / 不使用 / 自定义、环境 `MEDIA_LIBRARY_METADATA_PROXY` 优先；所以设置页保存代理后立即对多来源搜索生效，无需重启。
- **缓存**：每个 provider 实例内存缓存搜索结果，默认 TTL 900 秒、最多 128 条，键含归一化关键词、类别、语言；不写入 DLsite 的 30 天持久化缓存，避免把未确认候选混入自动绑定队列。缓存只对当前进程有效，重启清空。
- **边界**：不登录、不存 cookie、不读本机 Steam 库、不自动批量抓取商店；所有多来源查询由用户在元数据对话框里逐次触发；不使用 IGDB（保留未配置占位）。
- **实测**：自动化测试全部走可注入的 Fake HTTP，不消耗外部配额。真实网络 smoke test：VNDB 成功返回 4 个候选；Steam 与 Bangumi 在本机测试时发生读取超时（网络环境原因，未验证其外部可达性）。上线前请在你的网络 / 代理下实际搜索一次 Steam 与 Bangumi；若持续超时，错误会显示在对话框底部，不会影响手动保存元数据。

## v1.14.0 / v1.15.0 更新

- **v1.14.0**：在线候选持久缓存改为 SQLite `online_metadata_cache`（7 天 TTL，独立于 DLsite 30 天作品缓存），缓存键仍为来源 + 归一化关键词 + 类别 + 语言、不含任何凭据；设置页可查看 / 清除。新增 `artists` / `voice_actors` 字段与封面 URL（Steam `header_image`、Bangumi images、VNDB `image.url`、TMDB `poster_path`）；绑定后由 provider 下载并转 JPEG 保存到 `data/covers`。新增批量多源匹配对话框（最多 30 条、后台线程、逐条手动绑定）、资料体检、`search_partial()` 汇总失败（全部在线又全部失败时显示错误）。自动批量与自动绑定仍然不做。
- **v1.15.0**：新增「设置 → 在线元数据来源」卡片：Steam / Bangumi / VNDB / TMDB 四个来源可单独启用或停用，TMDB API Key / Read Access Token 保存在本机 `data/config.json`（明文；不写日志、不入库），环境变量仍优先。`settings_schema` 升为 v5；`OnlineMetadataProvider.source_enabled` 每次读取设置，`ProviderStatus.state` 可返回 `disabled`；被停用的来源不出现在来源下拉、不参与「全部在线」、显式指定时也不会发起请求。TMDB v4 Token 走 `Authorization: Bearer` 请求头，v3 Key 用查询参数；传输错误只保留异常类型，不回显 URL 或原始异常文本，避免 `api_key` 进入日志或错误提示。
- **v1.16.0**：TMDB 凭据改存到当前用户的 **Windows 凭据管理器**（`media_library.credentials`，ctypes `CredWriteW` / `CredReadW` / `CredDeleteW`，target `MediaLibrary/tmdb-api-key`）；`config.json` 不再包含 `tmdb_api_key`，`settings_schema` 升为 v6。首次加载旧配置时自动迁入并从文件移除；凭据管理器读写失败时保存操作报错且不写半成品配置（读取回退为空；旧明文迁移失败时保留文件与原值供本次会话使用）。环境变量仍优先于界面保存的值；`TmdbProvider` 的凭据判定逻辑不变。测试通过 `conftest.py` 的内存凭据后端运行，不触碰真实凭据库。
- **当前字段模型**：`title`、`original_title`、`creator`、`release_date`、`description`、`artists`、`voice_actors`；封面来自候选的 `cover_url` 而非字段。全部候选仍需手动确认绑定；IGDB 仍为未配置占位。

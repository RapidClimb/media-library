# 缓存合同与清单

> B6 起，主要缓存由 [`src/media_library/cache_contract.py`](../../src/media_library/cache_contract.py) 的 `CACHE_SPECS` / `CacheSpec` 声明：命名空间、键输入、版本、失效事件、容量/字节预算、持久化位置、清理归属、并发/失败语义与是否可安全重建。本文只记录**当前事实**；新增或改变缓存时同时更新契约与本文，`tests/test_cache_contract.py` 会检查契约字段、版本与运行时常量、文档登记及关键失效/损坏回退行为。

## 1. 受合同约束的主要缓存

| id | 命名空间 / 版本 | 键输入 | 失效事件 | 容量 / 字节预算 | 持久化位置 | 清理归属与入口 | 并发 / 失败语义 | 可安全重建 |
|---|---|---|---|---|---|---|---|---|
| `fulltext-index` | `fulltext.index` / `v1` | `item_id`、`relative_path`、`source_kind`、`file_size`、`modified_ns`、终态状态 | 源文件大小/mtime/类型/终态变化；源删除或重命名（**每次 `refresh()` 用 `walk_without_links()` 重新遍历目录树，根目录 mtime 不再作为递归正确性的有效性依据**，见 I1）；`FullTextIndex.clear()`；`force=True`；`library_text_index_version` 版本不匹配；短词表版本不匹配或缺表 | 每条目最多 `MAX_SOURCES_PER_ITEM` 个源，分片数受文本上限约束；SQLite 行 | `data/library.db`：`text_sources`、`library_text_search`、`library_text_search_short`、`app_meta`（`library_text_index_version`、`library_text_search_short_version`） | `fulltext-index`：`FullTextIndex.clear()`（设置 → 来源与搜索 → 清空索引） | 单写者、25 条一批逐源提交；协作式取消保留已提交批次；提取失败用 SAVEPOINT 隔离并记 `status=error`；短词表缺表/版本失效时重建；查询 SQLite 异常回退 `LIKE` | 是 |
| `metadata-search-index` | `search.metadata` / `v3`（短词表 `v1`） | `entity_type`、`entity_id`、归一化后的可搜索元数据文本 | 条目/书签/合集/已存筛选的新增、编辑、删除、标签变化；`INDEX_VERSION` 不匹配自动 `rebuild()`；`TEXT_SHORT_VERSION` 不匹配或缺表；`search_index.rebuild(connection)` | SQLite FTS 行；按 400 个实体 id 批量同步 | `data/library.db`：`library_search`、`library_search_short`、`app_meta` 版本键 | `metadata-search-index`：`search_index.rebuild(connection)` / `search_index.rebuild_database_index(database)` | 同步写入共享 SQLite 连接；`ensure()` 以 `app_meta` 版本做 O(1) 校验；SQLite/短表错误回退 `LIKE` 或 trigram | 是 |
| `thumbnails` | `thumbnails.files` / `v1` | 解析后的源路径、源 `mtime_ns`、源大小、`max_width`、`max_height`、缩略图版本 | 源 mtime/大小变化（生成新键）；`_THUMBNAIL_VERSION` 版本提升；`ThumbnailCache.clear()`；已有缓存 JPEG 损坏时丢弃并重建 | 无自动数量/字节淘汰；单条为不超过请求宽高的 JPEG；手动清理 | `data/thumbs/<sha256(key)[:32]>.jpg` | `thumbnails`：`ThumbnailCache.clear()` | 按目标路径单飞（等待者最多 30 秒）；临时文件 + `os.replace`；解码/校验/IO 失败记录告警、删除临时文件、不留下目标并返回 `None` | 是 |
| `covers-manual` | `covers.manual` / `v1` | `item_id` → `manual_<item_id>.jpg` | `CoverService.set_manual_cover(item_id)` 原子替换；`CoverService.clear_manual_cover(item_id)` 删除文件与 `item_manual_covers` 行 | 每条目一张 ≤640 px JPEG；手动输入上限 64 MiB；属于用户资产并进入完整备份 | `data/covers/manual_<item_id>.jpg` + `item_manual_covers` | `metadata-covers`：`CoverService.clear_manual_cover(item_id)` | 临时文件 + `os.replace`；SQLite upsert/delete；无效字节/大小/IO 返回 `False` 或抛 `CoverError` 并清理临时文件，旧目标不变 | 否（手动封面是用户资产，需保留源文件/备份） |
| `covers-provider` | `covers.provider` / `v1` | `provider_id`、`provider_item_id` | 元数据来源重新抓取覆盖规范化 JPEG；`CoverService.clear_provider_covers()` | 每个已绑定来源作品一张 ≤640 px JPEG；远端输入上限 4 MiB | `data/covers/<provider>_<item>.jpg`（随完整备份纳入 `covers/`） | `metadata-covers`：`CoverService.clear_provider_covers()`（仅删除非 `manual_` 的 `.jpg`） | 临时文件 + `os.replace`；无效输入/错误返回 `False` 并清理临时文件，旧目标不变 | 是（可重新抓取） |
| `cover-art-memory` | `cover_art.memory` / `v1` | 规范化源路径、物理宽高、`fit`、`use_thumbnail`、设备像素比、内存缓存版本 | 源 `(mtime_ns, size)` 签名在 worker 中按 `COVER_REVALIDATE_SECONDS`（默认 2 秒）复查；`invalidate(source)` / `invalidate()`；`shutdown()`；设置 `thumbnails`；内存缓存版本提升 | `COVER_CACHE_LIMIT=64` 条缩放后的 `QPixmap`，LRU 淘汰 | 仅 GUI 进程内存 | `cover-art`：`CoverArtLoader.invalidate()` / `CoverArtLoader.shutdown()` | `JobManager` 组 `cover_art` 并发上限 2；worker 只解码，GUI 线程改缓存；解码失败为已测量签名存空 pixmap；失败/取消任务不伪造 `(0,0)` 签名并保留上次有效条目 | 是 |
| `online-search` | `online.search` / `v1` | `provider_id`、归一化查询词（空白折叠、casefold）、`category`、`language`、键版本 | TTL 到期（`ONLINE_CACHE_TTL_SECONDS=7` 天）；`OnlineSearchCache.clear()`；键版本提升（旧键不再命中） | SQLite 行，无自动字节配额；读取/统计时检查 TTL；手动清理 | `data/library.db`：`online_metadata_cache` | `online-search`：`OnlineSearchCache.clear()`（设置 → 元数据与网络 → 清除在线候选缓存） | 每次读写短连接、`cache_key` upsert；损坏时间戳/JSON/候选行忽略并返回 `None`；SQLite 错误记录且非致命 | 是 |
| `dlsite-metadata` | `metadata.dlsite` / `v1` | `provider_id=dlsite`、归一化大写 RJ 作品码 | TTL 到期（设置 `metadata_cache_ttl_days`，默认 30 天）；`DlsiteMetadataCache.clear()`；payload `cache_version` 提升；作品码不匹配或 payload 不可读；限流冷却存 `app_meta` 且 `clear()` 保留 | SQLite 行，无自动字节配额；手动清理（保留冷却） | `data/library.db`：`metadata_cache`（provider `dlsite`）+ `app_meta` 冷却键 | `dlsite-metadata`：`DlsiteMetadataCache.clear()`（设置 → 元数据与网络 → 清除元数据缓存） | 每次读写短连接、upsert；不可读/版本不匹配 payload 告警并返回 `work=None`（保留错误字段）；SQLite 错误上抛给逐条同步失败处理 | 是 |
| `online-session-memory` | `online.session` / `v1` | `provider_id`、归一化查询词、`category`、`language`、版本 | 提供方 `cache_ttl_seconds` 到期；128 条容量满时清空全部；新提供方实例 / 进程退出；版本提升 | 最多 128 条；写入第 129 条时整表清空 | 提供方实例进程内存 | `online-sources`：进程退出或 128 条容量清空 | 由提供方 `threading.Lock` 保护；过期条目忽略；持久存储读写异常记录并按未命中处理，实时搜索继续 | 是 |

## 2. 进程内短生命周期缓存（不写入 `data/`）

以下缓存的键都只依赖当前进程内对象或一次性派生数据，按对象关闭/淘汰释放，不正确性依赖写入磁盘：

| 位置 | 用途 | 键 / 失效 | 上限与清理 |
|---|---|---|---|
| `library/service.py` `_locate_cache` | 卷序列号 → 挂载根解析（Windows 无廉价挂载表） | 卷序列 + resolver 状态快照；无 mounts 时 5 秒 TTL；扫描/根变更/重定位时 `clear()` | 按卷数量；实例生命周期 |
| `library/service.py` `cover_listing_cache`、`metadata/local_sources.py` `listing_cache` | 单次扫描内目录列表复用 | 扫描局部字典，不跨扫描存活 | 扫描结束随局部变量释放 |
| `images/service.py` `folder_cache`、`library/service.py` 单次渲染缓存 | 单次网格/合集渲染内文件夹摘要 / 封面复用 | 单次调用局部字典，不跨刷新存活 | 调用结束释放 |
| `ui/controllers/catalog_controller.py` `_badge_cache_*` | 合集 / 混合合集徽标集合 | `(collection_revision, mixed_revision)` 命中，revision 变化失效 | 单组结果；随下一次查询替换 |
| `ui/image_viewer.py` `_image_cache` | 看图器相邻图片 QImage | 路径键；离开/关闭清空 | `CACHE_LIMIT` 与 `CACHE_BYTE_LIMIT` 双上限，LRU 淘汰 |
| `ui/reader_comic_view.py` / `ui/reader_comic_webtoon_view.py` `_comic_webtoon_cache` | 条漫相邻页 QImage | 页索引键；翻页/布局变化/关闭清空 | 条数与字节双上限 LRU |
| `ui/image_compare.py` / `ui/image_compare_state.py` `_diff_cache` | 多图对比差异图 | 目标索引键；重置/关闭清空 | 单张差异图；对话框生命周期 |
| `ui/game_fullscreen_cards.py` `_cover_cache` / `ui/player_dialog*.py` `_icon_cache` | 单卡片封面缩放结果 / 播放器图标 | 尺寸变化重算 / `(name, size, state)` 键 | 单对象 / 控件数量；对话框生命周期 |
| `ui/paint_kit.py` `ui_font`、`ui/endfield.py` `token_color` | Qt 字体与颜色 token 派生 | `lru_cache`；切换界面语言清 `ui_font` | 128 / 4 条 LRU |
| `path_identity.py` `natural_key` | 自然排序键 | `lru_cache`；纯函数无失效 | 32768 条 LRU |
| `image_plugins.py` `_REGISTERED` | 一次注册 AVIF/HEIF 可用性 | 进程内一次注册；`_reset_image_plugin_state()` 供测试 / 自检 | 单项；进程生命周期 |
| `tasks/jobs.py` 队列与 `CoverArtLoader._requests` | 待执行 / 运行任务单飞表 | 任务 key；完成/取消/关闭移除 | 单队列待执行上限 128；`CoverArtLoader.invalidate/shutdown` 取消 |

## 3. 非缓存持久状态（不要当缓存清理）

- `reader_profiles`（条目 / 系列阅读布局覆盖）是稀疏用户偏好，写入 `library.db`，随元数据导出与完整备份保留，只由 `ReaderProfileService` 的明确清除菜单删除；它不是缓存，不做 TTL / 版本重建。
- `metadata_derivation_rules`（文件名 / 目录派生元数据规则）是用户可编辑配置，随数据库导出 / 备份保留，只由 `MetadataRuleService` 的 CRUD 删除；规则派生结果按需计算，不单独缓存。
- `item_manual_covers` 记录与 `data/covers/manual_*.jpg` 属于用户资产；`covers-provider` 的 provider 封面属于可重建缓存但仍随 `covers/` 备份。

## 4. 清理入口速查

| 目标 | service 方法 / 命令 |
|---|---|
| 全文索引缓存 | `context.text_index.clear()`；界面“清空索引”；设置 → 来源与搜索 |
| 元数据搜索索引 | `search_index.rebuild_database_index(context.database)`（版本不匹配自动重建） |
| 缩略图目录 | `context.thumbnails.clear()` / `ThumbnailCache(paths.thumbs_dir).clear()`（只删生成的 `.jpg/.jpeg`，保留其他文件） |
| 手动封面 | `context.metadata_covers.clear_manual_cover(item_id)` |
| 来源封面 | `context.metadata_covers.clear_provider_covers()`（保留 `manual_*.jpg`） |
| 封面内存缓存 | `CoverArtLoader.invalidate()`（全部或单源）/ `shutdown()` |
| 在线候选缓存 | `context.online_cache.clear()`；设置 → 元数据与网络 |
| DLsite 元数据缓存 | `context.dlsite_sync.cache.clear()` / `DlsiteMetadataCache(database).clear()`；设置 → 元数据与网络（保留冷却时间） |

# DLsite 标签类型边界与来源

本文记录阶段 8 的标签类型为什么是这 7 组、依据是什么、哪些没有做，以及以后怎么修改。它是开发 / 维护文档，不是 DLsite 官方资料。

## 本阶段采用的 7 个类型

DLsite 官方作品信息把可点击的「ジャンル」（genre / 标签）按“ジャンル一覧”分成 7 个见出し。本应用把这 7 组作为标签的 `kind`，顺序固定如下：

| 应用内 `kind` | 中文显示 | English | DLsite 日文分组 | 分组说明（据来源） |
|---|---|---|---|---|
| `highlights` | 特色 / 卖点 | Features / appeal | こだわり/アピール | 作品的卖点、媒介、环境特色（如 ASMR、癒し、バイノーラル/ダミヘ、ドット、アニメ） |
| `situations` | 情境 / 类型 | Situations / styles | シチュエーション/系統 | 世界观、人际关系、日常 / 情境（如 ファンタジー、ホラー、耳かき、日常/生活） |
| `play` | 玩法 / 成人倾向 | Play / adult tendencies | プレイ/えっち傾向 | 玩法 / 成人内容倾向（如 ささやき、焦らし、耳舐め、本番なし） |
| `items` | 道具 / 物品 | Items / props | アイテム/道具 | 物品、道具（如 おもちゃ、ローション、首輪/鎖/拘束具） |
| `characters` | 角色 / 服装 | Characters / outfits | キャラクター/衣装 | 角色关系、职业、服装（如 お姉さん、人妻、ナース、OL、サキュバス/淫魔、巫女） |
| `appearance` | 外貌 / 身体特征 | Appearance / traits | 外見/身体的特徴 | 发色、发型、体型等（如 黒髪、金髪、ロングヘア、ポニーテール） |
| `mania` | R-18G / 猎奇 | R-18G / hardcore | R-18G/マニア | 需要留意 / 小众要素（如 血液/流血、猟奇、人体改造） |

这些键与日文原名定义在 [src/media_library/tagging.py](../src/media_library/tagging.py) 的 `TAG_KINDS`、`TAG_KIND_SOURCE`。中文 / 英文显示名在 `locales/zh_CN.json`、`locales/en.json` 的 `tag.kind.*` 中；选择类型时，下方另显示日文原名（`tag.editor.kind_source`）。

## 来源与核对日期

- 2026-12-15 在本项目环境整理时，参考了「たなぼの同人攻略帖」2026-10-14 的 [DLsiteのジャンルタグの読み方](https://tanabo-doujin.com/articles/column-dlsite-genre-tag-yomikata/)。该文记录作者在 **2026-10-13** 查看成人向け同人フロア的官方“ジャンル一覧”得到的 7 个见出し及当时可见标签数：**こだわり/アピール 43、シチュエーション/系統 68、プレイ/えっち傾向 55、アイテム/道具 8、キャラクター/衣装 91、外見/身体的特徴 30、R-18G/マニア 21**；也提到同一标签（如 寝取られ、男性受け）可能出现在多个见出し。
- 早期的 DLsite ジャンルコード整理（[あしやまひろこのサイトとブログ，2024-06-15](https://www.hirokotb.com/2024/06/dlsite.html)）列出当时约 472 个曾用 / 在用ジャンル代码，说明 DLsite 标签库远大于工作页“ジャンル”栏一次显示的条目；该页面不是 2026 年的分组依据，仅用来理解 DLsite 的标签体系。
- 本环境尝试访问 DLsite 官方页面与作品页时出现超时或 404，**没有成功直接抓取官方“ジャンル一覧”原文**。因此本阶段的 7 组日文名称与分组来自上述第三方 2026-10-13 的观察记录，不能当作永远不变的官方事实；DLsite 可能调整分组、名称或标签归属。

## 应用到本项目的边界（重要）

1. **只固定“类型”，不预装官方标签库**。`tags` 是用户在本机创建的标签；当前没有从 DLsite 导入 600+ ジャンル、没有在线同步、没有自动给作品打标签。DLsite 作品的“ジャンル”字段与这里的标签是两件事：以后做元数据提供方时，可以用 DLsite 标签名创建 / 匹配本机标签，但必须另行设计和验证，不能声称本阶段已有该能力。
2. **DLsite 标签可以属于多个分组，本应用每个标签只有一个 `kind`**。这是本应用为了界面分组 / 筛选、颜色和合并语义做的简化。若未来导入官方标签并需要“一个标签多个类型”，需新增 `tag_kinds` 关联表并迁移，不在本阶段范围。
3. **类型与标签名都可由用户维护**。`TagService.update_tag(kind=...)` 可修改类型；合并时保留目标标签的类型 / 颜色 / 名称；重命名只改数据库标签名，不改媒体文件。`R-18G/マニア` 只是可选类型之一，应用不会主动抓取成人内容或联网校验标签。
4. **数据库约束**：`tags.kind` 有 SQLite CHECK 约束且 `item_tags` 有外键级联。以后新增 / 改名类型不能只改 Python 常量：需要数据库迁移与旧数据更新。
5. **手动 vs 元数据**：`item_tags.origin` 为 `manual` 或 `metadata`。当前界面的“（元数据）”来源只读；`TagService.set_metadata_tags()` 是未来提供方重新匹配用的接口。重新刮削只能替换 `metadata` 行，手动标签必须保留。

## 如果以后要更新 DLsite 分组

1. 重新在 DLsite 官方页面核对 7 组（或新的分组数）、日文名称、顺序与分组含义，把日期和链接写进本文；不要只凭旧文。
2. 在 `tagging.py` 更新 `TAG_KINDS`、`TAG_KIND_SOURCE`；在 `locales/zh_CN.json`、`locales/en.json` 增加 / 调整 `tag.kind.<key>` 文案；界面通过翻译键自动读取，无需改对话框结构。
3. 数据库迁移：`tags.kind` 目前是 CHECK 约束，需要重建 `tags` 表（SQLite 通常新建表 → 复制合法行 → 删除旧表 → 重命名 → 重建索引），并处理已删除 / 改名 / 合并 / 新类型映射；更新 `tests/test_database.py` 的迁移版本与断言、`test_tagging.py` 的 `TAG_KINDS` / `TAG_KIND_SOURCE` 断言。
4. 重新跑 `ruff format .`、`ruff check .`、`pytest -q`；用隔离 `.local\verify-home` 检查标签管理、筛选与英文界面。
5. 如果未来增加官方标签库同步，应把“官方标签 ID → 名称 / 多分组 / 本地用户标签”作为单独阶段；继续遵守本项目的边界：未经确认不联网抓取、不覆盖手动标签、媒体文件不动。

## v1.2.0 补充：导入的 DLsite 标签（`dlsite_genres`）

- 2026-12-15 的 v1.2.0 为“新增条目的 DLsite 自动元数据”新增了第 8 个本地 `kind`：`dlsite_genres`（中文显示“DLsite 标签（元数据）”，English “DLsite genres (metadata)”；`TAG_KIND_SOURCE` 为 `DLsite ジャンル`）。schema v9 在重建 `tags` 表的 CHECK 时加入该值，并保留原有 `item_tags` / `bookmark_tags` 关联。
- 之所以单独设一类：DLsite 的 `fetchProduct` 商品 JSON 只返回 `genres[].genre_name`，**不提供它属于官方“ジャンル一覧”7 个分组的哪一组**（同一标签还可能跨多组）。自动导入不猜测分组，统一放入 `dlsite_genres`；其标签来源仍是 `item_tags.origin='metadata'`，与手动标签可并存、在标签筛选 / 标签管理里同样可筛选、可改名 / 合并 / 删除。
- 已有同名标签（忽略大小写，例如用户手动建过 `ASMR`）：自动查询直接复用它并添加 `metadata` 来源关联，不修改它的 `kind`、颜色或名称；只有不存在的名称才新建为 `dlsite_genres`、颜色 `#7fc8ff`。因此 7 个官方分组仍是 `TAG_KINDS` 的前 7 项，`dlsite_genres` 是应用内部的“导入标签”类，不声称是 DLsite 官方分组。
- v1.2.2 起元数据改由 `dlsite.null-base.com` 公共 API 提供（见 `DLSITE_BOUNDARY.md`）；它的 `genres` 仍是扁平名称数组，也仍写入 `dlsite_genres`，不推断官方 7 分组。

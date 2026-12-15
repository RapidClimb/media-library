# 参与 Media Library

感谢你愿意改进这个本地优先的媒体库。项目采用 **GPL-3.0-only**（见 [LICENSE](LICENSE)）；提交贡献即表示你同意你的贡献也按同一许可证发布。当前项目仍为私有，维护者尚未授权公开发布；请勿创建公开镜像、Release 或对外公告。

## 开发环境

- Windows 10/11 x64、Python 3.12+（本机开发环境为 3.14）。
- 项目依赖见 [pyproject.toml](pyproject.toml)。本地 `.venv` 可能需要 `--system-site-packages`（本机说明见 [README.md](README.md)）。
- 真实媒体、数据库、日志、缓存、API Key 与 Cookie 不进入仓库。

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

## 约定

- 不真实联网：单元测试通过 fixture / 假 transport 注入，默认设置 `MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE=1`；不要写入或复用用户的 DLsite Cookie。
- 修改数据模型时，必须新增数据库迁移并写迁移测试；不要改写已发布的迁移。
- 改动界面时优先使用 `ui/theme.py` 的 `theme_color` / `card_palette` / `style_for`，并在默认（浅色）与黑暗两种模式下检查。
- 每次改动先跑测试与 lint；需要重建安装包时使用 `packaging\build.ps1`，并在 `.local` 下用合成数据验证，不触碰真实安装目录。
- 不在没有维护者明确授权时修改 GitHub 仓库可见性、创建 Release、上传安装包或对外发布。

## 提交与 PR

提交说明写清改了什么、为什么、怎么验证；界面改动请附截图（可放 `docs/screenshots/`）。较大的架构改动先读 [docs/IMPROVEMENT_ARCHITECTURE.md](docs/IMPROVEMENT_ARCHITECTURE.md) 或提交 Issue 讨论。

## 问题反馈

请使用 `.github/ISSUE_TEMPLATE/` 中的模板，附上版本号、复现步骤、期望结果与涉及日志片段（**先去掉个人路径、媒体标题与敏感信息**）。

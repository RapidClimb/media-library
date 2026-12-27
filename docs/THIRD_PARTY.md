# 第三方运行库、字体与素材

> 来源与许可记录，不构成法律意见。公开分发二进制前请按实际分发方式复核许可文本、随附声明与源码提供方式。

## libmpv（Windows x86_64，LGPL 构建）

- 来源：mpv 官方 CI `git-release` 的 `libmpv-v0.42.0-dev-g97f1d5071-47133079861-x86_64-w64-mingw32-lgpl.zip`（<https://github.com/mpv-player/mpv/releases/tag/git-release>）。
- 压缩包 SHA-256：`4f74a9f4e8b16ac9dc0eeb95e3ec6977ec37a27318e03771302c3c8910e23b01`。
- 版本 / 许可：`mpv v0.42.0-dev-g97f1d5071`（LuaJIT 构建），LGPLv3（含 LGPL 变体 FFmpeg）；本机文件 `.local/libmpv/libmpv-2.dll`，构建脚本校验 DLL SHA-256 `c15bf9e44d671ecdb6dff648e84e0611a5fe10f7251567ddf9995bf8d0c75af5`。
- 重新获取：从官方页面下载同名压缩包并校验，把 `libmpv-2.dll`、`LICENSE.LGPL`、`build-details.md` 放入 `.local/libmpv/`；也可用 `MEDIA_LIBRARY_LIBMPV_DIR` 指向其他目录。
- 分发：打包时随附 `LICENSE.LGPL`、`build-details.md` 与 `THIRD_PARTY.md` 到 `app\libmpv\` / `app\`；DLL 独立存放，保持可替换性。不要把它说成 GPL-3.0-only 源文件的一部分。
- 运行注意：Windows 构建的 LuaJIT 首次机会异常 `0xe24c4a02` 会被 Python `faulthandler` 打印为 fatal exception，但 libmpv 正常运行；pytest 配置因此带 `-p no:faulthandler`，应用未启用 faulthandler。

## 字体与界面资源

- `Saira.ttf`（The Saira Project Authors，SIL OFL 1.1）：用于拉丁字母、数字与宽体标签；随包放在 `src/media_library/assets/fonts/` 并附 `Saira-OFL.txt`。来源：`hhikr/endfield-ui-skill` 模板（仅作设计参考与开源字体来源，不使用游戏素材）。
- 中文 / 日文使用 Windows 系统字体回退（Microsoft YaHei UI / Segoe UI；Yu Gothic UI / Meiryo UI），不随包分发字体文件。

## Python 依赖

| 组件 | 版本 | 许可 / 说明 |
|---|---|---|
| PySide6 | 6.11.0 | LGPLv3（或商业 / GPL，以实际安装包为准）；本机由 Anaconda base 提供，项目 `.venv` 以 `--system-site-packages` 复用；分发二进制需随附 Qt / PySide6 许可与署名。PDF 只读查看使用随 PySide6 分发的 QtPdf / QtPdfWidgets（Qt6Pdf DLL），未新增 pip 运行时依赖 |
| Pillow | 13.0.0 | HPND |
| pillow-avif-plugin | 1.6.0 | MIT；`_avif` 原生扩展随 PyInstaller 收集，许可复制到 `app\licenses\pillow-avif-plugin\` |
| pillow-heif | 1.9.0 | BSD-3-Clause；wheel 附带 libheif 1.23.7（LGPLv3）、libde265 1.1.3（LGPLv3）、x265 4.3（GPLv2）与 MinGW DLL；许可复制到 `app\licenses\pillow-heif\` |
| python-mpv | 1.0.8 | GPLv2+ 或 LGPLv2.1+ 双许可 |
| imageio-ffmpeg | 0.8.2 | 仅开发 / 测试用，生成合成媒体；不用于播放用户媒体 |
| Python | 3.14.11（开发机当前解释器） | PSF；运行要求 3.12+ |

构建工具 PyInstaller 6.22.3 与 Inno Setup 7.1.1 不属于运行时依赖。

## Logo 与验证素材

- 猫娘图标 `catgirl_icon_rounded_dark.ico` / `catgirl_icon_transparent.png` 来自项目所有者 **迅猛攀登（GitHub: RapidClimb）** 提供的图标包，使用 Google Gemini 生成，用作 Logo、窗口 / 任务栏图标、exe、安装器与 BrandMark；来源与署名见 `src/media_library/assets/branding/README.md`。GPL-3.0-only 是源代码许可证，不自动覆盖这些图片素材。
- `.local/validation-media/` 下的 MP4 / MP3 / FLAC / SRT / ASS 均由 `media_library.playback.sample_media` 通过 FFmpeg 合成，不含用户媒体或第三方作品。

## 分发前核对清单

- 源代码：GPL-3.0-only；分发二进制时随附许可证并提供对应源代码（含打包脚本与修改）。
- libmpv、Qt / PySide6（含 QtPdf / QtPdfWidgets）、Pillow 插件原生库、字体：保留许可文本与署名，确认 LGPL 组件的替换 / 重新链接途径与 GPL 组件（x265）的源码提供方式。
- 凭据：TMDB Key / Token 不进入仓库、日志、测试或截图；运行时保存在 Windows 凭据管理器或环境变量。不要提交 `.local/`、`.dev-home/`、`data/`、`dist/`、`config.json` 或真实媒体。

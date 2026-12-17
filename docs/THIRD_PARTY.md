# 第三方运行库与测试工具

## libmpv（Windows x86_64，LGPL 构建）

- 来源：mpv 官方 CI 开发构建，`mpv-player/mpv` 仓库 `git-release` 标签中的
  `libmpv-v0.42.0-dev-g97f1d5071-47133079861-x86_64-w64-mingw32-lgpl.zip`
- 官方页面：<https://github.com/mpv-player/mpv/releases/tag/git-release>
- 下载地址：<https://github.com/mpv-player/mpv/releases/download/git-release/libmpv-v0.42.0-dev-g97f1d5071-47133079861-x86_64-w64-mingw32-lgpl.zip>
- 压缩包 SHA-256（下载后已核对一致）：
  `4f74a9f4e8b16ac9dc0eeb95e3ec6977ec37a27318e03771302c3c8910e23b01`
- mpv 版本：`mpv v0.42.0-dev-g97f1d5071`；构建信息显示 ffmpeg commit `6821e70fc6c4ed591f2772de32eb5f3796fe7dd7`，构建中含 LuaJIT。
- 许可证：压缩包内 `LICENSE.LGPL`（LGPLv3 构建，使用 LGPL 变体的 FFmpeg）。本机保留在 `.local/libmpv/LICENSE.LGPL`。
- 本机实际使用文件：`.local/libmpv/libmpv-2.dll`。该二进制不进入 Git。
- 重新获取：从上面官方页面取得同名压缩包并校验 SHA-256，将 `libmpv-2.dll`、`LICENSE.LGPL`、`build-details.md` 放进 `.local/libmpv/`。也可用环境变量 `MEDIA_LIBRARY_LIBMPV_DIR` 指向另一个包含 `libmpv-2.dll` 的目录。
- 许可注意：如果以后公开分发带 libmpv 的安装包，需重新核对 LGPLv3 的随附要求（许可文本、替换库方式等）；本文件只是来源记录，不构成法律意见。
- 运行注意：这个 Windows 构建使用 LuaJIT，系统会以 SEH 首次机会异常 `0xe24c4a02` 进行内部流转；Python 的 `faulthandler`（pytest 默认启用）会把它打印成 “Windows fatal exception”，但 libmpv 继续正常运行。`pyproject.toml` 的 pytest 配置因此带 `-p no:faulthandler`。应用本身未启用 faulthandler。

## UI 字体

- `Saira.ttf`：Saira（The Saira Project Authors），SIL Open Font License 1.1；用于界面拉丁字母、数字与宽体标签。
- 来源：`hhikr/endfield-ui-skill` 仓库的 `templates/flutter/fonts/Saira.ttf` 与 `Saira-OFL.txt`（https://github.com/hhikr/endfield-ui-skill ，仅作为 UI 设计参考与开源字体来源，不使用游戏素材）。
- 随应用放在 `src/media_library/assets/fonts/`，并打包到 `media_library/assets/fonts/`；许可证随文件保存为 `Saira-OFL.txt`。
- 中文回退到系统黑体（Windows 的 Microsoft YaHei UI / Segoe UI）；设计参考中的游戏官方字体、标志、截图、立绘与文案均未使用。

## Python 依赖（通过 pip 安装）

- `mpv` / python-mpv `1.0.8`：Python 的 libmpv 绑定；许可证为 GPLv2+ 或 LGPLv2.1+ 双许可（见其源码头部）。
- `imageio-ffmpeg` `0.8.2`：仅开发/测试用，提供 FFmpeg 9.0.2 essentials 可执行文件来生成合成测试媒体；不用于播放个人媒体。
- `PySide6` `6.11.0`：本机由 Anaconda base 提供（项目 `.venv` 以 `--system-site-packages` 复用）；本机未改动 base 环境。原因见 README“本机虚拟环境说明”。

## 合成验证素材

`.local/validation-media/` 下的 MP4、MP3、FLAC、SRT、ASS 全部由 `media_library.playback.sample_media` 通过 FFmpeg 合成（测试图案、正弦提示音、脚本写的字幕文本），不包含用户媒体或第三方作品。


## Logo 素材（v1.14.0）

- 猫娘图标 `catgirl_icon_rounded_dark.ico` 与 `catgirl_icon_transparent.png` 来自用户提供的 `catgirl_icons_pack.zip`，由项目所有者 **迅猛攀登**（GitHub: RapidClimb）提供，使用 Google Gemini 生成，用作本应用 Logo、窗口/任务栏图标、exe 与安装器图标以及左上角 BrandMark。
- 素材放在 `src/media_library/assets/branding/`；GPL-3.0-only 是源代码许可证，不自动覆盖这些图片素材。来源与署名同时记录在 `src/media_library/assets/branding/README.md`。

## 分发前注意（v1.15.0 公开准备核对）

以下是工程核对清单，不构成法律意见；公开仓库改为公开、上传二进制或创建 Release 前，建议按实际分发方式复核：

- **项目源代码**：根 `LICENSE` 为 GNU GPL v3.0 only；`pyproject.toml` 使用 SPDX `GPL-3.0-only` 并附带 `license-files`。分发修改版 / 二进制时需随附许可证并提供对应源代码（包括打包脚本与修改）。
- **libmpv**：Windows 运行库来自 mpv 官方 CI 的 LGPL 构建（来源与 SHA-256 见上）；当前安装包 / 便携包会把 `libmpv-2.dll`、`LICENSE.LGPL`、`build-details.md` 与 `THIRD_PARTY.md` 放入 `app\libmpv` / `app\`。LGPL 组件分发应保留许可证与替换 / 重新链接的可行途径（DLL 独立存放于 `app\libmpv`），并确认能从官方来源取得对应源码及构建信息；不要把它说成 GPL-3.0-only 源文件的一部分。
- **PySide6**：来自 PyPI / 本机 Anaconda 环境时通常为 LGPLv3（或商业 / GPL 选项；以实际安装包内 licenses 为准），分发二进制时需随附 Qt / PySide6 的许可证文本与署名；本项目没有购买商业许可，不应暗示有商业再分发许可。
- **Pillow**（HPND）、**python-mpv / mpv**（GPLv2+ 或 LGPLv2.1+ 双许可）、**Python**（PSF）与 **imageio-ffmpeg**（仅开发依赖）各有自己的许可证，分发时以各上游发行包内的 LICENSE 为准并保留声明。
- **Saira 字体**：OFL 1.1，`Saira-OFL.txt` 随 `assets/fonts` 打包；保留版权与许可证文本，不改数字独立命名 / 授权含义。
- **Logo**：署名「迅猛攀登（GitHub: RapidClimb）提供，使用 Google Gemini 生成」，来源与授权说明见 `src/media_library/assets/branding/README.md`；GPL 并不自动覆盖该图片素材，若公开分发前需确认素材授权范围。
- **凭据**：TMDB API Key / Access Token 不得提交进仓库、日志、测试或截图；v1.16.0 起设置页输入保存在当前用户的 Windows 凭据管理器（`MediaLibrary/tmdb-api-key`），不写入 `data/config.json`；升级时旧明文值会自动迁出。不要将 `.local/`、`.dev-home/`、`data/`、`dist/`、`config.json` 或真实媒体加入 Git。

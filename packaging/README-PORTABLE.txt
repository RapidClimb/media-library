Media Library portable folder
=============================

This folder contains:
  app\MediaLibrary.exe   the program (keep the whole app\ folder together)

On first launch, Media Library creates the following next to this file:
  data\                   library database, settings, logs, bookmark icons
  待整理\
  游戏\ 番剧\ 视频\ 图片\ 音声\

Run app\MediaLibrary.exe. Keep the whole folder structure together; do not put
the app inside a read-only location such as Program Files. If you move the
folder, move all of its contents including data\ and the media folders.

For a normal installation with Start menu shortcut and uninstaller, use the
MediaLibrary-Setup installer built by packaging\build.ps1 instead.

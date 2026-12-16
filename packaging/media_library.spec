# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-directory build for Media Library.

Run through packaging/build.ps1. The .local/libmpv runtime is copied into
dist/MediaLibrary/libmpv by the build script after PyInstaller finishes.
"""

import os
from pathlib import Path

project_root = Path(os.environ.get("MEDIA_LIBRARY_PROJECT_ROOT", os.getcwd())).resolve()
src_dir = project_root / "src"
locales_dir = src_dir / "media_library" / "locales"
fonts_dir = src_dir / "media_library" / "assets" / "fonts"

datas = [
    (str(locales_dir / "zh_CN.json"), "media_library/locales"),
    (str(locales_dir / "en.json"), "media_library/locales"),
    (str(fonts_dir / "Saira.ttf"), "media_library/assets/fonts"),
    (str(fonts_dir / "Saira-OFL.txt"), "media_library/assets/fonts"),
]

a = Analysis(
    [str(project_root / "packaging" / "entry.py")],
    pathex=[str(src_dir)],
    binaries=[],
    datas=datas,
    hiddenimports=["mpv"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "ruff",
        "imageio_ffmpeg",
        "tkinter",
        "numpy",
        "pandas",
        "matplotlib",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MediaLibrary",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MediaLibrary",
)

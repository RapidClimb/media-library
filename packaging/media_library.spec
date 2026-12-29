# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-directory build for Media Library.

Run through packaging/build.ps1. The .local/libmpv runtime is copied into
dist/MediaLibrary/libmpv by the build script after PyInstaller finishes.
"""

import os
from pathlib import Path

import _pillow_heif
import pillow_heif
from PyInstaller.utils.hooks import collect_submodules

project_root = Path(os.environ.get("MEDIA_LIBRARY_PROJECT_ROOT", os.getcwd())).resolve()
src_dir = project_root / "src"
locales_dir = src_dir / "media_library" / "locales"
fonts_dir = src_dir / "media_library" / "assets" / "fonts"
branding_dir = src_dir / "media_library" / "assets" / "branding"
branding_icon = branding_dir / "catgirl_icon_rounded_dark.ico"

datas = [
    (str(locales_dir / "zh_CN.json"), "media_library/locales"),
    (str(locales_dir / "en.json"), "media_library/locales"),
    (str(locales_dir / "ja.json"), "media_library/locales"),
    (str(fonts_dir / "Saira.ttf"), "media_library/assets/fonts"),
    (str(fonts_dir / "Saira-OFL.txt"), "media_library/assets/fonts"),
    (str(branding_dir / "catgirl_icon_rounded_dark.ico"), "media_library/assets/branding"),
    (str(branding_dir / "catgirl_icon_transparent.png"), "media_library/assets/branding"),
    (str(branding_dir / "README.md"), "media_library/assets/branding"),
]

# Pillow's bundled AVIF/HEIF plugins are native extension packages.  pillow_heif
# puts its extension module and the MinGW runtime / libheif / libde265 / libx265
# DLLs at the site-packages root, so add them explicitly rather than relying on
# PyInstaller's optional hook coverage.
heif_site = Path(pillow_heif.__file__).resolve().parent.parent
heif_dll_patterns = (
    "libheif-*.dll",
    "libde265-*.dll",
    "libx265-*.dll",
    "libgcc_s_seh-*.dll",
    "libstdc++-*.dll",
    "libwinpthread-*.dll",
)
heif_binaries: list[tuple[str, str]] = [
    (str(Path(_pillow_heif.__file__).resolve()), "."),
]
for pattern in heif_dll_patterns:
    heif_binaries.extend((str(path), ".") for path in sorted(heif_site.glob(pattern)))
plugin_binaries = heif_binaries
# QtPdf / QtPdfWidgets ship inside PySide6; list them explicitly so the
# frozen app always carries the PDF view and its Qt6Pdf DLLs.
pdf_hiddenimports = ["PySide6.QtPdf", "PySide6.QtPdfWidgets"]
plugin_hiddenimports = sorted(
    {
        *collect_submodules("pillow_avif"),
        "pillow_avif",
        "pillow_avif.AvifImagePlugin",
        "pillow_avif._avif",
        "_pillow_heif",
        *collect_submodules("pillow_heif"),
    }
)

a = Analysis(
    [str(project_root / "packaging" / "entry.py")],
    pathex=[str(src_dir)],
    binaries=plugin_binaries,
    datas=datas,
    hiddenimports=[
        "mpv",
        "media_library.media_worker",
        "media_library.media_worker_client",
        "media_library.media_parse",
        "media_library.worker_lanes",
        "media_library.worker_pdf",
        *plugin_hiddenimports,
        *pdf_hiddenimports,
    ],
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
    icon=str(branding_icon),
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

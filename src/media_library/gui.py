"""Qt desktop launcher for Media Library.

This is the only product entry point that composes the headless application
bootstrap with Qt and the UI layer.  Keeping it separate from
:mod:`media_library.app` keeps the composition root importable without loading
Qt widgets or any ``media_library.ui`` module.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Sequence

from . import __version__

logger = logging.getLogger(__name__)


def main(argv: Sequence[str] | None = None) -> int:
    """Start the desktop application and return its exit code."""
    qt_argv = list(sys.argv if argv is None else argv)
    if "--media-worker" in qt_argv:
        from .media_worker import main as worker_main

        return worker_main()
    if "--self-check" in qt_argv:
        from .selfcheck import run_self_check

        return run_self_check()
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .app import AppInstanceError, bootstrap, release_instance_lock
    from .ui.main_window import MainWindow
    from .ui.theme import apply_app_style

    app = QApplication(qt_argv)
    app.setApplicationName("MediaLibrary")
    app.setOrganizationName("MediaLibrary")
    app.setApplicationVersion(__version__)
    apply_app_style(app)

    try:
        context = bootstrap(single_instance=True)
    except AppInstanceError as exc:
        QMessageBox.information(None, "Media Library", str(exc))
        return 1
    except OSError as exc:
        logger.exception("Application startup failed (writable folder)")
        QMessageBox.critical(
            None,
            "Media Library",
            "Media Library could not write its runtime data.\n\n"
            "无法写入运行数据目录。请把程序放到本机可写文件夹，或把 "
            "MEDIA_LIBRARY_HOME 指向可写目录；不要使用 Program Files、"
            "只读网络位置或受保护的系统目录。\n\n"
            f"{exc}",
        )
        return 1
    except Exception as exc:
        logger.exception("Application startup failed")
        QMessageBox.critical(
            None,
            "Media Library",
            f"Media Library could not start.\n\n无法启动媒体库。\n\n{exc}",
        )
        return 1

    apply_app_style(app, context.settings.theme, context.settings.language)
    window = MainWindow(context)
    window.show()
    exit_code = app.exec()
    release_instance_lock()
    logger.info("Media Library exited with code %s", exit_code)
    return exit_code

"""Verify the media worker IPC contract in source or frozen executable mode."""

from __future__ import annotations

import argparse
import io
import os
import sys
import tempfile
import time
import traceback
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SCRIPTS = ROOT / "scripts"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from PIL import Image  # noqa: E402
from safe_removal import remove_safe_tree, require_managed_descendant  # noqa: E402

from media_library.media_worker_client import MediaWorkerClient  # noqa: E402
from media_library.worker_protocol import PROTOCOL_VERSION  # noqa: E402

LOCAL_ROOT = ROOT / ".local"
WORK_ROOT = LOCAL_ROOT / "worker-verify"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _write_text_pdf(path: Path, pages: int = 2) -> None:
    """Create a structurally valid multi-page PDF without Qt or network."""
    catalog = b"<< /Type /Catalog /Pages 2 0 R >>"
    font = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    all_objects: list[bytes] = [catalog, b"", font]
    kids: list[str] = []
    for index in range(pages):
        content = f"BT /F1 18 Tf 40 {220 + index} Td (Verify page {index + 1}) Tj ET".encode()
        content_obj = len(all_objects) + 1
        all_objects.append(
            f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream"
        )
        page_obj = len(all_objects) + 1
        all_objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj} 0 R >>"
            ).encode()
        )
        kids.append(f"{page_obj} 0 R")
    all_objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {pages} >>".encode()
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, body in enumerate(all_objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode())
        out.write(body)
        out.write(b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(all_objects) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(
        (
            f"trailer\n<< /Size {len(all_objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
        ).encode()
    )
    path.write_bytes(out.getvalue())


def _write_cbz(path: Path) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for index in range(2):
            buffer = io.BytesIO()
            Image.new("RGB", (120, 160), (30 + index * 40, 80, 140)).save(buffer, "PNG")
            archive.writestr(f"page-{index + 1}.png", buffer.getvalue())


def _build_command(args: argparse.Namespace) -> list[str]:
    if args.exe:
        exe = Path(args.exe).resolve()
        if not exe.is_file():
            raise FileNotFoundError(f"frozen executable not found: {exe}")
        return [str(exe), "--media-worker"]
    interpreter = args.python or sys.executable
    return [interpreter, "-m", "media_library.media_worker"]


def _prepare_work_dir(raw: str | None) -> tuple[Path, bool]:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    if raw:
        work_dir = require_managed_descendant(Path(raw), WORK_ROOT, "--work-dir")
        if work_dir.exists():
            raise ValueError(
                f"--work-dir already exists; choose a fresh directory instead of deleting it: "
                f"{work_dir}"
            )
        work_dir.mkdir(parents=True)
        return work_dir, True
    return Path(tempfile.mkdtemp(prefix="worker-verify-", dir=WORK_ROOT)), True


def run_verification(args: argparse.Namespace) -> list[str]:
    work_dir, _owned = _prepare_work_dir(args.work_dir)
    home = work_dir / "home"
    home.mkdir()
    previous_home = os.environ.get("MEDIA_LIBRARY_HOME")
    os.environ["MEDIA_LIBRARY_HOME"] = str(home)
    previous_pythonpath = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = os.pathsep.join(
        item for item in (str(SRC), previous_pythonpath or "", str(ROOT / "tests")) if item
    )
    command = _build_command(args)
    client = MediaWorkerClient(timeout=60.0, command=command)
    pids: tuple[int, ...] = ()
    checks: list[str] = []
    try:
        pids = client.pids
        ping = client.request("ping")
        if not isinstance(ping, dict) or ping.get("pong") is not True:
            raise AssertionError(f"unexpected ping response: {ping!r}")
        if ping.get("protocol_version") != PROTOCOL_VERSION:
            raise AssertionError(f"protocol version mismatch: {ping!r}")
        pids = client.pids
        checks.append(f"ping v{PROTOCOL_VERSION}")

        rgb_path = work_dir / "rgb.png"
        Image.new("RGB", (32, 20), (12, 34, 56)).save(rgb_path)
        rgb_bytes, rgb_mime = client.decode_image(rgb_path)
        if rgb_mime != "png":
            raise AssertionError(f"unexpected RGB mime: {rgb_mime}")
        with Image.open(io.BytesIO(rgb_bytes)) as image:
            if image.size != (32, 20):
                raise AssertionError(f"unexpected RGB size: {image.size}")
        alpha_path = work_dir / "alpha.png"
        alpha = Image.new("RGBA", (24, 24), (0, 0, 0, 0))
        for x in range(24):
            for y in range(12):
                alpha.putpixel((x, y), (200, 30, 40, 255))
        alpha.save(alpha_path)
        alpha_bytes, alpha_mime = client.decode_image(alpha_path)
        if alpha_mime != "png":
            raise AssertionError(f"unexpected alpha mime: {alpha_mime}")
        with Image.open(io.BytesIO(alpha_bytes)) as decoded:
            if decoded.mode != "RGBA" or decoded.convert("RGBA").getpixel((0, 0))[3] != 255:
                raise AssertionError("alpha channel not preserved")
            if decoded.convert("RGBA").getpixel((0, 23))[3] != 0:
                raise AssertionError("transparent pixel was not preserved")
        checks.append("decode_image RGB+alpha")

        small_txt = work_dir / "small.txt"
        small_txt.write_text("First chapter\n\nhello frozen worker\n", encoding="utf-8")
        small_book = client.load_book(small_txt)
        if "hello frozen worker" not in small_book.chapters[0].text:
            raise AssertionError("small TXT content mismatch")
        large_txt = work_dir / "large.txt"
        payload = ("Large UTF-8 text line with 中文 content.\n" * 400_000).encode("utf-8")
        if len(payload) <= 16 * 1024 * 1024:
            payload = payload + b"x" * (17 * 1024 * 1024 - len(payload) + 16)
        large_txt.write_bytes(payload)
        large_book = client.load_book(large_txt, timeout=60.0)
        if sum(len(chapter.text.encode("utf-8")) for chapter in large_book.chapters) != len(
            payload
        ):
            raise AssertionError("large TXT payload length mismatch")
        checks.append("load_book small+large TXT")

        pdf_path = work_dir / "sample.pdf"
        _write_text_pdf(pdf_path, pages=2)
        probe = client.pdf_probe(pdf_path, timeout=60.0)
        if probe.status != "ok" or probe.page_count != 2 or len(probe.sizes) != 2:
            raise AssertionError(f"unexpected PDF probe result: {probe!r}")
        rendered = client.pdf_render_page(pdf_path, 0, width=180, height=180, timeout=60.0)
        if not rendered.ok or not rendered.data:
            raise AssertionError(f"unexpected PDF render result: {rendered!r}")
        with Image.open(io.BytesIO(rendered.data)) as page_image:
            if page_image.width <= 0 or page_image.height <= 0:
                raise AssertionError("invalid rendered PDF page")
        checks.append("pdf_probe+pdf_render_page")

        cbz_path = work_dir / "sample.cbz"
        _write_cbz(cbz_path)
        comic_page = client.read_comic_page(cbz_path, "page-1.png", timeout=60.0)
        if not comic_page.startswith(b"\x89PNG"):
            raise AssertionError("comic page is not PNG")
        checks.append("read_comic_page")

        nfo_path = work_dir / "movie.nfo"
        nfo_path.write_text(
            "<movie><title>Frozen Verify</title><plot>Smoke</plot></movie>", encoding="utf-8"
        )
        nfo = client.parse_local_media(nfo_path, "nfo_file")
        if nfo is None or nfo.get("source_id") != "nfo":
            raise AssertionError(f"unexpected NFO parse: {nfo!r}")
        lrc_path = work_dir / "song.lrc"
        lrc_path.write_text("[ti:Verify]\n[00:01.00]hello\n", encoding="utf-8")
        lrc = client.parse_local_media(lrc_path, "lrc_file")
        if lrc is None or lrc.get("source_id") != "lrc":
            raise AssertionError(f"unexpected LRC parse: {lrc!r}")
        checks.append("nfo+lrc")

        pids = client.pids or pids
        client.close()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and any(_pid_alive(pid) for pid in pids):
            time.sleep(0.05)
        lingering = [pid for pid in pids if _pid_alive(pid)]
        if lingering:
            raise AssertionError(f"worker processes still alive after close: {lingering}")
        if client.running or client.pid is not None:
            raise AssertionError("worker client still reports a running process after close")
        checks.append(f"clean close ({len(pids)} pid)")
        return checks
    finally:
        try:
            client.close()
        except Exception:
            pass
        if previous_home is None:
            os.environ.pop("MEDIA_LIBRARY_HOME", None)
        else:
            os.environ["MEDIA_LIBRARY_HOME"] = previous_home
        if previous_pythonpath is None:
            os.environ.pop("PYTHONPATH", None)
        else:
            os.environ["PYTHONPATH"] = previous_pythonpath
        remove_safe_tree(work_dir, WORK_ROOT)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", help="frozen MediaLibrary.exe path")
    parser.add_argument("--python", help="Python interpreter for source mode")
    parser.add_argument(
        "--work-dir",
        help="fresh temporary work directory inside .local/worker-verify (removed after the run)",
    )
    args = parser.parse_args(argv)
    try:
        checks = run_verification(args)
    except Exception as exc:
        print(f"verify_frozen_worker failed: {exc}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        return 1
    print("verify_frozen_worker OK: " + ", ".join(checks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

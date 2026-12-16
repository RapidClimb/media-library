from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_installer_defaults_to_first_non_system_fixed_drive() -> None:
    raw = (PROJECT_ROOT / "packaging" / "MediaLibrary.iss").read_bytes()
    # Windows PowerShell 5.1 and ISCC need the BOM to read the Chinese messages.
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")

    assert "DefaultDirName={code:GetDefaultInstallDir}" in text
    assert "UsePreviousAppDir=yes" in text
    assert "function GetDriveTypeW(RootPathName: String): UINT;" in text
    assert "GetDriveTypeW(DriveRoot) = DRIVE_FIXED" in text
    assert "DriveLetter <> SystemDrive" in text
    # Single-drive machines keep the previous per-user fallback.
    assert "Result := ExpandConstant('{localappdata}\\Programs\\MediaLibrary');" in text
    # The catgirl icon is embedded in the installer and shortcuts are on by default.
    assert (
        "SetupIconFile=..\\src\\media_library\\assets\\branding\\catgirl_icon_rounded_dark.ico"
        in text
    )
    desktop_task = next(line for line in text.splitlines() if 'Name: "desktopicon"' in line)
    assert "unchecked" not in desktop_task
    assert "Tasks: desktopicon" in text


def test_build_spec_ships_and_embeds_catgirl_icon() -> None:
    spec = (PROJECT_ROOT / "packaging" / "media_library.spec").read_text(encoding="utf-8")
    assert 'branding_dir = src_dir / "media_library" / "assets" / "branding"' in spec
    assert 'catgirl_icon_rounded_dark.ico"), "media_library/assets/branding"' in spec
    assert 'catgirl_icon_transparent.png"), "media_library/assets/branding"' in spec
    assert "icon=str(branding_icon)" in spec
    branding = PROJECT_ROOT / "src" / "media_library" / "assets" / "branding"
    assert (branding / "catgirl_icon_rounded_dark.ico").stat().st_size > 50_000
    assert (branding / "catgirl_icon_transparent.png").stat().st_size > 500_000

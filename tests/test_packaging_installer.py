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

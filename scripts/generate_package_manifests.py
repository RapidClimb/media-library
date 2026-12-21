"""Generate winget and Scoop manifests from verified release SHA-256 values.

The release workflow writes ``SHA256SUMS.txt`` next to the installer and
portable zip.  This script reads that file (or an explicit candidate checksum
file) and rewrites the manifests under ``packaging/winget`` and
``packaging/scoop``.  It never downloads or publishes anything.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
VERSION_LINE = re.compile(r'^__version__\s*=\s*"([^"]+)"\s*$', re.MULTILINE)
CHECKSUM_LINE = re.compile(r"^([0-9a-fA-F]{64})  (.+)$")

REPOSITORY = "RapidClimb/media-library"
PACKAGE_IDENTIFIER = "RapidClimb.MediaLibrary"
WINGET_MANIFEST_VERSION = "1.12.0"
DESCRIPTION = (
    "Local-first Windows desktop library for games, anime, videos, images, "
    "audio works and website bookmarks, with built-in playback, reading and "
    "optional full-text search."
)
SHORT_DESCRIPTION = "Local-first Windows desktop media library"


def read_version(root: Path) -> str:
    init_text = (root / "src" / "media_library" / "__init__.py").read_text(encoding="utf-8")
    match = VERSION_LINE.search(init_text)
    if not match:
        raise ValueError("src/media_library/__init__.py has no __version__ assignment")
    version = match.group(1)
    if not SEMVER.match(version):
        raise ValueError(f"__version__ {version!r} is not SemVer")
    return version


def read_checksums(path: Path) -> dict[str, str]:
    checksums: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        match = CHECKSUM_LINE.match(line.strip())
        if not match:
            raise ValueError(f"Malformed checksum line in {path}: {line!r}")
        digest, name = match.groups()
        checksums[name] = digest.lower()
    return checksums


def expected_assets(version: str) -> tuple[str, str]:
    return (
        f"MediaLibrary-Setup-{version}.exe",
        f"MediaLibrary-{version}-portable.zip",
    )


def _yaml_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _schema_header(kind: str) -> str:
    schema = f"https://aka.ms/winget-manifest.{kind}.{WINGET_MANIFEST_VERSION}.schema.json"
    return f"# yaml-language-server: $schema={schema}"


def winget_manifests(version: str, installer_sha256: str) -> dict[str, str]:
    installer_name, _ = expected_assets(version)
    release_base = f"https://github.com/{REPOSITORY}/releases/download/v{version}"
    installer_url = f"{release_base}/{installer_name}"

    version_yaml = "\n".join(
        [
            _schema_header("version"),
            f"PackageIdentifier: {PACKAGE_IDENTIFIER}",
            f"PackageVersion: {version}",
            "DefaultLocale: zh-CN",
            "ManifestType: version",
            f"ManifestVersion: {WINGET_MANIFEST_VERSION}",
            "",
        ]
    )
    installer_yaml = "\n".join(
        [
            _schema_header("installer"),
            f"PackageIdentifier: {PACKAGE_IDENTIFIER}",
            f"PackageVersion: {version}",
            "InstallerType: inno",
            "Scope: user",
            "InstallModes:",
            "  - interactive",
            "  - silent",
            "  - silentWithProgress",
            "InstallerLocale: zh-CN",
            "UpgradeBehavior: install",
            "Installers:",
            "  - Architecture: x64",
            f"    InstallerUrl: {installer_url}",
            f"    InstallerSha256: {installer_sha256.upper()}",
            "ManifestType: installer",
            f"ManifestVersion: {WINGET_MANIFEST_VERSION}",
            "",
        ]
    )
    locale_yaml = "\n".join(
        [
            _schema_header("defaultLocale"),
            f"PackageIdentifier: {PACKAGE_IDENTIFIER}",
            f"PackageVersion: {version}",
            "PackageLocale: zh-CN",
            "Publisher: RapidClimb",
            f"PublisherUrl: https://github.com/{REPOSITORY}",
            f"PublisherSupportUrl: https://github.com/{REPOSITORY}/issues",
            "PackageName: Media Library",
            f"PackageUrl: https://github.com/{REPOSITORY}",
            "License: GPL-3.0-only",
            f"LicenseUrl: https://github.com/{REPOSITORY}/blob/main/LICENSE",
            f"ShortDescription: {_yaml_quote(SHORT_DESCRIPTION)}",
            f"Description: {_yaml_quote(DESCRIPTION)}",
            "Tags:",
            "  - media-library",
            "  - media-manager",
            "  - games",
            "  - anime",
            "  - video",
            "  - image",
            "  - audio",
            "  - bookmarks",
            "ManifestType: defaultLocale",
            f"ManifestVersion: {WINGET_MANIFEST_VERSION}",
            "",
        ]
    )
    return {
        f"winget/manifests/r/RapidClimb/MediaLibrary/{version}/{PACKAGE_IDENTIFIER}.yaml": (
            version_yaml
        ),
        f"winget/manifests/r/RapidClimb/MediaLibrary/{version}/"
        f"{PACKAGE_IDENTIFIER}.installer.yaml": installer_yaml,
        f"winget/manifests/r/RapidClimb/MediaLibrary/{version}/"
        f"{PACKAGE_IDENTIFIER}.locale.zh-CN.yaml": locale_yaml,
    }


def scoop_manifest(version: str, portable_sha256: str) -> dict[str, object]:
    _, portable_name = expected_assets(version)
    url = f"https://github.com/{REPOSITORY}/releases/download/v{version}/{portable_name}"
    sums_url = f"https://github.com/{REPOSITORY}/releases/download/v$version/SHA256SUMS.txt"
    return {
        "version": version,
        "description": DESCRIPTION,
        "homepage": f"https://github.com/{REPOSITORY}",
        "license": "GPL-3.0-only",
        "architecture": {
            "64bit": {
                "url": url,
                "hash": portable_sha256.lower(),
                "extract_dir": "app",
            }
        },
        "shortcuts": [["MediaLibrary.exe", "Media Library"]],
        "checkver": {"github": f"https://github.com/{REPOSITORY}"},
        "autoupdate": {
            "architecture": {
                "64bit": {
                    "url": (
                        f"https://github.com/{REPOSITORY}/releases/download/"
                        f"v$version/MediaLibrary-$version-portable.zip"
                    ),
                    "hash": {
                        "url": sums_url,
                        "find": ("(?m)^([a-fA-F0-9]{64})\\s+MediaLibrary-$version-portable\\.zip$"),
                    },
                }
            }
        },
        "notes": (
            "Portable build. Builds are currently unsigned, so Windows SmartScreen "
            "may show an unknown publisher; verify the SHA-256 against the GitHub release."
        ),
    }


def generate(checksums_path: Path, root: Path = PROJECT_ROOT) -> list[Path]:
    version = read_version(root)
    installer_name, portable_name = expected_assets(version)
    checksums = read_checksums(checksums_path)
    missing = [name for name in (installer_name, portable_name) if name not in checksums]
    if missing:
        raise ValueError(f"Missing checksum entries: {', '.join(missing)}")

    written: list[Path] = []
    for relative, text in winget_manifests(version, checksums[installer_name]).items():
        target = root / "packaging" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        written.append(target)

    scoop_path = root / "packaging" / "scoop" / "media-library.json"
    scoop_path.parent.mkdir(parents=True, exist_ok=True)
    scoop_path.write_text(
        json.dumps(scoop_manifest(version, checksums[portable_name]), ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    written.append(scoop_path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--checksums",
        type=Path,
        default=PROJECT_ROOT / "dist" / "SHA256SUMS.txt",
        help="Path to the release SHA256SUMS.txt file",
    )
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    args = parser.parse_args(argv)
    try:
        written = generate(args.checksums.resolve(), args.root.resolve())
    except (OSError, ValueError) as exc:
        print(f"manifest generation failed: {exc}")
        return 1
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

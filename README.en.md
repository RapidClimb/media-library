<p align="center">
  <img src="src/media_library/assets/branding/catgirl_icon_transparent.png" width="112" alt="Media Library logo">
</p>

<h1 align="center">Media Library</h1>

<p align="center"><strong>Your existing folders, now a media library.</strong></p>

<p align="center">Games, anime, videos, images, voice/ASMR works, and website bookmarks in one local-first Windows desktop library.</p>

<p align="center">
  <a href="https://github.com/RapidClimb/media-library/releases/latest"><img src="https://img.shields.io/github/v/release/RapidClimb/media-library?style=flat-square" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/license-GPL--3.0--only-blue?style=flat-square" alt="License: GPL-3.0-only">
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D6?style=flat-square" alt="Windows 10/11 x64">
  <img src="https://img.shields.io/badge/Python-3.14%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.14+">
</p>

![Media Library main window](docs/screenshots/default-light.png)

[中文 README](README.md) · [Features](#features) · [Install](#install) · [Quick start](#quick-start) · [Documentation](#documentation) · [Contributing and feedback](#contributing-and-feedback) · [Known limitations](#known-limitations)

> **Version note:** **1.17.3** is the current release candidate (final build and verification completed 2027-01-01 after the second-review fixes for cross-version rollback, artifact provenance, worker cancellation/timeout and self-check reporting; not publicly released yet and awaiting GitHub release authorization). **1.17.2** (published 2026-12-26) remains the latest public release. The 1.17.3 installer and portable package have passed local frozen verification and build-provenance checks; public downloads from [GitHub Releases](https://github.com/RapidClimb/media-library/releases/latest) are still v1.17.2 and should be verified against `SHA256SUMS.txt`.

Media Library never asks you to rename, move, or import files. It indexes your existing folders in place and brings collections scattered across drives into one place: searchable, playable, readable, and safe to tidy up. No account and no telemetry. Apart from online metadata lookups and update checks that you start yourself, it works fully offline.

## Why Media Library

- **Your folders stay yours** — every top-level file or folder becomes a library item; nothing is renamed, moved, or split up.
- **Local first** — catalog database, settings, cover cache, and logs live under `data\` in the install root. Media files stay where they are.
- **Reversible by design** — scanning, health checks, duplicate search, and similar-image grouping are read-only. Moves can be undone, and database migrations create and verify a snapshot first.
- **Clear boundaries** — online metadata is never written by scanning or startup; provider fields are bound only after you explicitly fetch or confirm, and manual fields always win. No automatic file moves, no DRM circumvention, and no background update checks.

## Features

- **One catalog, easy to search** — games, anime, videos, images, voice/ASMR, and website bookmarks; favorites, ratings, multi-condition filters, and keyword search. Virtual Collections and Mixed Collections group items across categories without moving files.
- **Play, read, and view** — a built-in player for video and audio with subtitles, audio tracks, speed control, A-B loop, playlists, LRC lyrics, chapters, resume, and completion tracking; a reader for TXT, DRM-free EPUB, DOCX, read-only PDF, and CBZ / ZIP comics with TOC, bookmarks, progress, and Continue Reading. Text reading offers font-size presets plus A− / A+ fine tuning; comics offer standard and immersive modes with overlay controls; PDF offers continuous scrolling, page navigation, and zoom presets; image support includes folder and collection albums, asynchronous decoding, zoom, pan, fullscreen, and AVIF / HEIC / HEIF.
- **Full-text search that takes you there** — search TXT / EPUB bodies, subtitles, LRC, and NFO. TXT / EPUB hits jump to the matching passage in the reader and highlight it.
- **Metadata when you want it** — read NFO / ComicInfo / EPUB / audio tags and sidecar covers, and define editable filename regex derivation rules. Online sources include Steam, Bangumi, VNDB, optional TMDB, and manual DLsite lookup through a public read-only API.
- **Tidy up safely** — preview imports, set ignore rules per folder, check library health, relocate roots, recover moved items by content fingerprint, and undo moves. Read-only disk usage, duplicate-file search, and similar-image grouping.
- **Backups and self-checks** — database backup / restore, readable metadata JSON export, `--self-check`, and redacted diagnostics bundles. TMDB credentials stay in Windows Credential Manager.
- **What changed in 1.17.3** — data reliability, security, and lifecycle hardening: serialized restore / backup with persistent rollback states, proxy credentials moved to Credential Manager, legacy plaintext secrets stripped, isolated parsing workers with resource budgets, automatic restart after restore, corrupt-state backups, close waiting for background jobs, scan cancellation, crash / concurrency regressions, and guarded recursive cleanup in maintenance scripts. The 2027-01-01 review rounds also reject linked restore targets, force post-restore shutdown without recording old game sessions, pause job and game-timer writes during restore, share the GUI single-instance lock with self-check, hold the lock while writing the self-check report, bound worker stdin and cancel-notice writes, protect timeout cleanup by worker generation, verify old-schema rollback before startup migration, and bind the installer and portable package bytes to the source commit through a build manifest.
- **New in 1.17.2** — comic reading modes with per-item and per-series memory, ordered reading and watch queues, smart collections, include/exclude tag filtering and drag-to-tag, search preview, multi-image comparison, portable metadata export, game completion states and a full-screen game browser, a first-run wizard, an unavailable-items buffer, and duplicate-page detection.

## Install

Official downloads and checksums are on [GitHub Releases](https://github.com/RapidClimb/media-library/releases/latest).

- **Installer** `MediaLibrary-Setup-*.exe`: per-user install, no administrator rights required. Upgrades replace only `app\` and keep `data\` and your media folders.
- **Portable** `MediaLibrary-*-portable.zip`: extract it and run `app\MediaLibrary.exe`.
- Requires **Windows 10 / 11 x64**. Current builds are unsigned, so SmartScreen may warn about an unknown publisher. Verify downloads against `SHA256SUMS.txt` in the release.

```powershell
Get-FileHash .\MediaLibrary-Setup-*.exe -Algorithm SHA256
```

## Quick start

1. Launch the app. First run creates `data\`, the five category folders (`游戏`, `番剧`, `视频`, `图片`, `音声`), `混合合集\`, and the retained `待整理\`.
2. Add existing folders in Manage folders, then click Scan library.
3. Select an item to see its details on the right. Double-click or use the action buttons to play or open it, edit metadata, add tags, or rate it.

## Data and privacy

- Library data lives under `data\` in the install root: `library.db`, `config.json`, `covers\`, `thumbs\`, `logs\`, `backups\`, and more. The portable build works the same way.
- No account and no telemetry. Network access happens only for online metadata lookups, cover downloads, and update checks that you start.
- Update checks run only after Settings → About → Check for updates… and read the GitHub release version, notes, and SHA-256. They never check in the background, download, or install anything.
- TMDB credentials are stored only in Windows Credential Manager for the current user or supplied through environment variables. They are never written to `config.json`, logs, or the repository. See [SECURITY.md](SECURITY.md).

<details>
<summary><strong>More screenshots</strong></summary>

| Dark theme | Built-in player |
|---|---|
| ![Dark theme](docs/screenshots/dark.png) | ![Built-in player](docs/screenshots/player.png) |

| Metadata editor | Settings |
|---|---|
| ![Metadata editor](docs/screenshots/metadata.png) | ![Settings](docs/screenshots/settings.png) |

</details>

## Documentation

- [Current status and release snapshot](docs/STATUS.md) · [Documentation index](docs/README.md)
- [Architecture](docs/architecture/ARCHITECTURE.md) · [Module dependencies and layering](docs/architecture/DEPENDENCIES.md) · [Design system](docs/architecture/DESIGN_SYSTEM.md) · [Source extension guide](docs/architecture/EXTENDING.md) · [Product and technical decisions](docs/architecture/DECISIONS.md) · [Security model and trust boundaries](docs/architecture/SECURITY_MODEL.md)
- [Project map](docs/reference/PROJECT_MAP.md) · [Benchmarks](docs/reference/BENCHMARK.md) · [Third-party components](docs/reference/THIRD_PARTY.md)
- [Metadata guide](docs/guides/METADATA.md) · [Packaging and self-checks](docs/guides/PACKAGING.md) · [Code-signing assessment](docs/guides/CODE_SIGNING.md)
- [Contributing guide](CONTRIBUTING.md) · [Changelog](docs/CHANGELOG.md) · [Roadmap](docs/ROADMAP.md) · [Japanese UI terminology](docs/architecture/JAPANESE_UI_TERMINOLOGY.md)
- [v1.17.3 release notes](docs/releases/v1.17.3.md) · [v1.17.2](docs/releases/v1.17.2.md) · [v1.17.1](docs/releases/v1.17.1.md) · [v1.17.0](docs/releases/v1.17.0.md)
- [History archive](docs/history/) (redacted historical documents and pre-compression snapshots)

## Contributing and feedback

- For bugs or feature ideas, check the [issue templates](https://github.com/RapidClimb/media-library/issues/new/choose) and [SECURITY.md](SECURITY.md), then open a GitHub Issue; report vulnerabilities privately.
- For code contributions, read [CONTRIBUTING.md](CONTRIBUTING.md). `main` requires a branch, a pull request, and all required checks.
- This is a local-first, no-telemetry Windows desktop tool. Before design or data-related changes, read [DECISIONS.md](docs/architecture/DECISIONS.md) and [DESIGN_SYSTEM.md](docs/architecture/DESIGN_SYSTEM.md).

## Known limitations

- Windows 10 / 11 x64 only; no macOS or Linux builds.
- Builds are unsigned and have no automatic updates. The installer and portable package have not yet been verified on a second clean machine.
- The reader does not support CBR / RAR, DRM-protected EPUB, MOBI / AZW3, legacy `.doc`, or `.odt`. The first DOCX version reflows text and does not preserve original fonts, colors, images, annotations, revisions, or macros. PDF viewing is read-only: editing, annotations, forms, JavaScript, and full-text search are not supported. DOCX and PDF are not yet included in full-text indexing or in-app search.
- Full-text search reads bounded local text sources. Queries shorter than three characters fall back to `LIKE` and may be slow on large libraries. Subtitle, LRC, and NFO hits show a read-only snippet without seeking the playback timeline.
- Image decoding enforces a shared limit of **48 MP (48,000,000 pixels)**: oversized thumbnails, covers, bookmark icons, comic pages, similar-image scans, image viewer inputs, and self-check inputs are rejected before decoding with an error that states the pixel limit.
- Large-library benchmarks use synthetic data at the service layer; they do not represent real libraries, real disk I/O, or desktop rendering performance.
- No plugin system, generic custom fields, or store / emulator configuration yet.

## License

Source code is licensed under [GPL-3.0-only](LICENSE). Third-party libraries, fonts, and logo attribution are documented in [docs/reference/THIRD_PARTY.md](docs/reference/THIRD_PARTY.md). Logo image assets are provided by the project owner and are not automatically covered by the source-code license.

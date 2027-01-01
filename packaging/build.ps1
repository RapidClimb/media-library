<#
.SYNOPSIS
Build the portable app folder, portable zip, and Inno Setup installer.

.DESCRIPTION
Run from any directory; paths are resolved from this script's location.
Requires a Python environment with PyInstaller (pass -Python or set
MEDIA_LIBRARY_PYTHON), .local\libmpv\libmpv-2.dll, and Inno Setup 7
(ISCC.exe). Use -SkipInstaller to build only the portable folder.
#>
#requires -Version 7.0
[CmdletBinding()]
param(
    [switch]$SkipInstaller,
    [switch]$SkipPortable,
    [switch]$SkipLibmpvHashCheck,
    [string]$InnoCompiler = '',
    [string]$DistDir = '',
    [string]$Python = ''
)

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$safeRemoval = Join-Path $projectRoot 'scripts\SafeRemoval.ps1'
if (-not (Test-Path -LiteralPath $safeRemoval -PathType Leaf)) {
    throw "Missing project safety helper: $safeRemoval"
}
. $safeRemoval
Set-Location -LiteralPath $projectRoot

$python = $Python
if ([string]::IsNullOrWhiteSpace($python)) {
    $python = $env:MEDIA_LIBRARY_PYTHON
}
if ([string]::IsNullOrWhiteSpace($python)) {
    $python = Join-Path $projectRoot '.venv\Scripts\python.exe'
}
if (-not (Test-Path -LiteralPath $python)) {
    throw "Python interpreter not found: $python. Create .venv and install .[dev] first, or pass -Python <path>."
}
$version = (& $python -c "import media_library; print(media_library.__version__)").Trim()
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($version)) {
    throw 'Could not read media_library.__version__.'
}

$libmpvSource = Join-Path $projectRoot '.local\libmpv'
$libmpvDll = Join-Path $libmpvSource 'libmpv-2.dll'
if (-not (Test-Path -LiteralPath $libmpvDll)) {
    throw "libmpv runtime missing: $libmpvDll. See docs\reference\THIRD_PARTY.md."
}
$expectedHash = 'c15bf9e44d671ecdb6dff648e84e0611a5fe10f7251567ddf9995bf8d0c75af5'
$actualHash = (Get-FileHash -LiteralPath $libmpvDll -Algorithm SHA256).Hash.ToLowerInvariant()
if (-not $SkipLibmpvHashCheck -and $actualHash -ne $expectedHash) {
    throw "libmpv SHA-256 mismatch: $actualHash (expected $expectedHash). Use -SkipLibmpvHashCheck only after recording a new verified runtime in docs\reference\THIRD_PARTY.md."
}

$distDir = if ([string]::IsNullOrWhiteSpace($DistDir)) {
    Join-Path $projectRoot 'dist'
} elseif ([IO.Path]::IsPathRooted($DistDir)) {
    [IO.Path]::GetFullPath($DistDir)
} else {
    [IO.Path]::GetFullPath((Join-Path $projectRoot $DistDir))
}
$workDir = Join-Path $projectRoot 'build\pyinstaller'
$appDir = Join-Path $distDir 'MediaLibrary'
$installerDir = Join-Path $distDir 'installer'
$spec = Join-Path $PSScriptRoot 'media_library.spec'
$portableZip = $null
$installer = $null

$env:MEDIA_LIBRARY_PROJECT_ROOT = $projectRoot

Write-Host "== Media Library $version packaging =="
Write-Host '== PyInstaller (windowed, one-dir) =='
& $python -m PyInstaller --noconfirm --clean --distpath $distDir --workpath $workDir $spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }

if (-not (Test-Path -LiteralPath (Join-Path $appDir 'MediaLibrary.exe'))) {
    throw "Built executable missing: $appDir\MediaLibrary.exe"
}

Write-Host '== Copy libmpv runtime + license/third-party notices =='
$runtimeDir = Join-Path $appDir 'libmpv'
New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
foreach ($name in @('libmpv-2.dll', 'LICENSE.LGPL', 'build-details.md')) {
    $source = Join-Path $libmpvSource $name
    if (-not (Test-Path -LiteralPath $source)) { throw "Missing runtime file: $source" }
    Copy-Item -LiteralPath $source -Destination (Join-Path $runtimeDir $name) -Force
}
Copy-Item -LiteralPath (Join-Path $projectRoot 'docs\reference\THIRD_PARTY.md') -Destination (Join-Path $appDir 'THIRD_PARTY.md') -Force
Copy-Item -LiteralPath (Join-Path $projectRoot 'LICENSE') -Destination (Join-Path $appDir 'LICENSE') -Force

Write-Host '== Copy Pillow plugin license notices =='
# The venv may expose several site paths; ask Python where pillow_heif is installed.
$sitePackages = (& $python -c "import pathlib, pillow_heif; print(pathlib.Path(pillow_heif.__file__).resolve().parent.parent)").Trim()
if (-not (Test-Path -LiteralPath $sitePackages)) { throw "Could not locate site-packages: $sitePackages" }
$licenseDir = Join-Path $appDir 'licenses'
New-Item -ItemType Directory -Path $licenseDir -Force | Out-Null
foreach ($licenseSpec in @(
    @{ Pattern = 'pillow_avif_plugin-*.dist-info'; Name = 'pillow-avif-plugin' },
    @{ Pattern = 'pillow_heif-*.dist-info'; Name = 'pillow-heif' }
)) {
    $dist = Get-ChildItem -LiteralPath $sitePackages -Directory -Filter $licenseSpec.Pattern | Select-Object -First 1
    if (-not $dist) { throw "Missing license metadata for $($licenseSpec.Name)" }
    $sourceLicense = Join-Path $dist.FullName 'licenses'
    $targetLicense = Join-Path $licenseDir $licenseSpec.Name
    New-Item -ItemType Directory -Path $targetLicense -Force | Out-Null
    $licenseFiles = @()
    if (Test-Path -LiteralPath $sourceLicense) {
        $licenseFiles = @(Get-ChildItem -LiteralPath $sourceLicense -File)
    }
    if ($licenseFiles.Count -eq 0) {
        $candidate = Join-Path $dist.FullName 'LICENSE'
        if (Test-Path -LiteralPath $candidate) {
            Copy-Item -LiteralPath $candidate -Destination (Join-Path $targetLicense 'LICENSE') -Force
        } else {
            throw "No license files found for $($licenseSpec.Name) in $($dist.FullName)"
        }
    } else {
        foreach ($file in $licenseFiles) {
            Copy-Item -LiteralPath $file.FullName -Destination (Join-Path $targetLicense $file.Name) -Force
        }
    }
}
    $sourceCommit = "$(& git -C $projectRoot rev-parse HEAD 2>$null)".Trim()
    $sourceCommitExit = $LASTEXITCODE
    $sourceDirty = 'true'
    if ($sourceCommitExit -eq 0 -and $sourceCommit -match '^[0-9a-f]{40}$') {
        $dirtyLines = @(
            & git -C $projectRoot status --porcelain --untracked-files=all 2>$null |
                Where-Object { $_ }
        )
        if ($LASTEXITCODE -eq 0) {
            $sourceDirty = if ($dirtyLines.Count -gt 0) { 'true' } else { 'false' }
        }
    } else {
        $sourceCommit = 'unavailable'
        $sourceDirty = 'true'
    }
    $builtAt = (Get-Date).ToUniversalTime().ToString('o')
    $pythonVersion = "$(& $python --version 2>&1)".Trim()
    $pyside6Version = "$(& $python -c "import PySide6; print(PySide6.__version__)" 2>$null)".Trim()
    $markerText = @(
        'Managed by Media Library installer. This app folder may be replaced on upgrade.',
        'Do not store user data here; data and media folders live one level above app.',
        "version=$version"
        "source_commit=$sourceCommit"
        "source_dirty=$sourceDirty"
        "built_at=$builtAt"
        "python=$pythonVersion"
        "pyside6=$pyside6Version"
    ) -join "`n"
Set-Content -LiteralPath (Join-Path $appDir '.media-library-install') -Value $markerText -Encoding Ascii
$builtHash = (Get-FileHash -LiteralPath (Join-Path $runtimeDir 'libmpv-2.dll') -Algorithm SHA256).Hash.ToLowerInvariant()
if ($builtHash -ne $actualHash) { throw 'Copied libmpv runtime hash mismatch.' }

if (-not $SkipPortable) {
    Write-Host '== Portable zip =='
    $stageRoot = Join-Path $distDir 'portable-stage'
    $stageProduct = Join-Path $stageRoot "MediaLibrary-$version"
    Remove-SafeTree -Path $stageRoot -AllowedRoot $distDir
    New-Item -ItemType Directory -Path (Join-Path $stageProduct 'app') -Force | Out-Null
    Copy-Item -Path (Join-Path $appDir '*') -Destination (Join-Path $stageProduct 'app') -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README-PORTABLE.txt') -Destination (Join-Path $stageProduct 'README-PORTABLE.txt') -Force
    $portableZip = Join-Path $distDir "MediaLibrary-$version-portable.zip"
    Compress-Archive -Path (Join-Path $stageProduct '*') -DestinationPath $portableZip -Force
    Remove-SafeTree -Path $stageRoot -AllowedRoot $distDir
    Write-Host "Portable zip: $portableZip"
}

if (-not $SkipInstaller) {
    Write-Host '== Inno Setup installer =='
    $iscc = $InnoCompiler
    if ([string]::IsNullOrWhiteSpace($iscc)) {
        $command = Get-Command 'ISCC.exe' -ErrorAction SilentlyContinue
        if ($command) { $iscc = $command.Source }
    }
    if ([string]::IsNullOrWhiteSpace($iscc)) {
        $candidates = New-Object System.Collections.Generic.List[string]
        if ($env:INNO_SETUP_HOME) { $candidates.Add((Join-Path $env:INNO_SETUP_HOME 'ISCC.exe')) }
        if ($env:LOCALAPPDATA) {
            $candidates.Add((Join-Path $env:LOCALAPPDATA 'Programs\Inno\ISCC.exe'))
            $candidates.Add((Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 7\ISCC.exe'))
            $candidates.Add((Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'))
        }
        if (${env:ProgramFiles(x86)}) {
            $candidates.Add((Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 7\ISCC.exe'))
            $candidates.Add((Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'))
        }
        if ($env:ProgramFiles) {
            $candidates.Add((Join-Path $env:ProgramFiles 'Inno Setup 7\ISCC.exe'))
            $candidates.Add((Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe'))
        }
        foreach ($candidate in $candidates) {
            if ($candidate -and (Test-Path -LiteralPath $candidate)) { $iscc = $candidate; break }
        }
    }
    if ([string]::IsNullOrWhiteSpace($iscc) -or -not (Test-Path -LiteralPath $iscc)) {
        throw 'ISCC.exe (Inno Setup) not found. Install Inno Setup 7, pass -InnoCompiler <path>, or use -SkipInstaller. See docs\guides\PACKAGING.md.'
    }
    $isccHelp = @(& $iscc /? 2>&1 | Select-Object -First 1)
    if ([string]::IsNullOrWhiteSpace("$isccHelp") -or "$isccHelp" -notmatch '^Inno Setup 7\b') {
        throw "Inno Setup 7 is required (found: $iscc)."
    }
    $iss = Join-Path $PSScriptRoot 'MediaLibrary.iss'
    & $iscc "/DAppVersion=$version" "/DSourceDir=$appDir" "/DOutputDir=$installerDir" $iss
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compile failed.' }
    $installer = Join-Path $installerDir "MediaLibrary-Setup-$version.exe"
    if (-not (Test-Path -LiteralPath $installer)) { throw "Installer missing: $installer" }
    Write-Host "Installer: $installer"
}

$manifest = [ordered]@{
    schema = 1
    version = $version
    source_commit = $sourceCommit
    source_dirty = ($sourceDirty -eq 'true')
    built_at = $builtAt
    python = $pythonVersion
    pyside6 = $pyside6Version
}
foreach ($artifact in @(
    @{ Key = 'installer'; Path = $installer },
    @{ Key = 'portable'; Path = $portableZip }
)) {
    if ($null -eq $artifact.Path) { continue }
    $artifactItem = Get-Item -LiteralPath $artifact.Path
    $manifest[$artifact.Key] = [ordered]@{
        size = [int64]$artifactItem.Length
        sha256 = (Get-FileHash -LiteralPath $artifact.Path -Algorithm SHA256).Hash.ToLowerInvariant()
    }
}
$manifestPath = Join-Path $distDir 'build-manifest.json'
$utf8NoBom = [Text.UTF8Encoding]::new($false)
[IO.File]::WriteAllText(
    $manifestPath,
    (($manifest | ConvertTo-Json -Depth 4) + "`n"),
    $utf8NoBom
)
Write-Host "Build manifest: $manifestPath"
Write-Host "Built app folder: $appDir"

<#
.SYNOPSIS
Create a clean, reproducible Windows release environment for Media Library.

.DESCRIPTION
Downloads the official CPython installer (not the Anaconda interpreter used by
.venv), verifies its pinned SHA-256, installs it under .local\tooling, creates a
venv without system site packages, and installs the project's dev + build
extras. Re-running reuses an existing matching Python/venv.

.EXAMPLE
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\bootstrap_release_env.ps1
#>
[CmdletBinding()]
param(
    [string]$PythonVersion = '3.14.11',
    [string]$ExpectedSha256 = '6151191bc5710e215e92edd214056313415330105e563c8028b78054539dabae',
    [string]$ToolsDir = '',
    [string]$VenvDir = '',
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$safeRemoval = Join-Path $projectRoot 'scripts\SafeRemoval.ps1'
if (-not (Test-Path -LiteralPath $safeRemoval -PathType Leaf)) {
    throw "Missing project safety helper: $safeRemoval"
}
. $safeRemoval
Set-Location -LiteralPath $projectRoot

if ([string]::IsNullOrWhiteSpace($ToolsDir)) { $ToolsDir = Join-Path $projectRoot '.local\tooling' }
if ([string]::IsNullOrWhiteSpace($VenvDir)) { $VenvDir = Join-Path $projectRoot '.local\release-env' }
$ToolsDir = [IO.Path]::GetFullPath($ToolsDir)
$VenvDir = [IO.Path]::GetFullPath($VenvDir)
$localRoot = [IO.Path]::GetFullPath((Join-Path $projectRoot '.local'))
foreach ($managedPath in @($ToolsDir, $VenvDir)) {
    if (-not $managedPath.StartsWith($localRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to manage a path outside the project .local folder: $managedPath"
    }
}
if ($ExpectedSha256 -notmatch '^[0-9a-fA-F]{64}$') { throw 'ExpectedSha256 must be a 64-hex SHA-256 value.' }
if ($PythonVersion -notmatch '^\d+\.\d+\.\d+$') { throw 'PythonVersion must look like 3.14.11.' }

$pythonDir = Join-Path $ToolsDir "python-$PythonVersion"
$pythonExe = Join-Path $pythonDir 'python.exe'
$venvPython = Join-Path $VenvDir 'Scripts\python.exe'
$installer = Join-Path $ToolsDir "python-$PythonVersion-amd64.exe"
$downloadUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-amd64.exe"
New-Item -ItemType Directory -Force -Path $ToolsDir | Out-Null

function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

if (-not (Test-Path -LiteralPath $pythonExe -PathType Leaf)) {
    if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {
        Write-Host "Downloading official Python $PythonVersion ..."
        Invoke-WebRequest -Uri $downloadUrl -OutFile $installer -TimeoutSec 300
    }
    $actualHash = Get-Sha256 $installer
    if ($actualHash -ne $ExpectedSha256.ToLowerInvariant()) {
        throw "Python installer SHA-256 mismatch: $actualHash (expected $ExpectedSha256). Refusing to run it."
    }
    if (Test-Path -LiteralPath $pythonDir) {
        if (-not $Force) { throw "Python directory exists but python.exe is missing: $pythonDir. Re-run with -Force after verifying the path." }
        Remove-SafeTree -Path $pythonDir -AllowedRoot $localRoot
    }
    Write-Host "Installing Python $PythonVersion into $pythonDir ..."
    $installArgs = @(
        '/quiet',
        'InstallAllUsers=0',
        "TargetDir=$pythonDir",
        'Include_pip=1',
        'Include_launcher=0',
        'InstallLauncherAllUsers=0',
        'PrependPath=0',
        'Shortcuts=0',
        'Include_doc=0',
        'Include_test=0',
        'Include_tcltk=0'
    )
    $process = Start-Process -FilePath $installer -ArgumentList $installArgs -PassThru -Wait
    if ($process.ExitCode -ne 0) { throw "Python installer failed with exit code $($process.ExitCode)." }
    if (-not (Test-Path -LiteralPath $pythonExe -PathType Leaf)) { throw "Official Python did not produce $pythonExe." }
    Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
} else {
    Write-Host "Reusing official Python at $pythonDir"
}

if ($Force -and (Test-Path -LiteralPath $VenvDir)) {
    Remove-SafeTree -Path $VenvDir -AllowedRoot $localRoot
}

if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    Write-Host "Creating clean venv at $VenvDir ..."
    & $pythonExe -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw 'Creating the release venv failed.' }
} else {
    Write-Host "Reusing clean venv at $VenvDir"
}

& $venvPython -m pip install --disable-pip-version-check -e '.[dev,build]'
if ($LASTEXITCODE -ne 0) { throw 'Installing [dev,build] into the release venv failed.' }
& $venvPython -c "import sys, PySide6; from PySide6.QtCore import QCoreApplication; import pathlib; print(sys.version.split()[0]); print(PySide6.__version__); print('py.typed=' + str((pathlib.Path(PySide6.__file__).parent / 'py.typed').exists())); print('QtCore OK')"
if ($LASTEXITCODE -ne 0) { throw 'QtCore import check failed in the release venv.' }
Write-Host "Release environment ready: $VenvDir"

<#
.SYNOPSIS
Isolated silent install / upgrade / uninstall verification for Media Library.

.DESCRIPTION
Only operates on a test root under the project's .local\ directory. It never
uses the user's real media or the default Programs installation folder.
Checks that app\ is replaced, data\ and category folders survive, and the
installed exe passes --self-check. The test root is intentionally kept as
evidence; delete it manually when no longer needed.

.PARAMETER InstallerPath
Path to dist\installer\MediaLibrary-Setup-<version>.exe.

.PARAMETER TestRoot
Optional isolated root, must be under <project>\.local\. Defaults to
<project>\.local\install-verify.
#>
#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallerPath,
    [string]$TestRoot = ''
)

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$safeRemoval = Join-Path $projectRoot 'scripts\SafeRemoval.ps1'
if (-not (Test-Path -LiteralPath $safeRemoval -PathType Leaf)) {
    throw "Missing project safety helper: $safeRemoval"
}
. $safeRemoval
$installer = (Resolve-Path -LiteralPath $InstallerPath).Path
if ([string]::IsNullOrWhiteSpace($TestRoot)) {
    $TestRoot = Join-Path $projectRoot '.local\install-verify'
}
$TestRoot = [IO.Path]::GetFullPath($TestRoot)
$localRoot = [IO.Path]::GetFullPath((Join-Path $projectRoot '.local'))
$TestRoot = Resolve-SafeRemovalTarget -Path $TestRoot -AllowedRoot $localRoot
$testRootLeaf = Split-Path -Leaf $TestRoot
if ($testRootLeaf -notlike 'install-verify*') {
    throw "Refusing to use a non-dedicated test root (leaf must start with 'install-verify'): $TestRoot"
}

# Safety: never touch registry entries / shortcuts of an existing real installation.
$existingInstalls = New-Object System.Collections.Generic.List[string]
$uninstallRoots = @(
    'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall',
    'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall',
    'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'
)
foreach ($root in $uninstallRoots) {
    if (-not (Test-Path -LiteralPath $root)) { continue }
    Get-ChildItem -LiteralPath $root -ErrorAction SilentlyContinue | ForEach-Object {
        $props = Get-ItemProperty -LiteralPath $_.PSPath -ErrorAction SilentlyContinue
        if ($props -and $props.DisplayName -like 'Media Library*') {
            $existingInstalls.Add("$($props.DisplayName) @ $($props.InstallLocation) [$($_.PSChildName)]")
        }
    }
}
$startGroup = Join-Path ([Environment]::GetFolderPath('Programs')) 'Media Library'
if (Test-Path -LiteralPath $startGroup) {
    $existingInstalls.Add("Start menu group still exists: $startGroup")
}
if ($existingInstalls.Count -gt 0) {
    throw ("Refusing isolated install verification because an existing Media Library installation was found. " +
        "Uninstall the real app first, or run verification on a separate Windows user/machine. Details: " +
        ($existingInstalls -join '; '))
}

$failures = New-Object System.Collections.Generic.List[string]
function Check-Path([string]$Path, [bool]$ShouldExist, [string]$Label) {
    $exists = Test-Path -LiteralPath $Path
    if ($exists -ne $ShouldExist) {
        $failures.Add("$Label => $(if ($ShouldExist) { 'MISSING' } else { 'STILL EXISTS' }): $Path")
        Write-Host "FAIL $Label : $Path"
    } else {
        Write-Host "OK   $Label : $Path"
    }
}

Remove-SafeTree -Path $TestRoot -AllowedRoot $localRoot
New-Item -ItemType Directory -Path $TestRoot -Force | Out-Null

function Invoke-Setup([string]$Installer, [string]$Destination, [string]$LogName) {
    $arguments = @(
        '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-',
        "/DIR=`"$Destination`"", "/LOG=`"$Destination\$LogName`""
    )
    $process = Start-Process -FilePath $Installer -ArgumentList $arguments -PassThru -Wait
    Write-Host "setup exit=$($process.ExitCode) log=$Destination\$LogName"
    return $process.ExitCode
}

function Invoke-InstalledSelfCheck([string]$Exe, [string]$HomeRoot) {
    # --self-check honours MEDIA_LIBRARY_HOME ahead of its own install root, so
    # the verification must pin it to the isolated home instead of inheriting
    # a stale value from the caller's shell.
    $previous = [Environment]::GetEnvironmentVariable('MEDIA_LIBRARY_HOME', 'Process')
    [Environment]::SetEnvironmentVariable('MEDIA_LIBRARY_HOME', $HomeRoot, 'Process')
    try {
        return Start-Process -FilePath $Exe -ArgumentList '--self-check' -WorkingDirectory $HomeRoot -PassThru -Wait
    } finally {
        [Environment]::SetEnvironmentVariable('MEDIA_LIBRARY_HOME', $previous, 'Process')
    }
}

Write-Host "Installer: $installer"
Write-Host "Test root: $TestRoot"

$exit = Invoke-Setup $installer $TestRoot 'install.log'
if ($exit -ne 0) { $failures.Add("Silent install failed with exit $exit") }
$appExe = Join-Path $TestRoot 'app\MediaLibrary.exe'
Check-Path $appExe $true 'Installed exe'
Check-Path (Join-Path $TestRoot 'app\libmpv\libmpv-2.dll') $true 'Installed libmpv'
$internalDir = Join-Path $TestRoot 'app\_internal'
Check-Path (Join-Path $internalDir 'media_library\locales\ja.json') $true 'Installed Japanese locale'
if (Test-Path -LiteralPath $internalDir) {
    $nativeHeif = @(Get-ChildItem -LiteralPath $internalDir -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like '_pillow_heif*.pyd' -or $_.Name -like 'libheif-*.dll' -or $_.Name -like 'libde265-*.dll' })
    if ($nativeHeif.Count -lt 3) {
        $failures.Add("Installed HEIF native files missing under app\_internal (found $($nativeHeif.Count))")
    } else {
        Write-Host "OK   Installed HEIF native files: $($nativeHeif.Count)"
    }
}
foreach ($dir in @('data', '待整理', '游戏', '番剧', '视频', '图片', '音声')) {
    Check-Path (Join-Path $TestRoot $dir) $true "Installed folder $dir"
}

$sentinelData = Join-Path $TestRoot 'data\upgrade-sentinel.txt'
$sentinelVideo = Join-Path $TestRoot '视频\升级保留合成测试.txt'
$sentinelApp = Join-Path $TestRoot 'app\leftover-from-old-version.tmp'
[IO.File]::WriteAllText($sentinelData, 'data sentinel - must survive upgrade and uninstall', [Text.Encoding]::UTF8)
[IO.File]::WriteAllText($sentinelVideo, 'synthetic video-folder sentinel - must survive', [Text.Encoding]::UTF8)
[IO.File]::WriteAllText($sentinelApp, 'old app leftover - must be removed by upgrade', [Text.Encoding]::UTF8)
$dataHash = (Get-FileHash -LiteralPath $sentinelData -Algorithm SHA256).Hash
$videoHash = (Get-FileHash -LiteralPath $sentinelVideo -Algorithm SHA256).Hash

$selfCheck = Invoke-InstalledSelfCheck $appExe $TestRoot
Write-Host "self-check exit=$($selfCheck.ExitCode)"
if ($selfCheck.ExitCode -ne 0) { $failures.Add("Installed self-check exit $($selfCheck.ExitCode)") }
$reportPath = Join-Path $TestRoot 'data\self-check.json'
if (Test-Path -LiteralPath $reportPath) {
    $report = Get-Content -LiteralPath $reportPath -Encoding UTF8 -Raw | ConvertFrom-Json
    Write-Host "self-check ok=$($report.ok) frozen=$($report.frozen) libmpv=$($report.checks.libmpv_loaded) home=$($report.home)"
    if (-not $report.ok) { $failures.Add('self-check report not ok') }
    if (-not $report.frozen) { $failures.Add('self-check did not run from frozen exe') }
    $reportHome = [string]$report.home
    $expectedHome = [IO.Path]::GetFullPath($TestRoot)
    if ([string]::IsNullOrWhiteSpace($reportHome) -or [IO.Path]::GetFullPath($reportHome) -ne $expectedHome) {
        $failures.Add("Self-check report home mismatch: expected $expectedHome, got $reportHome")
    }
    if (-not $report.checks.libmpv_loaded) { $failures.Add('self-check libmpv not loaded') }
    foreach ($pluginCheck in @('image_avif', 'image_heif')) {
        if (-not $report.checks.$pluginCheck) { $failures.Add("self-check $pluginCheck not ok") }
    }
    if (-not $report.checks.translation_keys.ja) { $failures.Add('self-check ja translation keys missing') }
} else {
    $failures.Add('self-check report missing')
}

Write-Host '== Reinstall / upgrade into the same root =='
$exit = Invoke-Setup $installer $TestRoot 'upgrade.log'
if ($exit -ne 0) { $failures.Add("Silent reinstall failed with exit $exit") }
Check-Path $appExe $true 'Upgraded exe'
Check-Path $sentinelApp $false 'Old app leftover removed by upgrade'
Check-Path $sentinelData $true 'Data sentinel after upgrade'
Check-Path $sentinelVideo $true 'Video sentinel after upgrade'
if ((Test-Path -LiteralPath $sentinelData) -and ((Get-FileHash -LiteralPath $sentinelData -Algorithm SHA256).Hash -ne $dataHash)) {
    $failures.Add('Data sentinel content changed by upgrade')
}
if ((Test-Path -LiteralPath $sentinelVideo) -and ((Get-FileHash -LiteralPath $sentinelVideo -Algorithm SHA256).Hash -ne $videoHash)) {
    $failures.Add('Video sentinel content changed by upgrade')
}
$selfCheck = Invoke-InstalledSelfCheck $appExe $TestRoot
if ($selfCheck.ExitCode -ne 0) { $failures.Add("Self-check after upgrade exit $($selfCheck.ExitCode)") }

Write-Host '== Silent uninstall =='
$uninstaller = Join-Path $TestRoot 'unins000.exe'
if (-not (Test-Path -LiteralPath $uninstaller)) {
    $failures.Add('Uninstaller not found')
} else {
    $uninstall = Start-Process -FilePath $uninstaller -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART') -PassThru -Wait
    Write-Host "uninstall exit=$($uninstall.ExitCode)"
    if ($uninstall.ExitCode -ne 0) { $failures.Add("Silent uninstall exit $($uninstall.ExitCode)") }
    Start-Sleep -Seconds 2
    Check-Path $appExe $false 'App exe removed by uninstall'
    Check-Path (Join-Path $TestRoot 'data\library.db') $true 'Library database after uninstall'
    Check-Path $reportPath $true 'Self-check report after uninstall'
    Check-Path $sentinelData $true 'Data sentinel after uninstall'
    Check-Path $sentinelVideo $true 'Category-folder sentinel after uninstall'
    foreach ($dir in @('待整理', '游戏', '番剧', '视频', '图片', '音声')) {
        Check-Path (Join-Path $TestRoot $dir) $true "Category folder after uninstall $dir"
    }
    if ((Test-Path -LiteralPath $sentinelData) -and ((Get-FileHash -LiteralPath $sentinelData -Algorithm SHA256).Hash -ne $dataHash)) {
        $failures.Add('Data sentinel content changed by uninstall')
    }
    if ((Test-Path -LiteralPath $sentinelVideo) -and ((Get-FileHash -LiteralPath $sentinelVideo -Algorithm SHA256).Hash -ne $videoHash)) {
        $failures.Add('Video sentinel content changed by uninstall')
    }
}

if ($failures.Count -gt 0) {
    Write-Host ''
    Write-Host 'INSTALL VERIFY: FAIL'
    $failures | ForEach-Object { Write-Host " - $_" }
    exit 1
}
Write-Host ''
Write-Host 'INSTALL VERIFY: PASS (install -> self-check -> reinstall -> uninstall; app replaced; data and category sentinels preserved)'
Write-Host "Evidence root (safe to delete manually): $TestRoot"
exit 0

<#
.SYNOPSIS
Build provenance helpers for frozen Media Library releases.

.DESCRIPTION
Reads the key/value marker written by packaging/build.ps1 and checks that the
artifact's source commit is an ancestor of the release head whose frozen build
inputs are identical to that source commit. Docs-only hash backfills may follow
a build; source, packaging, dependency and bundled-document changes may not.
#>

#requires -Version 7.0
Set-StrictMode -Version Latest

$script:FrozenBuildPaths = @(
    'src'
    'LICENSE'
    'docs/reference/THIRD_PARTY.md'
    'packaging/build.ps1'
    'packaging/entry.py'
    'packaging/media_library.spec'
    'packaging/README-PORTABLE.txt'
    'packaging/MediaLibrary.iss'
    'pyproject.toml'
)

function Read-BuildProvenanceText {
    param([Parameter(Mandatory = $true)][AllowEmptyString()][string]$Text)
    $values = @{}
    foreach ($line in ($Text -split "`r?`n")) {
        $trimmed = $line.Trim()
        if ([string]::IsNullOrWhiteSpace($trimmed) -or $trimmed.StartsWith('#')) { continue }
        $index = $trimmed.IndexOf('=')
        if ($index -le 0) { continue }
        $key = $trimmed.Substring(0, $index).Trim()
        $value = $trimmed.Substring($index + 1).Trim()
        if (-not [string]::IsNullOrWhiteSpace($key)) { $values[$key] = $value }
    }
    return $values
}

function Read-BuildProvenance {
    param([Parameter(Mandatory = $true)][string]$MarkerPath)
    if (-not (Test-Path -LiteralPath $MarkerPath -PathType Leaf)) {
        throw "Build provenance marker is missing: $MarkerPath"
    }
    $text = [IO.File]::ReadAllText($MarkerPath, [Text.Encoding]::UTF8)
    return Read-BuildProvenanceText -Text $text
}

function Get-BuildFileSha256 {
    param([Parameter(Mandatory = $true)][string]$Path)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $stream = [IO.File]::OpenRead($Path)
        try {
            $hash = $sha.ComputeHash($stream)
        } finally {
            $stream.Dispose()
        }
    } finally {
        $sha.Dispose()
    }
    return ([BitConverter]::ToString($hash) -replace '-', '').ToLowerInvariant()
}

function Assert-BuildProvenance {
    param(
        [Parameter(Mandatory = $true)][string]$ProjectRoot,
        [string]$MarkerPath = '',
        [hashtable]$Record = $null,
        [Parameter(Mandatory = $true)][string]$Version,
        [Parameter(Mandatory = $true)][string]$Head,
        [string[]]$FrozenPaths = $script:FrozenBuildPaths
    )
    if ($null -eq $Record) {
        if ([string]::IsNullOrWhiteSpace($MarkerPath)) {
            throw 'Build provenance record or marker path is required.'
        }
        $Record = Read-BuildProvenance -MarkerPath $MarkerPath
    }
    foreach ($key in @('version', 'source_commit', 'source_dirty')) {
        if (-not $Record.ContainsKey($key) -or [string]::IsNullOrWhiteSpace([string]$Record[$key])) {
            throw "Build provenance is missing $key."
        }
    }
    if ([string]$Record['version'] -ne $Version) {
        throw "Build provenance version $($Record['version']) does not match $Version."
    }
    if ([string]$Record['source_dirty'] -ne 'false') {
        throw 'Frozen release builds must come from a clean source tree (source_dirty must be false).'
    }
    $sourceCommit = [string]$Record['source_commit']
    if ($sourceCommit -notmatch '^[0-9a-f]{40}$') {
        throw "Build provenance has an invalid source_commit: $sourceCommit"
    }
    & git -C $ProjectRoot merge-base --is-ancestor $sourceCommit $Head
    if ($LASTEXITCODE -ne 0) {
        throw "Build source commit $sourceCommit is not an ancestor of release HEAD $Head."
    }
    $changed = @(
        & git -C $ProjectRoot diff --name-only $sourceCommit $Head -- @FrozenPaths |
            Where-Object { $_ }
    )
    if ($LASTEXITCODE -ne 0) {
        throw "Could not verify frozen build inputs between $sourceCommit and $Head."
    }
    if ($changed.Count -gt 0) {
        throw "Build inputs changed after the frozen build: $($changed -join ', ')."
    }
    return $sourceCommit
}

function Assert-BuildManifestBinding {
    param(
        [Parameter(Mandatory = $true)][string]$DistDir,
        [Parameter(Mandatory = $true)][hashtable]$Provenance,
        [Parameter(Mandatory = $true)][string]$Version
    )
    if ([string]::IsNullOrWhiteSpace($DistDir)) {
        throw 'Build manifest directory is required.'
    }
    foreach ($key in @('version', 'source_commit', 'source_dirty')) {
        if (-not $Provenance.ContainsKey($key) -or
            [string]::IsNullOrWhiteSpace([string]$Provenance[$key])) {
            throw "Build provenance is missing $key."
        }
    }
    if ([string]$Provenance['source_dirty'] -ne 'false') {
        throw 'Frozen release builds must come from a clean source tree (source_dirty must be false).'
    }
    if ([string]$Provenance['version'] -ne $Version) {
        throw "Build provenance version $($Provenance['version']) does not match $Version."
    }
    $manifestPath = Join-Path $DistDir 'build-manifest.json'
    if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
        throw "Build manifest is missing: $manifestPath"
    }
    $manifestText = [IO.File]::ReadAllText($manifestPath, [Text.Encoding]::UTF8)
    try {
        $manifest = $manifestText | ConvertFrom-Json
    } catch {
        throw "Build manifest is not valid JSON: $($_.Exception.Message)"
    }
    if ($null -eq $manifest) { throw 'Build manifest is empty.' }
    foreach ($key in @('schema', 'version', 'source_commit', 'source_dirty')) {
        if ($null -eq $manifest.PSObject.Properties[$key]) {
            throw "Build manifest is missing $key."
        }
    }
    if ([int]$manifest.schema -ne 1) {
        throw "Unsupported build manifest schema: $($manifest.schema)"
    }
    if ([string]$manifest.version -ne $Version) {
        throw "Build manifest version $($manifest.version) does not match $Version."
    }
    $manifestCommit = [string]$manifest.source_commit
    if ($manifestCommit -notmatch '^[0-9a-f]{40}$') {
        throw "Build manifest has an invalid source_commit: $manifestCommit"
    }
    if ($manifestCommit -ne [string]$Provenance['source_commit']) {
        throw "Build manifest source_commit $manifestCommit does not match the app provenance."
    }
    if (([string]$manifest.source_dirty).ToLowerInvariant() -ne 'false') {
        throw 'Build manifest records a dirty source tree.'
    }
    $artifacts = @(
        @{
            Key = 'installer'
            RelativePath = Join-Path 'installer' "MediaLibrary-Setup-$Version.exe"
        }
        @{
            Key = 'portable'
            RelativePath = "MediaLibrary-$Version-portable.zip"
        }
    )
    foreach ($artifact in $artifacts) {
        $entryProperty = $manifest.PSObject.Properties[$artifact.Key]
        if ($null -eq $entryProperty -or $null -eq $entryProperty.Value) {
            throw "Build manifest is missing the $($artifact.Key) artifact binding."
        }
        $entry = $entryProperty.Value
        foreach ($field in @('size', 'sha256')) {
            if ($null -eq $entry.PSObject.Properties[$field]) {
                throw "Build manifest $($artifact.Key) is missing $field."
            }
        }
        $artifactPath = Join-Path $DistDir $artifact.RelativePath
        if (-not (Test-Path -LiteralPath $artifactPath -PathType Leaf)) {
            throw "Missing build manifest artifact: $artifactPath"
        }
        $actualSize = (Get-Item -LiteralPath $artifactPath).Length
        if ([int64]$entry.size -ne [int64]$actualSize) {
            throw "Build manifest size mismatch for $($artifact.Key): $($entry.size) != $actualSize"
        }
        $boundHash = [string]$entry.sha256
        if ($boundHash -notmatch '^[0-9a-fA-F]{64}$') {
            throw "Build manifest has an invalid sha256 for $($artifact.Key)."
        }
        $actualHash = Get-BuildFileSha256 -Path $artifactPath
        if ($boundHash.ToLowerInvariant() -ne $actualHash) {
            throw "Build manifest SHA-256 mismatch for $($artifact.Key)."
        }
    }
    return $true
}

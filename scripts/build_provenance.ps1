<#
.SYNOPSIS
Build provenance helpers for frozen Media Library releases.

.DESCRIPTION
Reads the key/value marker written by packaging/build.ps1 and checks that the
artifact's source commit is an ancestor of the release head whose frozen build
inputs are identical to that source commit. Docs-only hash backfills may follow
a build; source, packaging, dependency and bundled-document changes may not.
#>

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

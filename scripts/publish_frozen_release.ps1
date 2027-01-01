<#
.SYNOPSIS
Preflight and publish an already built, checksummed Media Library release.

.DESCRIPTION
This is the frozen-artifact counterpart to release.ps1 -Publish. It never
rebuilds, tests, creates tags, pushes commits, or replaces an existing release.
It requires a clean main branch at the annotated tag, a successful GitHub
Actions CI run for that commit, matching note/checksum hashes, and no existing
Release for the tag. Without -Publish it performs read-only preflight checks.

.EXAMPLE
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\publish_frozen_release.ps1 -Version 1.17.3 -DistDir .local\v1.17.3\final-dist-release

.EXAMPLE
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\publish_frozen_release.ps1 -Version 1.17.3 -DistDir .local\v1.17.3\final-dist-release -Publish
#>
[CmdletBinding()]
param(
    [string]$Version = '',
    [string]$DistDir = '',
    [string]$EvidenceDir = '',
    [switch]$Publish,
    [ValidatePattern('^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')]
    [string]$Repository = 'RapidClimb/media-library'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $projectRoot

if ([string]::IsNullOrWhiteSpace($Version)) {
    $versionSource = Join-Path $projectRoot 'src\media_library\__init__.py'
    $versionMatch = [regex]::Match(
        [IO.File]::ReadAllText($versionSource, [Text.Encoding]::UTF8),
        '(?m)^__version__\s*=\s*"([^"]+)"\s*$'
    )
    if (-not $versionMatch.Success) { throw 'Could not read __version__ from src/media_library/__init__.py.' }
    $Version = $versionMatch.Groups[1].Value
}
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Version must be SemVer: $Version" }
$tag = "v$Version"
if ([string]::IsNullOrWhiteSpace($DistDir)) {
    $DistDir = Join-Path $projectRoot 'dist'
} elseif (-not [IO.Path]::IsPathRooted($DistDir)) {
    $DistDir = Join-Path $projectRoot $DistDir
}
$DistDir = [IO.Path]::GetFullPath($DistDir)
if ([string]::IsNullOrWhiteSpace($EvidenceDir)) {
    $EvidenceDir = Join-Path $projectRoot ".local\release-evidence\$tag"
} elseif (-not [IO.Path]::IsPathRooted($EvidenceDir)) {
    $EvidenceDir = Join-Path $projectRoot $EvidenceDir
}
$EvidenceDir = [IO.Path]::GetFullPath($EvidenceDir)

$installerName = "MediaLibrary-Setup-$Version.exe"
$portableName = "MediaLibrary-$Version-portable.zip"
$installer = Join-Path $DistDir "installer\$installerName"
$portable = Join-Path $DistDir $portableName
$sumsPath = Join-Path $DistDir 'SHA256SUMS.txt'
$notesPath = Join-Path $projectRoot "docs\releases\$tag.md"
$apiBase = "https://api.github.com/repos/$Repository"
$utf8 = [Text.UTF8Encoding]::new($false)
# Keep these names in sync with the job display names in .github/workflows/ci.yml.
# Counting jobs is brittle: the test matrix was collapsed to one Windows/Python
# 3.14 job plus the package smoke job, while this script still expected four.
$requiredJobs = @(
    'Test (Windows, Python 3.14)'
    'Package and frozen self-check (Windows, Python 3.14)'
)

function Fail([string]$Message) { throw $Message }
function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}
$provenanceHelper = Join-Path $projectRoot 'scripts\build_provenance.ps1'
if (-not (Test-Path -LiteralPath $provenanceHelper -PathType Leaf)) {
    Fail "Missing build provenance helper: $provenanceHelper"
}
. $provenanceHelper

# ---------- local preflight ----------
$branch = "$(& git rev-parse --abbrev-ref HEAD)".Trim()
if ($branch -ne 'main') { Fail "Publishing requires main (current: $branch)." }
$status = @(& git status --porcelain | Where-Object { $_ })
if ($status.Count -gt 0) { Fail 'Working tree is not clean; commit or stash before publishing.' }
$head = "$(& git rev-parse HEAD)".Trim()
$tagType = "$(& git cat-file -t "refs/tags/$tag" 2>$null)".Trim()
if ($LASTEXITCODE -ne 0 -or $tagType -ne 'tag') {
    Fail "Annotated tag $tag does not exist at HEAD. Create it after CI passes; this script never creates or moves tags."
}
$tagCommit = "$(& git rev-list -n 1 "refs/tags/$tag")".Trim()
if ($tagCommit -ne $head) { Fail "Tag $tag points to $tagCommit, not HEAD $head." }

foreach ($assetPath in @($installer, $portable, $sumsPath)) {
    if (-not (Test-Path -LiteralPath $assetPath -PathType Leaf)) { Fail "Missing final asset: $assetPath" }
}
if ((Get-Item -LiteralPath $installer).Length -le 0 -or (Get-Item -LiteralPath $portable).Length -le 0) {
    Fail 'Final installer or portable zip is empty.'
}
$installerHash = Get-Sha256 $installer
$portableHash = Get-Sha256 $portable
$sumsHash = Get-Sha256 $sumsPath
$sumLines = @([IO.File]::ReadAllLines($sumsPath, [Text.Encoding]::UTF8) | Where-Object { $_.Trim() })
if ($sumLines.Count -ne 2) { Fail 'SHA256SUMS.txt must contain exactly the installer and portable hash lines.' }
$sumMap = @{}
foreach ($line in $sumLines) {
    if ($line -notmatch '^([0-9a-f]{64})  ([^/\\]+)$') { Fail "Malformed SHA256SUMS.txt line: $line" }
    $sumMap[$Matches[2]] = $Matches[1]
}
if (-not $sumMap.ContainsKey($installerName) -or $sumMap[$installerName] -ne $installerHash) {
    Fail 'SHA256SUMS.txt installer hash does not match the final installer.'
}
if (-not $sumMap.ContainsKey($portableName) -or $sumMap[$portableName] -ne $portableHash) {
    Fail 'SHA256SUMS.txt portable hash does not match the final portable zip.'
}
if ($sumMap.Count -ne 2) { Fail 'SHA256SUMS.txt contains unexpected entries.' }

if (-not (Test-Path -LiteralPath $notesPath -PathType Leaf)) { Fail "Missing release notes: $notesPath" }
$notes = [IO.File]::ReadAllText($notesPath, $utf8)
foreach ($hash in @($installerHash, $portableHash, $sumsHash)) {
    if (-not $notes.Contains($hash)) { Fail 'Release notes are missing one or more final artifact SHA-256 values.' }
}

# ---------- build provenance ----------
$appDir = Join-Path $DistDir 'MediaLibrary'
$markerPath = Join-Path $appDir '.media-library-install'
$sourceCommit = Assert-BuildProvenance -ProjectRoot $projectRoot `
    -MarkerPath $markerPath -Version $Version -Head $head
Add-Type -AssemblyName System.IO.Compression.FileSystem
$portableArchive = [System.IO.Compression.ZipFile]::OpenRead($portable)
try {
    $portableEntry = @(
        $portableArchive.Entries |
            Where-Object { ($_.FullName -replace '\\', '/') -eq 'app/.media-library-install' }
    ) | Select-Object -First 1
    if ($null -eq $portableEntry) {
        Fail 'Portable package is missing app/.media-library-install build provenance.'
    }
    $reader = New-Object System.IO.StreamReader($portableEntry.Open(), [Text.Encoding]::UTF8)
    try {
        $portableText = $reader.ReadToEnd()
    } finally {
        $reader.Dispose()
    }
} finally {
    $portableArchive.Dispose()
}
$portableRecord = Read-BuildProvenanceText -Text $portableText
if (
    [string]$portableRecord['version'] -ne $Version -or
    [string]$portableRecord['source_commit'] -ne $sourceCommit -or
    [string]$portableRecord['source_dirty'] -ne 'false'
) {
    Fail 'Portable package build provenance does not match the release build.'
}
Assert-BuildProvenance -ProjectRoot $projectRoot -Record $portableRecord `
    -Version $Version -Head $head | Out-Null
Assert-BuildManifestBinding -DistDir $DistDir -Version $Version -Provenance @{
    version = $Version
    source_commit = $sourceCommit
    source_dirty = 'false'
} | Out-Null

# ---------- remote refs / CI via GitHub API ----------
$credential = @("protocol=https`nhost=github.com`n`n" | & git credential fill 2>$null)
if ($LASTEXITCODE -ne 0) { Fail 'git credential fill failed; sign in to GitHub with Git Credential Manager first.' }
$token = $null
foreach ($line in $credential) { if ($line -match '^password=(.+)$') { $token = $Matches[1] } }
if ([string]::IsNullOrWhiteSpace($token)) { Fail 'No GitHub token returned by Git Credential Manager.' }
$headers = @{
    Authorization          = "Bearer $token"
    Accept                 = 'application/vnd.github+json'
    'X-GitHub-Api-Version' = '2022-11-28'
    'User-Agent'           = 'media-library-frozen-release'
}

$remoteMainRef = Invoke-RestMethod -Headers $headers -Uri "$apiBase/git/ref/heads/main" -TimeoutSec 60
if ([string]$remoteMainRef.object.sha -ne $head) {
    Fail "origin/main ($($remoteMainRef.object.sha)) does not match HEAD ($head). Push main before publishing."
}
$remoteTagRef = Invoke-RestMethod -Headers $headers -Uri "$apiBase/git/ref/tags/$tag" -TimeoutSec 60
$localTagObject = "$(& git rev-parse "refs/tags/$tag")".Trim()
if ($remoteTagRef.object.type -ne 'tag' -or [string]$remoteTagRef.object.sha -ne $localTagObject) {
    Fail "Remote tag $tag does not match the local annotated tag. Never move or replace a tag."
}
$remoteTagObject = Invoke-RestMethod -Headers $headers -Uri "$apiBase/git/tags/$($remoteTagRef.object.sha)" -TimeoutSec 60
if ($remoteTagObject.object.type -ne 'commit' -or [string]$remoteTagObject.object.sha -ne $head) {
    Fail "Remote tag $tag does not peel to HEAD $head."
}

$runs = Invoke-RestMethod -Headers $headers -Uri "$apiBase/actions/runs?head_sha=$head&per_page=30" -TimeoutSec 60
$ciRun = @(
    $runs.workflow_runs |
        Where-Object {
            $_.name -eq 'CI' -and $_.status -eq 'completed' -and $_.conclusion -eq 'success'
        } |
        Sort-Object id -Descending |
        Select-Object -First 1
)
if ($ciRun.Count -eq 0) { Fail "No successful completed CI run found for HEAD $head." }
$ciRun = $ciRun[0]
$jobs = Invoke-RestMethod -Headers $headers -Uri "$apiBase/actions/runs/$($ciRun.id)/jobs?per_page=100" -TimeoutSec 60
$jobResults = @($jobs.jobs)
if ([int]$jobs.total_count -gt $jobResults.Count) {
    Fail "CI run $($ciRun.id) returned an incomplete job list."
}
$badJobs = @($jobResults | Where-Object { $_.conclusion -ne 'success' })
$jobNames = @($jobResults | ForEach-Object { [string]$_.name })
$missingJobs = @($requiredJobs | Where-Object { $jobNames -notcontains $_ })
if ($badJobs.Count -ne 0 -or $missingJobs.Count -ne 0 -or $ciRun.conclusion -ne 'success') {
    if ($missingJobs.Count -ne 0) {
        Fail "CI run $($ciRun.id) is missing required jobs: $($missingJobs -join ', ')"
    }
    if ($badJobs.Count -ne 0) {
        Fail "CI run $($ciRun.id) has non-successful jobs: $(@($badJobs | ForEach-Object { $_.name }) -join ', ')"
    }
    Fail "CI run $($ciRun.id) does not have all required jobs successful."
}

$existing = $null
try {
    $existing = Invoke-RestMethod -Headers $headers -Uri "$apiBase/releases/tags/$tag" -TimeoutSec 60
} catch {
    $statusCode = $null
    if ($_.Exception.Response) {
        try { $statusCode = [int]$_.Exception.Response.StatusCode } catch { $statusCode = $null }
    }
    if ($statusCode -ne 404) { throw }
}
if ($null -ne $existing) {
    Fail "GitHub Release $tag already exists (draft=$($existing.draft)). Existing releases and assets are never modified; bump the version instead."
}

Write-Host "PREFLIGHT PASSED"
Write-Host "version=$Version head=$head tag=$tag"
Write-Host "source_commit=$sourceCommit"
Write-Host "ci_run=$($ciRun.id) $($ciRun.html_url)"
Write-Host "installer=$installer ($((Get-Item -LiteralPath $installer).Length) B, $installerHash)"
Write-Host "portable=$portable ($((Get-Item -LiteralPath $portable).Length) B, $portableHash)"
Write-Host "checksums=$sumsPath ($((Get-Item -LiteralPath $sumsPath).Length) B, $sumsHash)"
Write-Host "notes=$notesPath"
if (-not $Publish) {
    Write-Host ''
    Write-Host 'Read-only preflight complete. Re-run with -Publish only after the maintainer authorizes the public release.'
    return
}

# ---------- publish frozen bytes ----------
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null
$logPath = Join-Path $EvidenceDir 'publish.log'
$summaryPath = Join-Path $EvidenceDir 'release_published.json'
$logLines = [System.Collections.Generic.List[string]]::new()
function Log([string]$Message) {
    $line = "[$(Get-Date -Format s)] $Message"
    $logLines.Add($line)
    Write-Host $line
}

Log "Creating draft release $tag at $head"
$draftPayload = @{
    tag_name         = $tag
    name             = "Media Library $Version"
    body             = $notes
    draft            = $true
    prerelease       = $false
    target_commitish = $head
} | ConvertTo-Json -Depth 5
$draft = Invoke-RestMethod -Method Post -Headers $headers -Uri "$apiBase/releases" `
    -Body ([Text.Encoding]::UTF8.GetBytes($draftPayload)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 60
if (-not $draft.id) { Fail 'GitHub did not return a draft release id.' }
Log "Draft created: id=$($draft.id) url=$($draft.html_url)"
try {
    $fresh = Invoke-RestMethod -Headers $headers -Uri "$apiBase/releases/$($draft.id)" -TimeoutSec 60
    if ($fresh.tag_name -ne $tag -or $fresh.draft -ne $true) { Fail 'Draft tag_name/draft verification failed.' }
    $assetsToUpload = @(
        @{ Name = $installerName; Path = $installer; Size = [int64](Get-Item -LiteralPath $installer).Length; Hash = $installerHash },
        @{ Name = $portableName; Path = $portable; Size = [int64](Get-Item -LiteralPath $portable).Length; Hash = $portableHash },
        @{ Name = 'SHA256SUMS.txt'; Path = $sumsPath; Size = [int64](Get-Item -LiteralPath $sumsPath).Length; Hash = $sumsHash }
    )
    foreach ($asset in $assetsToUpload) {
        $uploadUri = "https://uploads.github.com/repos/$Repository/releases/$($draft.id)/assets?name=$([uri]::EscapeDataString($asset.Name))"
        Log "Uploading $($asset.Name) ($($asset.Size) B)"
        $response = Invoke-WebRequest -UseBasicParsing -Method Post -Uri $uploadUri -Headers $headers `
            -InFile $asset.Path -ContentType 'application/octet-stream' -TimeoutSec 900
        if ($response.StatusCode -ne 201) { Fail "Upload of $($asset.Name) returned HTTP $($response.StatusCode)." }
        Log "Uploaded $($asset.Name)"
    }
    $fresh = Invoke-RestMethod -Headers $headers -Uri "$apiBase/releases/$($draft.id)" -TimeoutSec 60
    foreach ($asset in $assetsToUpload) {
        $match = @($fresh.assets | Where-Object { $_.name -eq $asset.Name }) | Select-Object -First 1
        if ($null -eq $match) { Fail "Draft is missing asset $($asset.Name)." }
        if ([int64]$match.size -ne [int64]$asset.Size) { Fail "Draft asset size mismatch for $($asset.Name)." }
        if ($match.digest -and [string]$match.digest -ne "sha256:$($asset.Hash)") {
            Fail "Draft asset digest mismatch for $($asset.Name)."
        }
    }
    Log 'Draft validated; publishing'
    $published = Invoke-RestMethod -Method Patch -Headers $headers -Uri "$apiBase/releases/$($draft.id)" `
        -Body (@{ draft = $false; make_latest = 'true' } | ConvertTo-Json) -ContentType 'application/json; charset=utf-8' -TimeoutSec 60
    Log "Published: $($published.html_url)"
    $final = Invoke-RestMethod -Headers $headers -Uri "$apiBase/releases/tags/$tag" -TimeoutSec 60
    if ($final.tag_name -ne $tag -or $final.draft -ne $false -or $final.prerelease -ne $false) {
        Fail 'Published release metadata verification failed.'
    }
    $latest = Invoke-RestMethod -Headers $headers -Uri "$apiBase/releases/latest" -TimeoutSec 60
    if ($latest.tag_name -ne $tag) { Fail "Latest release is $($latest.tag_name), expected $tag." }
    foreach ($asset in $assetsToUpload) {
        $match = @($final.assets | Where-Object { $_.name -eq $asset.Name }) | Select-Object -First 1
        if ($null -eq $match) { Fail "Published release is missing asset $($asset.Name)." }
        if ([int64]$match.size -ne [int64]$asset.Size) { Fail "Published asset size mismatch for $($asset.Name)." }
        if ($match.digest -and [string]$match.digest -ne "sha256:$($asset.Hash)") {
            Fail "Published asset digest mismatch for $($asset.Name)."
        }
    }
    $summary = [ordered]@{
        tag = $final.tag_name; name = $final.name; html_url = $final.html_url; published_at = $final.published_at
        head = $head; ci_run = $ciRun.id; ci_url = $ciRun.html_url
        assets = @($final.assets | ForEach-Object {
            [ordered]@{ name = $_.name; size = $_.size; digest = $_.digest; url = $_.browser_download_url }
        })
    }
    [IO.File]::WriteAllText($summaryPath, ($summary | ConvertTo-Json -Depth 8), $utf8)
    Log 'Published release verified: tag, latest, asset names, sizes and SHA-256 digests match.'
} catch {
    Log "ERROR: $($_.Exception.Message)"
    Log 'A draft release may remain; existing releases and assets were not modified.'
    throw
} finally {
    [IO.File]::WriteAllText($logPath, (($logLines -join "`n") + "`n"), $utf8)
}

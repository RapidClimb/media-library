<#
.SYNOPSIS
Build, checksum and optionally publish a Media Library release.

.DESCRIPTION
Default: validate release metadata and the clean worktree, run Ruff and the
test suite with warnings as errors, build the installer and portable zip
through packaging/build.ps1, then write dist/SHA256SUMS.txt.

With -Publish: additionally verify that an existing annotated tag v<version>
points at HEAD and matches origin/main, push that tag if it is not on origin
(never force), create a DRAFT GitHub release from docs/releases/v<version>.md,
upload the two artifacts and SHA256SUMS.txt, then publish the release. Existing
releases, assets and tags are never modified or replaced.

Works with Windows PowerShell 5.1 and PowerShell 7. GitHub authentication
comes from Git Credential Manager via `git credential fill`; the token is
never printed.

.PARAMETER AllowDirty
Local verification only: allow an unclean worktree. Not allowed with -Publish.

.PARAMETER SkipTests
Skip Ruff and pytest. Not allowed with -Publish.

.PARAMETER SkipBuild
Reuse existing dist artifacts and only (re)generate SHA256SUMS.txt. Not allowed
with -Publish.

.PARAMETER Repository
GitHub repository in owner/name form.

.PARAMETER Python
Python interpreter for checks and the build. Defaults to
MEDIA_LIBRARY_PYTHON, then .venv\Scripts\python.exe.

.EXAMPLE
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\release.ps1

.EXAMPLE
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\release.ps1 -Publish
#>
[CmdletBinding()]
param(
    [switch]$Publish,
    [switch]$AllowDirty,
    [switch]$SkipTests,
    [switch]$SkipBuild,
    [ValidatePattern('^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')]
    [string]$Repository = 'RapidClimb/media-library',
    [string]$Python = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProgressPreference = 'SilentlyContinue'
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
} catch {
    # Older .NET runtimes may already default to TLS 1.2.
}

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $projectRoot
$python = $Python
if ([string]::IsNullOrWhiteSpace($python)) {
    $python = $env:MEDIA_LIBRARY_PYTHON
}
if ([string]::IsNullOrWhiteSpace($python)) {
    $python = Join-Path $projectRoot '.venv\Scripts\python.exe'
}
if (-not (Test-Path -LiteralPath $python)) {
    throw "Python interpreter not found: $python. Pass -Python <path> or set MEDIA_LIBRARY_PYTHON."
}

if ($Publish -and ($AllowDirty -or $SkipTests -or $SkipBuild)) {
    throw '-Publish requires a full clean run: do not combine it with -AllowDirty, -SkipTests or -SkipBuild.'
}

# ---------------------------------------------------------------- version and worktree preflight
$version = "$(& $python 'scripts\check_release.py' | Out-String)".Trim()
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($version)) {
    throw 'Release metadata check failed (scripts/check_release.py).'
}
Write-Host '== Repository metrics =='
& $python 'scripts\repo_metrics.py' --check
if ($LASTEXITCODE -ne 0) { throw 'Repository metrics check failed (scripts/repo_metrics.py).' }
$tag = "v$version"
Write-Host "== Media Library $version release pipeline =="

$status = & git status --porcelain
if ($LASTEXITCODE -ne 0) {
    throw 'Not inside a git worktree; release.ps1 must run from the repository.'
}
$dirty = @($status | Where-Object { $_ })
if ($dirty.Count -gt 0) {
    if (-not $AllowDirty) {
        throw 'Working tree is not clean. Commit or stash changes before releasing (use -AllowDirty only for local verification).'
    }
    Write-Warning 'Worktree is dirty (-AllowDirty); these artifacts are for local verification only.'
}

if ($Publish) {
    $branch = "$(& git rev-parse --abbrev-ref HEAD)".Trim()
    if ($LASTEXITCODE -ne 0 -or $branch -ne 'main') {
        throw "Publishing requires the main branch (current: $branch)."
    }
    $head = "$(& git rev-parse HEAD)".Trim()
    $ErrorActionPreference = 'Continue'
    $tagType = "$(& git cat-file -t "refs/tags/$tag" 2>$null)".Trim()
    $tagTypeExit = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($tagTypeExit -ne 0 -or $tagType -ne 'tag') {
        throw "Annotated tag $tag does not exist. Create it at HEAD first (git tag -a $tag -m `"Media Library $version`"); never move an existing tag."
    }
    $tagCommit = "$(& git rev-list -n 1 "refs/tags/$tag")".Trim()
    if ($LASTEXITCODE -ne 0 -or $tagCommit -ne $head) {
        throw "Tag $tag does not point at HEAD ($head). Refusing to move or reuse a tag."
    }
    Write-Host "Annotated tag $tag verified at $head"

    $pinnedNotesPath = Join-Path $projectRoot "docs\releases\$tag.md"
    if (Test-Path -LiteralPath $pinnedNotesPath -PathType Leaf) {
        $pinnedNotes = [IO.File]::ReadAllText($pinnedNotesPath, [Text.Encoding]::UTF8)
        if ($pinnedNotes -match '[0-9a-fA-F]{64}') {
            throw "Release notes for $tag contain pinned artifact hashes. -Publish rebuilds before upload and would invalidate them; use scripts/publish_frozen_release.ps1 with the verified frozen artifacts instead."
        }
    }
}

# ---------------------------------------------------------------- checks
if (-not $SkipTests) {
    Write-Host '== Ruff check =='
    & $python -m ruff check .
    if ($LASTEXITCODE -ne 0) { throw 'Ruff check failed.' }
    Write-Host '== Ruff format check =='
    & $python -m ruff format --check .
    if ($LASTEXITCODE -ne 0) { throw 'Ruff format check failed.' }
    Write-Host '== Pytest (warnings are errors, sharded) =='
    & $python scripts\run_test_shards.py --workers 4 --output-dir .local\test-shards --coverage-json coverage.json
    if ($LASTEXITCODE -ne 0) { throw 'Pytest failed.' }
} else {
    Write-Warning 'Skipping Ruff and pytest (-SkipTests); artifacts are for local verification only.'
}

# ---------------------------------------------------------------- build
if (-not $SkipBuild) {
    Write-Host '== Build installer and portable zip =='
    & (Join-Path $projectRoot 'packaging\build.ps1') -Python $python
    if ($LASTEXITCODE -ne 0) { throw 'packaging/build.ps1 failed.' }
} else {
    Write-Warning 'Reusing existing dist artifacts (-SkipBuild).'
}

# ---------------------------------------------------------------- checksums
$distDir = Join-Path $projectRoot 'dist'
$installer = Join-Path $distDir "installer\MediaLibrary-Setup-$version.exe"
$portable = Join-Path $distDir "MediaLibrary-$version-portable.zip"
foreach ($artifact in @($installer, $portable)) {
    if (-not (Test-Path -LiteralPath $artifact -PathType Leaf)) {
        throw "Missing release artifact: $artifact"
    }
    if ((Get-Item -LiteralPath $artifact).Length -le 0) {
        throw "Empty release artifact: $artifact"
    }
}

$checksumLines = [System.Collections.Generic.List[string]]::new()
$hashes = @{}
foreach ($pair in @(
    @{ Path = $installer; Name = (Split-Path -Leaf $installer) },
    @{ Path = $portable; Name = (Split-Path -Leaf $portable) }
)) {
    $hash = (Get-FileHash -LiteralPath $pair.Path -Algorithm SHA256).Hash.ToLowerInvariant()
    $hashes[$pair.Name] = $hash
    $checksumLines.Add("$hash  $($pair.Name)")
}
$sumPath = Join-Path $distDir 'SHA256SUMS.txt'
$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[System.IO.File]::WriteAllText($sumPath, (($checksumLines -join "`n") + "`n"), $utf8NoBom)

# Verify the file we just wrote in standard `sha256sum -c` format.
$artifactByName = @{
    (Split-Path -Leaf $installer) = $installer
    (Split-Path -Leaf $portable)  = $portable
}
foreach ($line in [System.IO.File]::ReadAllLines($sumPath)) {
    if ($line -notmatch '^([0-9a-f]{64})  (.+)$') { throw "Malformed checksum line: $line" }
    $expectedHash = $Matches[1]
    $name = $Matches[2]
    if (-not $artifactByName.ContainsKey($name)) { throw "Unexpected file in checksum list: $name" }
    $actualHash = (Get-FileHash -LiteralPath $artifactByName[$name] -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $expectedHash) { throw "Checksum verification failed for $name" }
}

Write-Host '== Release artifacts =='
Write-Host ("{0}  {1} B  {2}" -f (Split-Path -Leaf $installer), (Get-Item -LiteralPath $installer).Length, $hashes[(Split-Path -Leaf $installer)])
Write-Host ("{0}  {1} B  {2}" -f (Split-Path -Leaf $portable), (Get-Item -LiteralPath $portable).Length, $hashes[(Split-Path -Leaf $portable)])
Write-Host "Checksums: $sumPath"

if (-not $Publish) {
    Write-Host ''
    Write-Host 'Local build/verification complete. Nothing was committed, tagged, pushed, or uploaded.'
    Write-Host "To publish: commit and push main, create the annotated tag $tag at HEAD, then run this script with -Publish."
    return
}

# ---------------------------------------------------------------- GitHub publish
$ErrorActionPreference = 'Continue'
$credential = @("protocol=https`nhost=github.com`n`n" | & git credential fill 2>$null)
$credentialExit = $LASTEXITCODE
$ErrorActionPreference = 'Stop'
if ($credentialExit -ne 0) {
    throw 'git credential fill failed; sign in to GitHub with Git Credential Manager first.'
}
$token = $null
foreach ($line in $credential) {
    if ($line -match '^password=(.+)$') { $token = $Matches[1] }
}
if ([string]::IsNullOrWhiteSpace($token)) {
    throw 'No GitHub token was returned by Git Credential Manager.'
}
$headers = @{
    Authorization          = "Bearer $token"
    Accept                 = 'application/vnd.github+json'
    'X-GitHub-Api-Version' = '2022-11-28'
    'User-Agent'           = 'media-library-release-script'
}
$apiBase = "https://api.github.com/repos/$Repository"

function Get-ReleaseByTag {
    param([string]$TagName)
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Method Get -Uri "$apiBase/releases/tags/$TagName" -Headers $headers -TimeoutSec 60
        return ($response.Content | ConvertFrom-Json)
    } catch {
        $statusCode = $null
        if ($_.Exception.Response) { $statusCode = [int]$_.Exception.Response.StatusCode }
        if ($statusCode -eq 404) { return $null }
        throw
    }
}

if ($null -ne (Get-ReleaseByTag $tag)) {
    throw "GitHub release $tag already exists. Existing releases and assets are never replaced; bump the version instead."
}

$remoteMain = @(& git ls-remote origin 'refs/heads/main')
if ($LASTEXITCODE -ne 0 -or $remoteMain.Count -eq 0) {
    throw 'git ls-remote origin failed; check network access to github.com.'
}
$remoteMainHash = (($remoteMain[0] -split '\s+')[0]).Trim()
$head = "$(& git rev-parse HEAD)".Trim()
if ($remoteMainHash -ne $head) {
    throw "origin/main ($remoteMainHash) does not match HEAD ($head). Push main before publishing."
}

$remoteTag = @(& git ls-remote origin "refs/tags/$tag" "refs/tags/${tag}^{}")
if ($LASTEXITCODE -ne 0) { throw 'git ls-remote origin failed while checking tags.' }
$remoteTagLine = $remoteTag | Where-Object { $_ -and ($_ -notmatch '\^\{\}$') } | Select-Object -First 1
if ($null -eq $remoteTagLine) {
    $pushed = $false
    for ($attempt = 1; $attempt -le 3 -and -not $pushed; $attempt++) {
        Write-Host "Pushing tag $tag (attempt $attempt of 3) ..."
        & git push origin "refs/tags/$tag"
        if ($LASTEXITCODE -eq 0) { $pushed = $true; break }
        Start-Sleep -Seconds (3 * $attempt)
    }
    if (-not $pushed) {
        throw "Could not push tag $tag after 3 attempts. Re-run -Publish later; the tag and build are unchanged."
    }
    $remoteTag = @(& git ls-remote origin "refs/tags/$tag" "refs/tags/${tag}^{}")
    if ($LASTEXITCODE -ne 0) { throw 'git ls-remote origin failed after pushing the tag.' }
    $remoteTagLine = $remoteTag | Where-Object { $_ -and ($_ -notmatch '\^\{\}$') } | Select-Object -First 1
}
if ($null -eq $remoteTagLine) { throw "Tag $tag is missing from origin after push." }
$localTagObject = "$(& git rev-parse "refs/tags/$tag")".Trim()
$remoteTagObject = (($remoteTagLine -split '\s+')[0]).Trim()
if ($remoteTagObject -ne $localTagObject) {
    throw "Remote tag $tag points to a different object than the local tag. Never move or replace a published tag; bump the version instead."
}
$remotePeeled = $remoteTag | Where-Object { $_ -match '\^\{\}$' } | Select-Object -First 1
if ($null -ne $remotePeeled) {
    $remotePeeledHash = (($remotePeeled -split '\s+')[0]).Trim()
    if ($remotePeeledHash -ne $head) { throw "Remote tag $tag does not peel to HEAD." }
}
Write-Host "Tag $tag verified on origin."

$notesPath = Join-Path $projectRoot "docs\releases\$tag.md"
if (-not (Test-Path -LiteralPath $notesPath -PathType Leaf)) {
    throw "Release notes missing: $notesPath"
}
$notes = [System.IO.File]::ReadAllText($notesPath, $utf8NoBom)
$draftPayload = @{
    tag_name   = $tag
    name       = "Media Library $version"
    body       = $notes
    draft      = $true
    prerelease = $false
} | ConvertTo-Json -Depth 5
$draft = Invoke-RestMethod -UseBasicParsing -Method Post -Uri "$apiBase/releases" -Headers $headers -Body ([System.Text.Encoding]::UTF8.GetBytes($draftPayload)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 60
if (-not $draft.id) { throw 'GitHub did not return a draft release id.' }
Write-Host "Draft release created: $($draft.html_url)"

$assetsToUpload = @(
    @{ Path = $installer; Name = (Split-Path -Leaf $installer) },
    @{ Path = $portable; Name = (Split-Path -Leaf $portable) },
    @{ Path = $sumPath; Name = 'SHA256SUMS.txt' }
)
try {
    foreach ($asset in $assetsToUpload) {
        $uploadUri = "https://uploads.github.com/repos/$Repository/releases/$($draft.id)/assets?name=$([uri]::EscapeDataString($asset.Name))"
        Write-Host "Uploading $($asset.Name) ($((Get-Item -LiteralPath $asset.Path).Length) B) ..."
        $response = Invoke-WebRequest -UseBasicParsing -Method Post -Uri $uploadUri -Headers $headers -InFile $asset.Path -ContentType 'application/octet-stream' -TimeoutSec 900
        if ($response.StatusCode -ne 201) {
            throw "Upload of $($asset.Name) returned HTTP $($response.StatusCode)."
        }
    }
    $published = Invoke-RestMethod -UseBasicParsing -Method Patch -Uri "$apiBase/releases/$($draft.id)" -Headers $headers -Body (@{ draft = $false } | ConvertTo-Json) -ContentType 'application/json; charset=utf-8' -TimeoutSec 60
} catch {
    Write-Host "Publishing failed: $($_.Exception.Message)"
    Write-Host "A draft release may remain at $($draft.html_url). Existing releases and assets were not modified."
    throw
}
Write-Host "Release published: $($published.html_url)"

$verify = Get-ReleaseByTag $tag
if ($null -eq $verify -or $verify.draft) { throw 'Published release could not be verified.' }
foreach ($asset in $assetsToUpload) {
    $match = @($verify.assets | Where-Object { $_.name -eq $asset.Name }) | Select-Object -First 1
    if ($null -eq $match) { throw "Published release is missing asset $($asset.Name)." }
    $size = (Get-Item -LiteralPath $asset.Path).Length
    if ([int64]$match.size -ne [int64]$size) {
        throw "Asset size mismatch for $($asset.Name): local $size, GitHub $($match.size)."
    }
    if ($match.PSObject.Properties.Name -contains 'digest' -and $match.digest) {
        $expectedDigest = 'sha256:' + (Get-FileHash -LiteralPath $asset.Path -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($match.digest -ne $expectedDigest) { throw "Asset digest mismatch for $($asset.Name)." }
    }
}
Write-Host 'Published release verified: tag, asset names, sizes, and (when provided) SHA-256 digests match.'

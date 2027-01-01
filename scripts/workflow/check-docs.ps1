<#
.SYNOPSIS
Checks project documentation for stale or misleading content.

.DESCRIPTION
Read-only checks for Markdown documents in the project working tree:

- docs/plans/*.md metadata: status, owner, last/next review and replacement;
- active plans whose next review date has passed;
- current prose docs that link to superseded or expired plans (plans themselves,
  history, release notes and changelog entries are excluded);
- invalid relative inline or reference-style Markdown links and images;
- machine-local absolute paths (Windows drive / UNC / POSIX home) and concrete
  .local evidence paths in docs outside the suite-managed docs/workflow standard
  (generic examples and the configured local handoff path are allowed;
  docs/history, docs/releases and CHANGELOG files are historical and exempt);
- root-level Markdown other than the allowed entry documents (README, CONTRIBUTING,
  AGENTS, CHANGELOG, SECURITY, SUPPORT, LICENSE, NOTICE, CODE_OF_CONDUCT, ROADMAP,
  CLAUDE, GEMINI);
- duplicate PR templates in docs/workflow/templates and .github (the docs path must
  be a short pointer without a second-level heading);
- Markdown, manifest and PR-template files reached through a symlink or junction
  below the project root.

When git is available, files are taken from "git ls-files --cached --others
--exclude-standard", so newly written docs are checked before they are staged.
Otherwise the working tree is scanned while skipping .git, .local, build and
dependency directories. Git file enumeration uses --no-optional-locks. The
script never writes files or uses the network.

An optional .workflow-kit/config.json may declare narrow local-path exceptions
for current documentation under checkDocs.localPathAllowlist. Each entry needs
a path prefix, an exact list of files, and a reason; wildcards and file-wide
blanket exemptions are rejected. Malformed entries are reported as errors.

.PARAMETER ProjectRoot
Project directory to check. A relative path is resolved from the current
directory. Defaults to the current directory.

.PARAMETER Json
Emit one machine-readable JSON object instead of the human-readable summary.

.EXAMPLE
pwsh -NoProfile -File .\scripts\workflow\check-docs.ps1 -ProjectRoot .

.EXAMPLE
pwsh -NoProfile -File .\scripts\workflow\check-docs.ps1 -ProjectRoot D:\Projects\my-app -Json
#>
#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$ProjectRoot = (Get-Location).Path,
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$separatorChars = [char[]]@('\', '/')
$script:checkErrors = New-Object 'System.Collections.Generic.List[string]'
$script:checkWarnings = New-Object 'System.Collections.Generic.List[string]'
$script:checkPlans = New-Object 'System.Collections.Generic.List[object]'
$script:checkedMarkdown = 0
$script:checkedLinks = 0
$script:projectDir = $null
$script:handoffRelative = '.local/handoff/CURRENT.md'
$script:planLabels = '状态|负责人|创建日期|最后复核(?:日期)?|下次复核(?:日期)?|取代\s*/\s*被取代|取代|被取代|关联\s*issue\s*/\s*PR'
$script:allowedPlanStatuses = @('draft', 'accepted', 'in-progress', 'done', 'superseded', 'expired')
$script:terminalPlanStatuses = @('done', 'superseded', 'expired')

function Add-DocError {
    param([string]$Message)
    $script:checkErrors.Add($Message) | Out-Null
}

function Add-DocWarning {
    param([string]$Message)
    $script:checkWarnings.Add($Message) | Out-Null
}

function Resolve-ProjectChild {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$RelativePath
    )
    if ([string]::IsNullOrWhiteSpace($RelativePath)) {
        throw 'Relative path is empty.'
    }
    if ([IO.Path]::IsPathRooted($RelativePath)) {
        throw "Absolute path is not allowed here: $RelativePath"
    }
    $native = $RelativePath.Replace('/', [IO.Path]::DirectorySeparatorChar)
    $full = [IO.Path]::GetFullPath((Join-Path $Root $native))
    $prefix = $Root.TrimEnd($separatorChars) + [IO.Path]::DirectorySeparatorChar
    if (-not $full.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Path leaves the project root: $RelativePath"
    }
    return $full
}

function Get-RelativeProjectPath {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$FullPath
    )
    return ([IO.Path]::GetRelativePath($Root, $FullPath) -replace '\\', '/')
}

function Test-ChildPathHasReparsePoint {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$FullPath
    )
    $rootFull = [IO.Path]::GetFullPath($Root).TrimEnd($separatorChars)
    $full = [IO.Path]::GetFullPath($FullPath)
    if ($full.Equals($rootFull, [StringComparison]::OrdinalIgnoreCase)) { return $false }
    $relative = [IO.Path]::GetRelativePath($rootFull, $full)
    if ($relative.StartsWith('..') -or [IO.Path]::IsPathRooted($relative)) { return $true }
    $current = $rootFull
    try {
        foreach ($segment in ($relative -split '[\\/]')) {
            if ([string]::IsNullOrEmpty($segment)) { continue }
            $current = Join-Path $current $segment
            if (-not (Test-Path -LiteralPath $current)) { break }
            $item = Get-Item -LiteralPath $current -Force -ErrorAction Stop
            if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { return $true }
        }
    } catch {
        return $true
    }
    return $false
}

function Get-DocScanFiles {
    param([Parameter(Mandatory = $true)][string]$Root)

    $gitCommand = Get-Command git -ErrorAction SilentlyContinue
    if ($null -ne $gitCommand) {
        $gitFiles = @(& git --no-optional-locks -C $Root -c core.quotepath=false ls-files --cached --others --exclude-standard 2>$null)
        if ($LASTEXITCODE -eq 0) {
            $result = New-Object 'System.Collections.Generic.List[string]'
            foreach ($relativePath in $gitFiles) {
                if (-not ([string]$relativePath -match '(?i)\.md$')) { continue }
                try {
                    $full = Resolve-ProjectChild -Root $Root -RelativePath ([string]$relativePath)
                } catch {
                    continue
                }
                if (Test-Path -LiteralPath $full -PathType Leaf) {
                    if (Test-ChildPathHasReparsePoint -Root $Root -FullPath $full) {
                        Add-DocError "Refusing to read Markdown that traverses a symlink or junction below the project root: $relativePath"
                        continue
                    }
                    $result.Add($full) | Out-Null
                }
            }
            return @($result.ToArray() | Sort-Object -Unique)
        }
    }

    $excludedTopLevel = @('.git', '.local', '.workflow-kit', 'node_modules', '.venv', 'venv', 'build', 'dist', '__pycache__')
    $fallback = New-Object 'System.Collections.Generic.List[string]'
    $allFiles = @(Get-ChildItem -LiteralPath $Root -Recurse -File -Filter '*.md' -ErrorAction SilentlyContinue)
    foreach ($file in $allFiles) {
        $relative = Get-RelativeProjectPath -Root $Root -FullPath $file.FullName
        $topLevel = ($relative -split '/', 2)[0]
        if ($topLevel -in $excludedTopLevel) { continue }
        if (Test-ChildPathHasReparsePoint -Root $Root -FullPath $file.FullName) {
            Add-DocError "Refusing to read Markdown that traverses a symlink or junction below the project root: $relative"
            continue
        }
        $fallback.Add($file.FullName) | Out-Null
    }
    return @($fallback.ToArray() | Sort-Object -Unique)
}

function Convert-MetaValue {
    param([string]$Value)
    if ($null -eq $Value) { return $null }
    $clean = $Value.Trim()
    $clean = [regex]::Replace($clean, '^[\s`*]+|[\s`*]+$', '')
    return $clean.Trim()
}

function Get-PlanMetaValue {
    param(
        [Parameter(Mandatory = $true)][string]$Text,
        [Parameter(Mandatory = $true)][string]$LabelPattern
    )
    $lines = $Text -split "\r?\n"
    $lineLimit = [Math]::Min($lines.Count, 40)
    for ($index = 0; $index -lt $lineLimit; $index++) {
        $line = $lines[$index]
        if ($line -match '^#{2,}\s') { break }
        if ($line -notmatch '^\s*>') { continue }
        $body = $line -replace '^\s*>\s?', ''
        $pattern = '(?:' + $LabelPattern + ')\s*[：:]\s*(?<value>.+?)(?=\s*(?:' + $script:planLabels + ')\s*[：:]|\s*$)'
        $match = [regex]::Match($body, $pattern, [Text.RegularExpressions.RegexOptions]::IgnoreCase)
        if ($match.Success) {
            return (Convert-MetaValue -Value $match.Groups['value'].Value)
        }
    }
    return $null
}

function Test-IsoDateValue {
    param([string]$Value)
    if ([string]::IsNullOrWhiteSpace($Value)) { return $false }
    if ($Value -notmatch '^\d{4}-\d{2}-\d{2}$') { return $false }
    $parsed = [datetime]::MinValue
    return [datetime]::TryParseExact(
        $Value,
        'yyyy-MM-dd',
        [Globalization.CultureInfo]::InvariantCulture,
        [Globalization.DateTimeStyles]::None,
        [ref]$parsed
    )
}

function Get-ProseLines {
    param([Parameter(Mandatory = $true)][string]$Text)

    $result = New-Object 'System.Collections.Generic.List[object]'
    $lines = $Text -split "\r?\n"
    $insideFence = $false
    $fenceCharacter = ''
    $fenceLength = 0
    for ($index = 0; $index -lt $lines.Count; $index++) {
        $line = $lines[$index]
        if ($insideFence) {
            $closePattern = '^\s*' + [regex]::Escape($fenceCharacter) + '{' + $fenceLength + ',}\s*$'
            if ($line -match $closePattern) {
                $insideFence = $false
            }
            continue
        }
        $openMatch = [regex]::Match($line, '^\s*(?<fence>`{3,}|~{3,})')
        if ($openMatch.Success) {
            $fenceText = $openMatch.Groups['fence'].Value
            $insideFence = $true
            $fenceCharacter = $fenceText.Substring(0, 1)
            $fenceLength = $fenceText.Length
            continue
        }
        $withoutInlineCode = [regex]::Replace($line, '`[^`]*`', '')
        $result.Add([pscustomobject]@{ Number = $index + 1; Text = $withoutInlineCode }) | Out-Null
    }
    return $result.ToArray()
}

function Resolve-MarkdownTarget {
    param(
        [Parameter(Mandatory = $true)][string]$DocumentPath,
        [Parameter(Mandatory = $true)][string]$RawTarget
    )
    $candidate = $RawTarget.Trim()
    if ($candidate.StartsWith('<')) {
        $end = $candidate.IndexOf('>')
        if ($end -gt 1) { $candidate = $candidate.Substring(1, $end - 1) } else { return $null }
    } else {
        $candidate = @($candidate -split '\s+', 2)[0]
    }
    if ([string]::IsNullOrWhiteSpace($candidate)) { return $null }
    if ($candidate.StartsWith('#')) { return $null }
    if ($candidate.StartsWith('//')) { return $null }
    if ($candidate -match '^[A-Za-z][A-Za-z0-9+.-]*:') { return $null }

    $queryIndex = $candidate.IndexOf('?')
    if ($queryIndex -ge 0) { $candidate = $candidate.Substring(0, $queryIndex) }
    $fragmentIndex = $candidate.IndexOf('#')
    if ($fragmentIndex -ge 0) { $candidate = $candidate.Substring(0, $fragmentIndex) }
    if ([string]::IsNullOrWhiteSpace($candidate)) { return $null }

    try {
        $candidate = [Uri]::UnescapeDataString($candidate)
    } catch {
        return $null
    }
    $candidate = $candidate.Replace('/', [IO.Path]::DirectorySeparatorChar)
    if ($candidate.StartsWith([IO.Path]::DirectorySeparatorChar)) {
        $combined = Join-Path $script:projectDir $candidate.TrimStart($separatorChars)
    } else {
        $combined = Join-Path (Split-Path -Parent $DocumentPath) $candidate
    }
    try {
        return [IO.Path]::GetFullPath($combined)
    } catch {
        return $null
    }
}

function Test-DocLinkTarget {
    param(
        [Parameter(Mandatory = $true)][string]$DocumentPath,
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$RelativePath,
        [Parameter(Mandatory = $true)][int]$LineNumber,
        [Parameter(Mandatory = $true)][string]$RawTarget,
        [bool]$CheckStaleReferences = $false,
        $StalePlanPaths = $null
    )
    $resolved = Resolve-MarkdownTarget -DocumentPath $DocumentPath -RawTarget $RawTarget
    if ($null -eq $resolved) { return }
    $script:checkedLinks++
    $projectPrefix = $Root + [IO.Path]::DirectorySeparatorChar
    if ($resolved.Equals($Root, [StringComparison]::OrdinalIgnoreCase) -or
        -not $resolved.StartsWith($projectPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        Add-DocError ("Relative link leaves the project root in {0} line {1}: {2}" -f $RelativePath, $LineNumber, $RawTarget)
        return
    }
    if (-not (Test-Path -LiteralPath $resolved)) {
        Add-DocError ("Broken local Markdown link in {0} line {1}: {2}" -f $RelativePath, $LineNumber, $RawTarget)
    }
    if ($CheckStaleReferences -and $null -ne $StalePlanPaths -and $StalePlanPaths.Contains($resolved)) {
        Add-DocError ("Current docs link to a superseded or expired plan in {0} line {1}: {2}. Link to the accepted replacement or docs/history instead." -f $RelativePath, $LineNumber, $RawTarget)
    }
}

function Convert-NormalizedLocalPath {
    param([string]$Path)
    if ($null -eq $Path) { return '' }
    $value = $Path.Trim().Replace('\', '/')
    return $value.TrimEnd('`', '"', "'", ',', ';', ':', ')', ']', '}')
}

function Test-DocLocalPathAllowed {
    param(
        [Parameter(Mandatory = $true)][string]$RelativePath,
        [Parameter(Mandatory = $true)][string]$CandidatePath,
        $Allowlist
    )
    if ($null -eq $Allowlist) { return $false }
    $normalized = Convert-NormalizedLocalPath -Path $CandidatePath
    if ([string]::IsNullOrWhiteSpace($normalized)) { return $false }
    foreach ($entry in $Allowlist) {
        if ($null -eq $entry) { continue }
        $prefix = ([string]$entry.prefix).TrimEnd('/')
        if ([string]::IsNullOrWhiteSpace($prefix)) { continue }
        $matchesPrefix = (
            $normalized.Equals($prefix, [StringComparison]::OrdinalIgnoreCase) -or
            $normalized.StartsWith($prefix + '/', [StringComparison]::OrdinalIgnoreCase)
        )
        if (-not $matchesPrefix) { continue }
        foreach ($allowedFile in @($entry.files)) {
            if ($RelativePath.Equals((Convert-NormalizedLocalPath -Path ([string]$allowedFile)), [StringComparison]::OrdinalIgnoreCase)) {
                return $true
            }
        }
    }
    return $false
}

function Test-IsHistoricalDoc {
    param([Parameter(Mandatory = $true)][string]$RelativePath)
    return (
        $RelativePath -match '(?i)^docs/(?:history|releases)/' -or
        $RelativePath -match '(?i)^(?:docs/)?CHANGELOG\.md$'
    )
}

function Get-ShortText {
    param([string]$Text, [int]$MaxLength = 130)
    if ($null -eq $Text) { return '' }
    $oneLine = ($Text -replace '\s+', ' ').Trim()
    if ($oneLine.Length -le $MaxLength) { return $oneLine }
    return $oneLine.Substring(0, $MaxLength - 3) + '...'
}

try {
    if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
        throw 'ProjectRoot is empty.'
    }
    $projectInput = $ProjectRoot
    if (-not [IO.Path]::IsPathRooted($projectInput)) {
        $projectInput = Join-Path (Get-Location).Path $projectInput
    }
    $projectDir = [IO.Path]::GetFullPath($projectInput).TrimEnd($separatorChars)
    if (-not (Test-Path -LiteralPath $projectDir -PathType Container)) {
        throw "ProjectRoot is not an existing directory: $projectDir"
    }
    $script:projectDir = $projectDir

    $manifestPath = Resolve-ProjectChild -Root $projectDir -RelativePath '.workflow-kit/MANIFEST.json'
    if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
        if (Test-ChildPathHasReparsePoint -Root $projectDir -FullPath $manifestPath) {
            Add-DocError 'Refusing to read .workflow-kit/MANIFEST.json through a symlink or junction below the project root.'
        } else {
            try {
                $manifest = [IO.File]::ReadAllText($manifestPath, [Text.Encoding]::UTF8) | ConvertFrom-Json
                if (-not [string]::IsNullOrWhiteSpace([string]$manifest.handoffPath)) {
                    $configuredHandoff = ([string]$manifest.handoffPath).Replace('\', '/')
                    try {
                        $null = Resolve-ProjectChild -Root $projectDir -RelativePath $configuredHandoff
                        $script:handoffRelative = $configuredHandoff
                    } catch {
                        Add-DocWarning "MANIFEST.json handoffPath is unsafe or invalid: $configuredHandoff"
                    }
                }
            } catch {
                Add-DocWarning 'MANIFEST.json could not be parsed; using the default handoff path.'
            }
        }
    }

    $localPathAllowlist = New-Object 'System.Collections.Generic.List[object]'
    $configPath = Resolve-ProjectChild -Root $projectDir -RelativePath '.workflow-kit/config.json'
    if (Test-Path -LiteralPath $configPath -PathType Leaf) {
        if (Test-ChildPathHasReparsePoint -Root $projectDir -FullPath $configPath) {
            Add-DocError 'Refusing to read .workflow-kit/config.json through a symlink or junction below the project root.'
        } else {
            $config = $null
            try {
                $config = [IO.File]::ReadAllText($configPath, [Text.Encoding]::UTF8) | ConvertFrom-Json
            } catch {
                Add-DocError "Cannot parse .workflow-kit/config.json: $($_.Exception.Message)"
            }
            if ($null -ne $config -and $null -ne $config.checkDocs -and $null -ne $config.checkDocs.localPathAllowlist) {
                $entryNumber = 0
                foreach ($entry in @($config.checkDocs.localPathAllowlist)) {
                    $entryNumber++
                    if ($null -eq $entry) {
                        Add-DocError "Invalid localPathAllowlist entry $entryNumber in .workflow-kit/config.json: empty entry."
                        continue
                    }
                    $prefix = Convert-NormalizedLocalPath -Path ([string]$entry.prefix)
                    $prefix = $prefix.TrimEnd('/')
                    $files = @($entry.files | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) } | ForEach-Object {
                        Convert-NormalizedLocalPath -Path ([string]$_)
                    })
                    $reason = ''
                    if ($null -ne $entry.reason) { $reason = ([string]$entry.reason).Trim() }
                    $invalidParts = New-Object 'System.Collections.Generic.List[string]'
                    if ([string]::IsNullOrWhiteSpace($prefix) -or $prefix -in @('.', '..', '/')) {
                        $invalidParts.Add('prefix') | Out-Null
                    }
                    if ($prefix -match '[*?<>|]') { $invalidParts.Add('prefix has wildcards or reserved characters') | Out-Null }
                    if ($files.Count -eq 0) {
                        $invalidParts.Add('files') | Out-Null
                    } elseif (@($files | Where-Object { $_ -match '[*?]' }).Count -gt 0) {
                        $invalidParts.Add('files must be exact relative paths without wildcards') | Out-Null
                    }
                    if ([string]::IsNullOrWhiteSpace($reason)) { $invalidParts.Add('reason') | Out-Null }
                    if ($invalidParts.Count -gt 0) {
                        Add-DocError "Invalid localPathAllowlist entry $entryNumber in .workflow-kit/config.json: $($invalidParts -join ', ')."
                        continue
                    }
                    $localPathAllowlist.Add([pscustomobject]@{
                        prefix = $prefix
                        files = $files
                        reason = $reason
                    }) | Out-Null
                }
            }
        }
    }

    $scanFiles = @(Get-DocScanFiles -Root $projectDir)
    $script:checkedMarkdown = $scanFiles.Count
    $stalePlanPaths = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    $today = (Get-Date).Date

    # Collect retiring plans first so a referenced plan is known regardless of
    # whether it sorts before or after the document that links to it.
    foreach ($filePath in $scanFiles) {
        $relativePath = Get-RelativeProjectPath -Root $projectDir -FullPath $filePath
        if ($relativePath -match '(?i)^docs/plans/(?:.*/)?README\.md$') { continue }
        if ($relativePath -notmatch '(?i)^docs/plans/.+\.md$') { continue }
        try {
            $prepassText = [IO.File]::ReadAllText($filePath, [Text.Encoding]::UTF8)
        } catch {
            continue
        }
        $prepassStatusValue = Get-PlanMetaValue -Text $prepassText -LabelPattern '状态'
        if ([string]::IsNullOrWhiteSpace($prepassStatusValue)) { continue }
        $prepassStatus = $prepassStatusValue.Trim().ToLowerInvariant()
        if ($prepassStatus -in @('superseded', 'expired')) {
            $stalePlanPaths.Add($filePath) | Out-Null
        }
    }

    foreach ($filePath in $scanFiles) {
        $relativePath = Get-RelativeProjectPath -Root $projectDir -FullPath $filePath
        try {
            $text = [IO.File]::ReadAllText($filePath, [Text.Encoding]::UTF8)
        } catch {
            Add-DocError "Cannot read Markdown file $relativePath : $($_.Exception.Message)"
            continue
        }

        $isPlanReadme = $relativePath -match '(?i)^docs/plans/(?:.*/)?README\.md$'
        if (-not $isPlanReadme -and $relativePath -match '(?i)^docs/plans/.+\.md$') {
            $planErrorCountBefore = $script:checkErrors.Count
            $statusValue = Get-PlanMetaValue -Text $text -LabelPattern '状态'
            $ownerValue = Get-PlanMetaValue -Text $text -LabelPattern '负责人'
            $lastReviewValue = Get-PlanMetaValue -Text $text -LabelPattern '最后复核(?:日期)?'
            $nextReviewValue = Get-PlanMetaValue -Text $text -LabelPattern '下次复核(?:日期)?'
            $replacementValue = Get-PlanMetaValue -Text $text -LabelPattern '取代\s*/\s*被取代|取代|被取代'

            $status = ''
            if ([string]::IsNullOrWhiteSpace($statusValue)) {
                Add-DocError "Plan is missing metadata field 状态: $relativePath"
            } else {
                $normalizedStatus = $statusValue.Trim().ToLowerInvariant()
                if ($normalizedStatus -in $script:allowedPlanStatuses) {
                    $status = $normalizedStatus
                } else {
                    Add-DocError "Plan has invalid 状态 '$statusValue' (use draft/accepted/in-progress/done/superseded/expired): $relativePath"
                }
            }

            if ([string]::IsNullOrWhiteSpace($ownerValue) -or $ownerValue -match '[<>]' -or $ownerValue -in @('待填写', '待确认', 'TBD', 'TODO')) {
                Add-DocError "Plan is missing a real 负责人: $relativePath"
            }

            if (-not (Test-IsoDateValue -Value $lastReviewValue)) {
                Add-DocError "Plan 最后复核 must be a valid YYYY-MM-DD date: $relativePath"
            }

            $nextIsValid = Test-IsoDateValue -Value $nextReviewValue
            $terminalDateAllowed = $status -in $script:terminalPlanStatuses -and $nextReviewValue -in @('无', '不适用', 'N/A', '-')
            if (-not $nextIsValid -and -not $terminalDateAllowed) {
                Add-DocError "Plan 下次复核 must be a valid YYYY-MM-DD date (terminal plans may use 无): $relativePath"
            }
            if ($nextIsValid -and $status -in @('accepted', 'in-progress')) {
                $nextDate = [datetime]::ParseExact(
                    $nextReviewValue,
                    'yyyy-MM-dd',
                    [Globalization.CultureInfo]::InvariantCulture
                )
                if ($nextDate -lt $today) {
                    Add-DocError "Active plan review is overdue (下次复核 $nextReviewValue): $relativePath"
                }
            } elseif ($nextIsValid -and $status -eq 'draft') {
                $nextDate = [datetime]::ParseExact(
                    $nextReviewValue,
                    'yyyy-MM-dd',
                    [Globalization.CultureInfo]::InvariantCulture
                )
                if ($nextDate -lt $today) {
                    Add-DocWarning "Draft plan review date has passed (下次复核 $nextReviewValue): $relativePath"
                }
            }

            if ([string]::IsNullOrWhiteSpace($replacementValue) -or $replacementValue -match '[<>]' -or $replacementValue -in @('待填写', '待确认', 'TBD', 'TODO')) {
                Add-DocError "Plan is missing 取代 / 被取代 metadata (use 无 when not applicable): $relativePath"
            }

            $script:checkPlans.Add([pscustomobject][ordered]@{
                path = $relativePath
                status = $status
                owner = $ownerValue
                lastReview = $lastReviewValue
                nextReview = $nextReviewValue
                supersededBy = $replacementValue
                valid = ($script:checkErrors.Count -eq $planErrorCountBefore)
            }) | Out-Null
            if ($status -in @('superseded', 'expired')) {
                $stalePlanPaths.Add($filePath) | Out-Null
            }
        }

        if ($relativePath -notmatch '(?i)^docs/workflow/' -and -not (Test-IsHistoricalDoc -RelativePath $relativePath)) {
            $localHits = New-Object 'System.Collections.Generic.List[string]'
            $rawLines = $text -split "\r?\n"
            for ($index = 0; $index -lt $rawLines.Count; $index++) {
                $line = $rawLines[$index]
                $absoluteMatches = [regex]::Matches($line, '(?<![A-Za-z0-9])[A-Za-z]:[\\/](?![/\\])\S+')
                foreach ($absoluteMatch in $absoluteMatches) {
                    if (Test-DocLocalPathAllowed -RelativePath $relativePath -CandidatePath $absoluteMatch.Value -Allowlist $localPathAllowlist) { continue }
                    $localHits.Add("line $($index + 1): $($absoluteMatch.Value)") | Out-Null
                }
                $uncMatches = [regex]::Matches($line, '\\\\[A-Za-z0-9_.-]+\\[^\s`"<>|)]+')
                foreach ($uncMatch in $uncMatches) {
                    if (Test-DocLocalPathAllowed -RelativePath $relativePath -CandidatePath $uncMatch.Value -Allowlist $localPathAllowlist) { continue }
                    $localHits.Add("line $($index + 1): $($uncMatch.Value)") | Out-Null
                }
                $posixMatches = [regex]::Matches($line, '(?i)(?<![A-Za-z0-9])/(?:(?:home|Users)/[^/\s]+|root)/[^\s`"<>|)]+')
                foreach ($posixMatch in $posixMatches) {
                    if (Test-DocLocalPathAllowed -RelativePath $relativePath -CandidatePath $posixMatch.Value -Allowlist $localPathAllowlist) { continue }
                    $localHits.Add("line $($index + 1): $($posixMatch.Value)") | Out-Null
                }
                $localRefMatches = [regex]::Matches($line, '(?i)(?<![A-Za-z0-9_])\.local[\\/](?<tail>[^\s`"<>|)]+)')
                foreach ($localRef in $localRefMatches) {
                    $tail = $localRef.Groups['tail'].Value.TrimEnd('.', ',', ';', ':', ')').Replace('\', '/')
                    if (('.local/' + $tail).Equals($script:handoffRelative, [StringComparison]::OrdinalIgnoreCase)) { continue }
                    if (Test-DocLocalPathAllowed -RelativePath $relativePath -CandidatePath $localRef.Value -Allowlist $localPathAllowlist) { continue }
                    $localHits.Add("line $($index + 1): $($localRef.Value)") | Out-Null
                }
            }
            if ($localHits.Count -gt 0) {
                $sample = @($localHits | Select-Object -First 3 | ForEach-Object { Get-ShortText -Text $_ -MaxLength 100 }) -join ' | '
                Add-DocError "Docs contain machine-local paths or concrete .local evidence in $relativePath ($($localHits.Count) hit(s)): $sample. Move stable evidence to CI / Release / repository files."
            }
        }

        if ($relativePath -notmatch '/') {
            $isAllowedRootDoc = $relativePath -match '(?i)^(?:readme|contributing|agents|changelog|security|support|code_of_conduct|license|notice|roadmap|claude|gemini)(?:\.[a-z0-9-]+)?\.md$'
            if (-not $isAllowedRootDoc) {
                Add-DocError "Root-level Markdown is limited to entry documents (README, CONTRIBUTING, AGENTS, CHANGELOG, SECURITY, SUPPORT, LICENSE, NOTICE, CODE_OF_CONDUCT, ROADMAP, CLAUDE/GEMINI); move project docs under docs/: $relativePath"
            }
        }

        $checkStaleReferences = (
            $relativePath -notmatch '(?i)^docs/(?:plans|history|releases)/' -and
            $relativePath -notmatch '(?i)^(?:docs/)?CHANGELOG\.md$'
        )
        $proseLines = @(Get-ProseLines -Text $text)
        foreach ($proseLine in $proseLines) {
            $linkMatches = [regex]::Matches($proseLine.Text, '!?\[[^\]]*\]\((?<target>(?:[^()]|\([^()]*\))*)\)')
            foreach ($linkMatch in $linkMatches) {
                $rawTarget = $linkMatch.Groups['target'].Value.Trim()
                Test-DocLinkTarget -DocumentPath $filePath -Root $projectDir -RelativePath $relativePath -LineNumber $proseLine.Number -RawTarget $rawTarget -CheckStaleReferences $checkStaleReferences -StalePlanPaths $stalePlanPaths
            }
            $definitionMatch = [regex]::Match($proseLine.Text, '^\s{0,3}\[(?!\^)(?<label>[^\]]+)\]:\s*(?<target><[^>]*>|\S+)(?:\s+.*)?$')
            if ($definitionMatch.Success) {
                $definitionTarget = $definitionMatch.Groups['target'].Value.Trim()
                Test-DocLinkTarget -DocumentPath $filePath -Root $projectDir -RelativePath $relativePath -LineNumber $proseLine.Number -RawTarget $definitionTarget -CheckStaleReferences $checkStaleReferences -StalePlanPaths $stalePlanPaths
            }
        }
    }

    $githubPrTemplate = Resolve-ProjectChild -Root $projectDir -RelativePath '.github/PULL_REQUEST_TEMPLATE.md'
    $docsPrTemplate = Resolve-ProjectChild -Root $projectDir -RelativePath 'docs/workflow/templates/PULL_REQUEST_TEMPLATE.md'
    if ((Test-Path -LiteralPath $githubPrTemplate -PathType Leaf) -and (Test-Path -LiteralPath $docsPrTemplate -PathType Leaf)) {
        $prReparse = (
            (Test-ChildPathHasReparsePoint -Root $projectDir -FullPath $githubPrTemplate) -or
            (Test-ChildPathHasReparsePoint -Root $projectDir -FullPath $docsPrTemplate)
        )
        if ($prReparse) {
            Add-DocError 'Refusing to read PR templates through a symlink or junction below the project root.'
        } else {
            $githubPrText = [IO.File]::ReadAllText($githubPrTemplate, [Text.Encoding]::UTF8)
            $docsPrText = [IO.File]::ReadAllText($docsPrTemplate, [Text.Encoding]::UTF8)
            if ($docsPrText.Trim() -eq $githubPrText.Trim() -or
                -not $docsPrText.Contains('.github/PULL_REQUEST_TEMPLATE.md') -or
                $docsPrText -match '(?m)^##\s+') {
                Add-DocError 'Duplicate PR template content: docs/workflow/templates/PULL_REQUEST_TEMPLATE.md must be a pointer to .github/PULL_REQUEST_TEMPLATE.md without a second template body.'
            }
        }
    }
} catch {
    Add-DocError $_.Exception.Message
}

$resultObject = [pscustomobject][ordered]@{
    projectRoot = $script:projectDir
    checkedMarkdown = $script:checkedMarkdown
    checkedLinks = $script:checkedLinks
    plans = $script:checkPlans.ToArray()
    errors = $script:checkErrors.ToArray()
    warnings = $script:checkWarnings.ToArray()
}

if ($Json) {
    $resultObject | ConvertTo-Json -Depth 6
} else {
    Write-Output '=== Document check ==='
    if ($script:projectDir) { Write-Output "Project: $($script:projectDir)" }
    Write-Output "Markdown files: $($script:checkedMarkdown); local links checked: $($script:checkedLinks); plans: $($script:checkPlans.Count)"
    foreach ($warning in $script:checkWarnings) { Write-Output "WARN: $warning" }
    foreach ($errorMessage in $script:checkErrors) { Write-Output "ERROR: $errorMessage" }
    if ($script:checkErrors.Count -eq 0) {
        Write-Output "RESULT: PASS (warnings=$($script:checkWarnings.Count))"
    } else {
        Write-Output "RESULT: FAIL (errors=$($script:checkErrors.Count), warnings=$($script:checkWarnings.Count))"
    }
}

if ($script:checkErrors.Count -eq 0) { exit 0 } else { exit 1 }

#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$ProjectRoot = (Get-Location).Path
)

$ErrorActionPreference = 'Stop'

$separatorChars = [char[]]@('\', '/')

function Add-CheckError {
    param([string]$Message)
    $script:errors.Add($Message) | Out-Null
}

function Add-CheckWarning {
    param([string]$Message)
    $script:warnings.Add($Message) | Out-Null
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
        throw "Absolute path is not allowed in the manifest: $RelativePath"
    }
    $native = $RelativePath.Replace('/', [IO.Path]::DirectorySeparatorChar)
    $full = [IO.Path]::GetFullPath((Join-Path $Root $native))
    $rootPrefix = $Root.TrimEnd($separatorChars) + [IO.Path]::DirectorySeparatorChar
    if (-not $full.StartsWith($rootPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Path leaves the project root: $RelativePath"
    }
    return $full
}

$errors = New-Object 'System.Collections.Generic.List[string]'
$warnings = New-Object 'System.Collections.Generic.List[string]'
$script:errors = $errors
$script:warnings = $warnings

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

    $requiredProjectFiles = @(
        'README.md',
        'CONTRIBUTING.md',
        'docs/STATUS.md',
        'docs/INTERACTION_SPEC.md',
        'AGENTS.md',
        'docs/workflow/ADOPTION.md',
        '.github/PULL_REQUEST_TEMPLATE.md'
    )

    $requiredManagedFiles = @(
        'docs/workflow/README.md',
        'docs/workflow/HUMAN_GUIDE.md',
        'docs/workflow/FLOWCHART.md',
        'docs/workflow/ENGINEERING_WORKFLOW.md',
        'docs/workflow/AI_HANDOFF_PROTOCOL.md',
        'docs/workflow/RUNBOOK.md',
        'docs/workflow/assets/workflow-overview.svg',
        'docs/workflow/assets/workflow-overview.png',
        'docs/workflow/templates/AGENTS_WORKFLOW_SNIPPET.md',
        'docs/workflow/templates/PULL_REQUEST_TEMPLATE.md',
        'docs/workflow/templates/HANDOFF_TEMPLATE.md',
        'docs/workflow/templates/RELEASE_CHECKLIST_TEMPLATE.md',
        'docs/workflow/templates/PROJECT_WORKFLOW_ADOPTION_TEMPLATE.md',
        'docs/workflow/templates/NEW_PROJECT_AI_PROMPT.md',
        'docs/workflow/templates/TECH_PLAN_TEMPLATE.md',
        '.github/workflows/workflow-check.yml',
        'scripts/workflow/check-workflow.ps1',
        'scripts/workflow/check-docs.ps1',
        'scripts/workflow/context.ps1'
    )

    foreach ($relativePath in $requiredProjectFiles) {
        $full = Resolve-ProjectChild -Root $projectDir -RelativePath $relativePath
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
            Add-CheckError "Missing required file: $relativePath"
        }
    }

    $agentsPath = Resolve-ProjectChild -Root $projectDir -RelativePath 'AGENTS.md'
    if (Test-Path -LiteralPath $agentsPath -PathType Leaf) {
        $agentsText = [IO.File]::ReadAllText($agentsPath, [Text.Encoding]::UTF8)
        $startMarker = '<!-- workflow-kit:start -->'
        $endMarker = '<!-- workflow-kit:end -->'
        $startCount = ([regex]::Matches($agentsText, [regex]::Escape($startMarker))).Count
        $endCount = ([regex]::Matches($agentsText, [regex]::Escape($endMarker))).Count
        if ($startCount -ne 1 -or $endCount -ne 1) {
            Add-CheckError 'AGENTS.md must contain exactly one workflow-kit start marker and one end marker.'
        } else {
            $startIndex = $agentsText.IndexOf($startMarker, [StringComparison]::Ordinal)
            $endIndex = $agentsText.IndexOf($endMarker, [StringComparison]::Ordinal)
            if ($startIndex -lt 0 -or $endIndex -lt 0 -or $startIndex -ge $endIndex) {
                Add-CheckError 'AGENTS.md workflow-kit markers are out of order.'
            }
        }
    }

    $adoptionPath = Resolve-ProjectChild -Root $projectDir -RelativePath 'docs/workflow/ADOPTION.md'
    $adoptionText = $null
    if (Test-Path -LiteralPath $adoptionPath -PathType Leaf) {
        $adoptionText = [IO.File]::ReadAllText($adoptionPath, [Text.Encoding]::UTF8)
        if ($adoptionText.IndexOf('<!-- workflow-kit-adoption:start -->', [StringComparison]::Ordinal) -lt 0) {
            Add-CheckError 'docs/workflow/ADOPTION.md is missing the workflow-kit adoption marker.'
        }
    }

    $placeholderFiles = @('docs/workflow/ADOPTION.md', 'README.md', 'CONTRIBUTING.md', 'docs/STATUS.md')
    foreach ($relativePath in $placeholderFiles) {
        $full = Resolve-ProjectChild -Root $projectDir -RelativePath $relativePath
        if (Test-Path -LiteralPath $full -PathType Leaf) {
            $text = [IO.File]::ReadAllText($full, [Text.Encoding]::UTF8)
            if ([regex]::IsMatch($text, '\{\{[A-Z0-9_]+\}\}')) {
                Add-CheckWarning "Unreplaced workflow-kit placeholder remains in $relativePath"
            }
        }
    }

    $gitIgnorePath = Resolve-ProjectChild -Root $projectDir -RelativePath '.gitignore'
    if (Test-Path -LiteralPath $gitIgnorePath -PathType Leaf) {
        $ignoreText = [IO.File]::ReadAllText($gitIgnorePath, [Text.Encoding]::UTF8)
        if ($ignoreText -notmatch '(?m)^\s*\.local/?\s*$') {
            Add-CheckWarning '.gitignore does not contain a .local/ entry; the local handoff directory may show up as untracked.'
        }
    }

    $workflowDir = Resolve-ProjectChild -Root $projectDir -RelativePath '.github/workflows'
    if (Test-Path -LiteralPath $workflowDir -PathType Container) {
        $workflowFiles = @(Get-ChildItem -LiteralPath $workflowDir -File -Recurse -ErrorAction SilentlyContinue | Where-Object {
            $_.Extension -in @('.yml', '.yaml')
        })
        foreach ($workflowFile in $workflowFiles) {
            $workflowText = [IO.File]::ReadAllText($workflowFile.FullName, [Text.Encoding]::UTF8)
            if ($workflowText -match '(?m)^\s*shell:\s*powershell\s*$') {
                Add-CheckError "GitHub workflow uses Windows PowerShell 5.1 shell; use pwsh (PowerShell 7): $($workflowFile.Name)"
            }
            if ($workflowText -match '(?i)\bpowershell\.exe\b') {
                Add-CheckError "GitHub workflow calls powershell.exe; use pwsh (PowerShell 7): $($workflowFile.Name)"
            }
        }
    }

    $manifestPath = Resolve-ProjectChild -Root $projectDir -RelativePath '.workflow-kit/MANIFEST.json'
    $versionPath = Resolve-ProjectChild -Root $projectDir -RelativePath '.workflow-kit/VERSION'
    $manifest = $null
    $kitVersion = $null
    $verifiedManagedFiles = 0

    if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
        Add-CheckError 'Missing required file: .workflow-kit/MANIFEST.json'
    } else {
        try {
            $manifestText = [IO.File]::ReadAllText($manifestPath, [Text.Encoding]::UTF8)
            $manifest = $manifestText | ConvertFrom-Json
        } catch {
            Add-CheckError "Cannot parse .workflow-kit/MANIFEST.json: $($_.Exception.Message)"
        }
    }

    if (Test-Path -LiteralPath $versionPath -PathType Leaf) {
        $kitVersion = ([IO.File]::ReadAllText($versionPath, [Text.Encoding]::UTF8)).Trim()
        if ($kitVersion -notmatch '^\d+\.\d+\.\d+([-.][0-9A-Za-z.-]+)?$') {
            Add-CheckError "Invalid .workflow-kit/VERSION value: $kitVersion"
        }
    } else {
        Add-CheckError 'Missing required file: .workflow-kit/VERSION'
    }

    if ($null -ne $manifest) {
        $manifestVersion = [string]$manifest.kitVersion
        if ([string]::IsNullOrWhiteSpace($manifestVersion)) {
            Add-CheckError 'MANIFEST.json has no kitVersion.'
        } elseif ($kitVersion -and ($manifestVersion -ne $kitVersion)) {
            Add-CheckError "Kit version mismatch: VERSION=$kitVersion MANIFEST=$manifestVersion"
        }
        if ([string]::IsNullOrWhiteSpace([string]$manifest.profile)) {
            Add-CheckError 'MANIFEST.json has no profile.'
        }
        if ([string]::IsNullOrWhiteSpace([string]$manifest.standardVersion)) {
            Add-CheckError 'MANIFEST.json has no standardVersion.'
        }

        $managedEntries = @($manifest.managedFiles)
        if ($managedEntries.Count -eq 0) {
            Add-CheckError 'MANIFEST.json has no managedFiles entries.'
        }

        $managedSet = @{}
        foreach ($entry in $managedEntries) {
            if ($null -eq $entry) { continue }
            $relativePath = [string]$entry.path
            $expectedHash = [string]$entry.sha256
            if ([string]::IsNullOrWhiteSpace($relativePath)) {
                Add-CheckError 'MANIFEST.json contains a managed file with an empty path.'
                continue
            }
            if ([string]::IsNullOrWhiteSpace($expectedHash)) {
                Add-CheckError "MANIFEST.json has no sha256 for $relativePath"
                continue
            }
            $managedSet[$relativePath] = $true
            try {
                $full = Resolve-ProjectChild -Root $projectDir -RelativePath $relativePath
            } catch {
                Add-CheckError $_.Exception.Message
                continue
            }
            if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
                Add-CheckError "Managed file is missing: $relativePath"
                continue
            }
            $actualHash = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($actualHash -ne $expectedHash.ToLowerInvariant()) {
                Add-CheckError "Managed file hash mismatch: $relativePath"
            } else {
                $verifiedManagedFiles++
            }
        }

        foreach ($relativePath in $requiredManagedFiles) {
            if (-not $managedSet.ContainsKey($relativePath)) {
                Add-CheckError "MANIFEST.json does not track required kit file: $relativePath"
            }
        }

        if ($adoptionText) {
            $versionMatch = [regex]::Match($adoptionText, '<!--\s*workflow-kit-version:\s*([^\s]+)\s*-->')
            if (-not $versionMatch.Success) {
                Add-CheckWarning 'Adoption record has no workflow-kit version marker.'
            } elseif ($versionMatch.Groups[1].Value -ne $manifestVersion) {
                Add-CheckWarning "Adoption record kit version ($($versionMatch.Groups[1].Value)) differs from installed version ($manifestVersion). Update ADOPTION.md after an upgrade."
            }
        }
    }

    $documentCheckPath = Resolve-ProjectChild -Root $projectDir -RelativePath 'scripts/workflow/check-docs.ps1'
    if (Test-Path -LiteralPath $documentCheckPath -PathType Leaf) {
        try {
            $shellExe = (Get-Process -Id $PID).Path
            $documentOutput = @(& $shellExe -NoProfile -File $documentCheckPath -ProjectRoot $projectDir -Json 2>&1)
            $documentExitCode = $LASTEXITCODE
            $documentText = (@($documentOutput | ForEach-Object { [string]$_ }) -join "`n")
            $documentResult = $null
            try {
                $documentResult = $documentText | ConvertFrom-Json
            } catch {
                Add-CheckError "Document check did not return valid JSON: $($_.Exception.Message)"
            }
            if ($null -ne $documentResult) {
                foreach ($documentError in @($documentResult.errors | Where-Object { $null -ne $_ })) {
                    Add-CheckError ([string]$documentError)
                }
                foreach ($documentWarning in @($documentResult.warnings | Where-Object { $null -ne $_ })) {
                    Add-CheckWarning ([string]$documentWarning)
                }
                $documentErrorCount = 0
                if ($null -ne $documentResult.errors) {
                    $documentErrorCount = @($documentResult.errors).Count
                }
                if ($documentExitCode -ne 0 -and $documentErrorCount -eq 0) {
                    Add-CheckError "Document check failed with exit code $documentExitCode but reported no errors."
                }
            }
        } catch {
            Add-CheckError "Document check could not run: $($_.Exception.Message)"
        }
    } else {
        Add-CheckError 'Cannot run document check; scripts/workflow/check-docs.ps1 is missing.'
    }

    Write-Output '=== Workflow check ==='
    Write-Output "Project: $projectDir"
    if ($kitVersion) { Write-Output "Kit version: $kitVersion" }
    Write-Output "Verified managed files: $verifiedManagedFiles"
    foreach ($warning in $warnings) { Write-Output "WARN: $warning" }
    foreach ($errorText in $errors) { Write-Output "ERROR: $errorText" }
    if ($errors.Count -eq 0) {
        Write-Output "RESULT: PASS (warnings=$($warnings.Count))"
        exit 0
    } else {
        Write-Output "RESULT: FAIL (errors=$($errors.Count), warnings=$($warnings.Count))"
        exit 1
    }
} catch {
    Write-Output "ERROR: $($_.Exception.Message)"
    Write-Output 'RESULT: FAIL'
    exit 1
}

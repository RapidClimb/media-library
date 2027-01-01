<#
.SYNOPSIS
Prints a read-only handoff snapshot for the next person or AI.

.DESCRIPTION
Collects the facts a new session needs before changing files: branch, HEAD,
upstream and working-tree state, nearby tags and commits, installed workflow-kit
metadata, the handoff summary, active plans, and the results of the workflow and
document checks. It also prints the reading order and standard commands.

The script only reads Git metadata, project files and local check results. Git
is called with --no-optional-locks so reading status cannot refresh .git/index.
It does not edit files, fetch from the network, run builds, or start project
tasks.
A snapshot never replaces reading the rules, current plans, CI / Release state,
or the actual command output.

.PARAMETER ProjectRoot
Project directory to inspect. A relative path is resolved from the current
directory. Defaults to the current directory.

.EXAMPLE
pwsh -NoProfile -File .\scripts\workflow\context.ps1 -ProjectRoot .
#>
#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$ProjectRoot = (Get-Location).Path
)

$ErrorActionPreference = 'Stop'
$separatorChars = [char[]]@('\', '/')
$script:lastGitExitCode = $null

function Resolve-ProjectChild {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$RelativePath
    )
    if ([string]::IsNullOrWhiteSpace($RelativePath)) { throw 'Relative path is empty.' }
    if ([IO.Path]::IsPathRooted($RelativePath)) { throw "Absolute path is not allowed here: $RelativePath" }
    $native = $RelativePath.Replace('/', [IO.Path]::DirectorySeparatorChar)
    $full = [IO.Path]::GetFullPath((Join-Path $Root $native))
    $prefix = $Root.TrimEnd($separatorChars) + [IO.Path]::DirectorySeparatorChar
    if (-not $full.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Path leaves the project root: $RelativePath"
    }
    return $full
}

function Invoke-GitRead {
    param([Parameter(Mandatory = $true)][string[]]$Arguments)
    try {
        $output = & git --no-optional-locks -C $script:projectDir @Arguments 2>$null
        $script:lastGitExitCode = $LASTEXITCODE
        if ($LASTEXITCODE -ne 0) { return $null }
        return $output
    } catch {
        $script:lastGitExitCode = -1
        return $null
    }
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

function Get-FirstLine {
    param($Value)
    if ($null -eq $Value) { return $null }
    $first = @($Value | Select-Object -First 1)
    if ($first.Count -eq 0) { return $null }
    return [string]$first[0]
}

try {
    if ([string]::IsNullOrWhiteSpace($ProjectRoot)) { throw 'ProjectRoot is empty.' }
    $projectInput = $ProjectRoot
    if (-not [IO.Path]::IsPathRooted($projectInput)) {
        $projectInput = Join-Path (Get-Location).Path $projectInput
    }
    $script:projectDir = [IO.Path]::GetFullPath($projectInput).TrimEnd($separatorChars)
    if (-not (Test-Path -LiteralPath $script:projectDir -PathType Container)) {
        throw "ProjectRoot is not an existing directory: $($script:projectDir)"
    }
    $snapshotIncomplete = $false

    $isGitRepository = $false
    $gitAvailable = $null -ne (Get-Command git -ErrorAction SilentlyContinue)
    if ($gitAvailable) {
        $insideValue = Get-FirstLine (Invoke-GitRead @('rev-parse', '--is-inside-work-tree'))
        $isGitRepository = ($insideValue -eq 'true')
    }

    $branch = $null
    $headFull = $null
    $headShort = $null
    $upstream = $null
    $ahead = $null
    $behind = $null
    $statusEntries = @()
    $localTags = @()
    $latestTags = @()
    $recentCommits = @()
    $statusReadFailed = $false
    $statusFailureCode = $null
    if ($isGitRepository) {
        $branch = Get-FirstLine (Invoke-GitRead @('rev-parse', '--abbrev-ref', 'HEAD'))
        $headFull = Get-FirstLine (Invoke-GitRead @('rev-parse', 'HEAD'))
        $headShort = Get-FirstLine (Invoke-GitRead @('rev-parse', '--short', 'HEAD'))
        $upstream = Get-FirstLine (Invoke-GitRead @('rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}'))
        if ($upstream) {
            $counts = Get-FirstLine (Invoke-GitRead @('rev-list', '--left-right', '--count', 'HEAD...@{u}'))
            if ($counts) {
                $parts = $counts -split '\s+'
                if ($parts.Count -ge 2) {
                    $ahead = [int]$parts[0]
                    $behind = [int]$parts[1]
                }
            }
        }
        $statusLines = @(Invoke-GitRead @('status', '--porcelain=v1', '--branch', '--untracked-files=normal'))
        if ($script:lastGitExitCode -ne 0) {
            $statusReadFailed = $true
            $statusFailureCode = $script:lastGitExitCode
            $snapshotIncomplete = $true
        } else {
            $statusEntries = @($statusLines | Where-Object { $_ -and -not ([string]$_).StartsWith('## ') } | ForEach-Object { [string]$_ })
        }
        $localTags = @(Invoke-GitRead @('tag', '--points-at', 'HEAD', '--sort=-creatordate'))
        $latestTags = @(Invoke-GitRead @('for-each-ref', '--sort=-creatordate', '--count', '5', '--format=%(refname:short)', 'refs/tags'))
        $recentCommits = @(Invoke-GitRead @('log', '-n', '5', '--date=short', '--pretty=format:%h%x09%ad%x09%s'))
    }

    $manifestPath = Resolve-ProjectChild -Root $script:projectDir -RelativePath '.workflow-kit/MANIFEST.json'
    $manifest = $null
    $manifestNote = $null
    if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
        if (Test-ChildPathHasReparsePoint -Root $script:projectDir -FullPath $manifestPath) {
            $manifestNote = 'MANIFEST.json 经由符号链接 / 联接指向项目内的重解析点，拒绝读取'
            $snapshotIncomplete = $true
        } else {
            try {
                $manifest = [IO.File]::ReadAllText($manifestPath, [Text.Encoding]::UTF8) | ConvertFrom-Json
            } catch {
                $manifestNote = "MANIFEST.json 无法解析：$($_.Exception.Message)"
            }
        }
    } else {
        $manifestNote = '未找到 .workflow-kit/MANIFEST.json（项目可能尚未接入 workflow-kit）'
    }

    $handoffRelative = '.local/handoff/CURRENT.md'
    if ($null -ne $manifest -and -not [string]::IsNullOrWhiteSpace([string]$manifest.handoffPath)) {
        $candidateHandoff = ([string]$manifest.handoffPath).Replace('\', '/')
        try {
            $null = Resolve-ProjectChild -Root $script:projectDir -RelativePath $candidateHandoff
            $handoffRelative = $candidateHandoff
        } catch {
            $manifestNote = "MANIFEST.json handoffPath 非法，使用默认交接路径：$candidateHandoff"
        }
    }
    $handoffPath = Resolve-ProjectChild -Root $script:projectDir -RelativePath $handoffRelative
    $handoffLines = $null
    $handoffUpdate = $null
    $handoffHeadings = @()
    $handoffBlocked = $false
    if (Test-Path -LiteralPath $handoffPath -PathType Leaf) {
        if (Test-ChildPathHasReparsePoint -Root $script:projectDir -FullPath $handoffPath) {
            $handoffBlocked = $true
            $snapshotIncomplete = $true
        } else {
            $handoffText = [IO.File]::ReadAllText($handoffPath, [Text.Encoding]::UTF8)
            $normalizedHandoff = $handoffText -replace "`r`n", "`n" -replace "`r", "`n"
            if ([string]::IsNullOrEmpty($normalizedHandoff)) {
                $handoffLines = 0
            } else {
                if ($normalizedHandoff.EndsWith("`n")) {
                    $normalizedHandoff = $normalizedHandoff.Substring(0, $normalizedHandoff.Length - 1)
                }
                $handoffLines = @($normalizedHandoff -split "`n").Count
            }
            $updateMatch = [regex]::Match($handoffText, '(?m)^>\s*(?:更新时间|最近更新)\s*[：:]\s*(.+?)\s*$')
            if ($updateMatch.Success) { $handoffUpdate = $updateMatch.Groups[1].Value.Trim() }
            $handoffHeadings = @([regex]::Matches($handoffText, '(?m)^##\s+(.+?)\s*$') | ForEach-Object { $_.Groups[1].Value.Trim() } | Select-Object -First 10)
        }
    }

    $pwshExe = (Get-Process -Id $PID).Path
    $workflowCheckPath = Join-Path $PSScriptRoot 'check-workflow.ps1'
    $docsCheckPath = Join-Path $PSScriptRoot 'check-docs.ps1'
    $workflowExit = 1
    $workflowOutput = @()
    $docsExit = 1
    $docsResult = $null
    $docsOutputNote = $null
    if (Test-Path -LiteralPath $workflowCheckPath -PathType Leaf) {
        $rawWorkflowOutput = @(& $pwshExe -NoProfile -File $workflowCheckPath -ProjectRoot $script:projectDir 2>&1)
        $workflowExit = $LASTEXITCODE
        $workflowOutput = @($rawWorkflowOutput | ForEach-Object { [string]$_ })
    } else {
        $workflowOutput = @('ERROR: scripts/workflow/check-workflow.ps1 is missing.')
    }
    if (Test-Path -LiteralPath $docsCheckPath -PathType Leaf) {
        $rawDocsOutput = @(& $pwshExe -NoProfile -File $docsCheckPath -ProjectRoot $script:projectDir -Json 2>&1)
        $docsExit = $LASTEXITCODE
        try {
            $docsResult = (@($rawDocsOutput | ForEach-Object { [string]$_ }) -join "`n") | ConvertFrom-Json
        } catch {
            $docsOutputNote = "check-docs.ps1 JSON 输出无法解析：$($_.Exception.Message)"
        }
    } else {
        $docsOutputNote = 'scripts/workflow/check-docs.ps1 is missing.'
    }

    $docErrors = @()
    $docWarnings = @()
    $plans = @()
    if ($null -ne $docsResult) {
        $docErrors = @($docsResult.errors | Where-Object { $null -ne $_ } | ForEach-Object { [string]$_ })
        $docWarnings = @($docsResult.warnings | Where-Object { $null -ne $_ } | ForEach-Object { [string]$_ })
        $plans = @($docsResult.plans | Where-Object { $null -ne $_ })
    }
    $docMessages = @($docErrors) + @($docWarnings)
    $extraWorkflowMessages = @()
    foreach ($line in $workflowOutput) {
        if ($line -match '^(?:ERROR|WARN):\s+(.+)$') {
            $message = $Matches[1]
            if ($docMessages -notcontains $message) {
                $extraWorkflowMessages += $line
            }
        }
    }

    Write-Output '=== 接手上下文（只读快照） ==='
    Write-Output "时间: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')"
    Write-Output "项目: $($script:projectDir)"
    Write-Output ''
    Write-Output '--- Git 实际状态 ---'
    if (-not $gitAvailable) {
        Write-Output '未找到 git 命令：无法核对分支 / HEAD / 工作树。'
    } elseif (-not $isGitRepository) {
        Write-Output '当前目录不是 Git 工作树：无法核对分支 / HEAD / 工作树。'
    } else {
        $branchName = if ($branch) { $branch } else { '(未知)' }
        $headLabel = if ($headFull) { "$headFull ($headShort)" } else { '(未知)' }
        Write-Output "分支: $branchName"
        Write-Output "HEAD: $headLabel"
        if ($upstream) {
            $delta = if ($null -ne $ahead -and $null -ne $behind) { "ahead $ahead / behind $behind" } else { '差异数未知' }
            Write-Output "上游: $upstream ($delta)"
        } else {
            Write-Output '上游: 未配置（未验证远端状态）'
        }
        if ($statusReadFailed) {
            Write-Output "工作树: 无法读取（git status 退出码 $statusFailureCode）；不要认为工作树干净。"
        } elseif ($statusEntries.Count -eq 0) {
            Write-Output '工作树: 干净'
        } else {
            Write-Output "工作树: 有 $($statusEntries.Count) 项改动 / 未跟踪文件"
            $statusEntries | Select-Object -First 20 | ForEach-Object { Write-Output "  $_" }
            if ($statusEntries.Count -gt 20) { Write-Output "  ... 其余 $($statusEntries.Count - 20) 项省略" }
        }
        $tagAtHead = if ($localTags.Count -gt 0) { $localTags -join ', ' } else { '无' }
        $tagLatest = if ($latestTags.Count -gt 0) { $latestTags -join ', ' } else { '无' }
        Write-Output "HEAD 上的标签: $tagAtHead"
        Write-Output "最近标签: $tagLatest"
        if ($recentCommits.Count -gt 0) {
            Write-Output '近期提交:'
            $recentCommits | ForEach-Object { Write-Output "  $_" }
        }
    }

    Write-Output ''
    Write-Output '--- 工作流与交接 ---'
    if ($null -ne $manifest) {
        Write-Output "套件: $($manifest.kitVersion) | Tier $($manifest.tier) | profile $($manifest.profile)"
    } else {
        Write-Output "套件: $manifestNote"
    }
    if ($manifestNote -and $null -ne $manifest) { Write-Output "提示: $manifestNote" }
    if ($handoffBlocked) {
        Write-Output "当前交接: 拒绝读取（路径经由符号链接 / 联接重解析点）: $handoffRelative"
    } elseif (Test-Path -LiteralPath $handoffPath -PathType Leaf) {
        $updated = if ($handoffUpdate) { $handoffUpdate } else { '未注更新时间' }
        Write-Output "当前交接: $handoffRelative | 行数: $handoffLines | 更新时间: $updated"
        if ($handoffHeadings.Count -gt 0) {
            Write-Output "交接章节: $($handoffHeadings -join ' / ')"
        }
        if ($handoffUpdate -match 'YYYY-MM-DD|HH:MM|待填写|待补充') {
            Write-Output '提示: 交接仍是初始模板占位，尚未填写当前状态；不要把它当事实，先核对 Git / CI / Release。'
        }
        if ($handoffLines -gt 80) {
            Write-Output '提示: 交接超过 80 行；应归档旧内容，只保留当前有效状态（本工具只读，不会修改）。'
        }
    } else {
        Write-Output "当前交接: 未找到 $handoffRelative"
    }
    if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
        Write-Output "工作流检查: $(if ($workflowExit -eq 0) { 'PASS' } else { 'FAIL' })"
    } else {
        Write-Output "工作流检查: FAIL（manifest 缺失）"
    }
    if ($extraWorkflowMessages.Count -gt 0) {
        $extraWorkflowMessages | Select-Object -First 10 | ForEach-Object { Write-Output "  $_" }
        if ($extraWorkflowMessages.Count -gt 10) { Write-Output "  ... 其余 $($extraWorkflowMessages.Count - 10) 条省略" }
    }
    if ($null -ne $docsResult) {
        Write-Output "文档检查: $(if ($docsExit -eq 0) { 'PASS' } else { 'FAIL' }) (errors=$($docErrors.Count), warnings=$($docWarnings.Count))"
    } else {
        Write-Output "文档检查: FAIL（$docsOutputNote）"
    }
    $docIssues = @($docErrors | ForEach-Object { "ERROR: $_" }) + @($docWarnings | ForEach-Object { "WARN: $_" })
    if ($docIssues.Count -gt 0) {
        $docIssues | Select-Object -First 12 | ForEach-Object { Write-Output "  $_" }
        if ($docIssues.Count -gt 12) { Write-Output "  ... 其余 $($docIssues.Count - 12) 条省略；运行 check-docs.ps1 查看全部" }
    }

    Write-Output ''
    Write-Output '--- 方案 ---'
    $activePlans = @($plans | Where-Object {
        [string]$_.status -in @('accepted', 'in-progress') -and $_.valid -eq $true
    })
    $invalidActivePlans = @($plans | Where-Object {
        [string]$_.status -in @('accepted', 'in-progress') -and $_.valid -ne $true
    })
    if ($activePlans.Count -gt 0) {
        Write-Output '可作为实现依据（accepted / in-progress 且检查通过）:'
        foreach ($plan in $activePlans) {
            Write-Output "  - $($plan.path) | $($plan.status) | 下次复核 $($plan.nextReview) | 负责人 $($plan.owner)"
        }
    } else {
        Write-Output '当前没有通过检查的 accepted / in-progress 方案。新项目或大改动先按 TECH_PLAN_TEMPLATE 写方案并取得 Owner 接受。'
    }
    if ($invalidActivePlans.Count -gt 0) {
        Write-Output "注意: $($invalidActivePlans.Count) 个 accepted / in-progress 方案未通过元数据或复核检查，未列入可用方案（见上方文档检查错误）。"
    }
    if ($plans.Count -gt 0) {
        $statusSummary = @($plans | Group-Object status | Sort-Object Name | ForEach-Object { "$($_.Name)=$($_.Count)" }) -join ', '
        Write-Output "全部方案: $($plans.Count)（$statusSummary）"
    } elseif (-not (Test-Path -LiteralPath (Join-Path $script:projectDir 'docs\plans') -PathType Container)) {
        Write-Output 'docs/plans 目录尚未建立（小项目可按需建立）。'
    } else {
        Write-Output 'docs/plans 中没有方案记录。'
    }

    Write-Output ''
    Write-Output '--- 接手先做 ---'
    Write-Output '先读: AGENTS.md → docs/workflow/README.md → docs/workflow/ADOPTION.md → docs/STATUS.md → CONTRIBUTING.md → 当前交接。'
    Write-Output '按任务再读: docs/plans/ 中有效方案、docs/INTERACTION_SPEC.md（UI 任务）、共享工具 / tokens / 组件说明。'
    Write-Output '核对: 上面的 Git 状态；与任务相关的 CI / PR / Release（仅本地信息不能证明远端通过）。'
    Write-Output '标准命令:'
    Write-Output '  pwsh -NoProfile -File .\scripts\workflow\context.ps1 -ProjectRoot .'
    Write-Output '  pwsh -NoProfile -File .\scripts\workflow\check-workflow.ps1 -ProjectRoot .'
    Write-Output '  pwsh -NoProfile -File .\scripts\workflow\check-docs.ps1 -ProjectRoot .'
    Write-Output '项目自己的局部 / 完成级重型 / 发布级验证命令见 docs/workflow/ADOPTION.md 与 CONTRIBUTING.md。'
    Write-Output '向 Owner 说明范围、验收标准、不做什么和需要授权的动作；未获授权不 push / tag / 发布。'

    if ((Test-Path -LiteralPath $workflowCheckPath -PathType Leaf) -and
        (Test-Path -LiteralPath $docsCheckPath -PathType Leaf) -and
        $null -ne $docsResult -and
        $workflowExit -eq 0 -and
        $docsExit -eq 0 -and
        -not $snapshotIncomplete) {
        exit 0
    }
    exit 1
} catch {
    Write-Output '=== 接手上下文（只读快照） ==='
    Write-Output "ERROR: $($_.Exception.Message)"
    exit 1
}

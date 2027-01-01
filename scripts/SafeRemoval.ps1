<#
.SYNOPSIS
Safety guard for recursive deletion in project maintenance scripts.

.DESCRIPTION
Every recursive Remove-Item in project PowerShell scripts must go through
Remove-SafeTree (or at least Resolve-SafeRemovalTarget) with an explicit,
hard-coded managed root such as <project>\.local or <project>\dist.

The guard rejects:
- empty/relative paths, UNC/device paths, and drive roots;
- the managed root itself and anything outside it;
- the user profile, Desktop, Documents, AppData and other protected roots,
  even if a caller mistakenly passes one of them as -AllowedRoot;
- an existing junction/symlink/reparse point on the path between the managed
  root and the target.

Use -WhatIf on Remove-SafeTree for a non-destructive preflight. This file is
dot-sourced by the maintenance scripts; it intentionally does not use $HOME
or $home for any cleanup target.
#>

#requires -Version 7.0
Set-StrictMode -Version Latest

function ConvertTo-NormalizedLocalPath {
    param(
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Path,
        [Parameter(Mandatory = $true)][string]$ParameterName
    )
    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw "$ParameterName must not be empty."
    }
    if (-not [IO.Path]::IsPathRooted($Path)) {
        throw "$ParameterName must be an absolute path: $Path"
    }
    $full = [IO.Path]::GetFullPath($Path)
    if ($full -notmatch '^[A-Za-z]:\\') {
        throw "$ParameterName must be a local drive path (no UNC/device syntax): $Path"
    }
    $root = [IO.Path]::GetPathRoot($full)
    if ($full.Length -gt $root.Length) {
        $full = $full.TrimEnd([char[]]@('\', '/'))
    }
    return $full
}

function Get-ProtectedFileSystemRoots {
    $roots = New-Object System.Collections.Generic.List[string]
    foreach ($kind in @('UserProfile', 'Desktop', 'MyDocuments', 'LocalApplicationData', 'ApplicationData', 'CommonApplicationData')) {
        $value = [Environment]::GetFolderPath($kind)
        if (-not [string]::IsNullOrWhiteSpace($value)) {
            $roots.Add((ConvertTo-NormalizedLocalPath -Path $value -ParameterName 'ProtectedFolder'))
        }
    }
    foreach ($name in @('USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'ProgramData', 'SystemRoot', 'windir', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramW6432')) {
        $value = [Environment]::GetEnvironmentVariable($name)
        if (-not [string]::IsNullOrWhiteSpace($value) -and $value -match '^[A-Za-z]:\\') {
            $roots.Add((ConvertTo-NormalizedLocalPath -Path $value -ParameterName $name))
        }
    }
    return @($roots | Sort-Object -Unique)
}

function Resolve-SafeRemovalTarget {
    <#
    .SYNOPSIS
    Validates and returns an absolute recursive-deletion target.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Path,
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$AllowedRoot
    )

    $target = ConvertTo-NormalizedLocalPath -Path $Path -ParameterName 'Path'
    $root = ConvertTo-NormalizedLocalPath -Path $AllowedRoot -ParameterName 'AllowedRoot'
    $driveRoot = [IO.Path]::GetPathRoot($root)
    if ($root.Equals($driveRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to use a drive root as the managed deletion root: $root"
    }

    $protected = @(Get-ProtectedFileSystemRoots)
    $rootPrefix = $root.TrimEnd('\') + '\'
    foreach ($item in $protected) {
        if ($item.Equals($root, [StringComparison]::OrdinalIgnoreCase) -or
            $item.StartsWith($rootPrefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Refusing to use a protected user/system location as the managed deletion root: $root (contains or equals $item)"
        }
    }
    if ($target.Equals($root, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to recursively delete the managed root itself: $target"
    }
    if (-not $target.StartsWith($rootPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to delete outside the allowed root '$root': $target"
    }

    # Check the managed root and every existing component below it. A junction or
    # symlink could otherwise make a path that textually looks inside the root
    # resolve somewhere else entirely.
    $rootItem = Get-Item -Force -LiteralPath $root -ErrorAction SilentlyContinue
    if ($null -ne $rootItem) {
        if (($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Refusing to delete through a reparse-point managed root: $root"
        }
    }
    $relative = $target.Substring($rootPrefix.Length)
    $current = $root
    foreach ($segment in $relative.Split('\')) {
        if ([string]::IsNullOrEmpty($segment)) { continue }
        $current = [IO.Path]::Combine($current, $segment)
        $item = Get-Item -Force -LiteralPath $current -ErrorAction SilentlyContinue
        if ($null -eq $item) { break }
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Refusing to delete through a junction/symlink/reparse point: $current"
        }
    }
    return $target
}

function Remove-SafeTree {
    <#
    .SYNOPSIS
    Recursively removes one validated tree strictly below an explicit managed root.

    .DESCRIPTION
    This is the only approved recursive deletion helper for project maintenance
    scripts. -WhatIf prints what would be removed without deleting anything.
    #>
    [CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'Medium')]
    param(
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Path,
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$AllowedRoot
    )
    $safeTarget = Resolve-SafeRemovalTarget -Path $Path -AllowedRoot $AllowedRoot
    if (-not (Test-Path -LiteralPath $safeTarget)) { return }
    if ($PSCmdlet.ShouldProcess($safeTarget, 'Remove tree recursively (forced; restricted to managed root)')) {
        Remove-Item -LiteralPath $safeTarget -Recurse -Force -ErrorAction Stop
    }
}

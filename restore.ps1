param(
    [switch]$DryRun,
    [switch]$SkipAkiInstall
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = $PSScriptRoot
$HomeDir = $env:USERPROFILE
$Timestamp = Get-Date -Format 'yyyyMMdd-HHmmss'

function Invoke-Step {
    param(
        [Parameter(Mandatory = $true)][string]$Description,
        [Parameter(Mandatory = $true)][scriptblock]$Action
    )
    if ($DryRun) {
        Write-Host "[DRY-RUN] $Description" -ForegroundColor Yellow
    } else {
        Write-Host "[RESTORE] $Description" -ForegroundColor Cyan
        & $Action
    }
}

function Backup-IfExists {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (Test-Path -LiteralPath $Path) {
        $bakPath = "$Path.bak-$Timestamp"
        Invoke-Step -Description "Backup existing file $Path -> $bakPath" -Action {
            Copy-Item -LiteralPath $Path -Destination $bakPath -Force
        }
    }
}

function Restore-Dir {
    param(
        [Parameter(Mandatory = $true)][string]$Src,
        [Parameter(Mandatory = $true)][string]$Dest
    )
    if (-not (Test-Path -LiteralPath $Src)) {
        Write-Warning "Backup source directory missing, skipping: $Src"
        return
    }
    Invoke-Step -Description "Sync $Src -> $Dest" -Action {
        if (Test-Path -LiteralPath $Dest) {
            Remove-Item -LiteralPath $Dest -Recurse -Force
        }
        $parent = Split-Path -Parent $Dest
        if ($parent -and -not (Test-Path $parent)) {
            New-Item -ItemType Directory -Force -Path $parent | Out-Null
        }
        Copy-Item -LiteralPath $Src -Destination $Dest -Recurse -Force
    }
}

function Restore-SingleFile {
    param(
        [Parameter(Mandatory = $true)][string]$Src,
        [Parameter(Mandatory = $true)][string]$Dest
    )
    if (-not (Test-Path -LiteralPath $Src)) {
        Write-Warning "Backup source file missing, skipping: $Src"
        return
    }
    Backup-IfExists -Path $Dest
    Invoke-Step -Description "Copy $Src -> $Dest" -Action {
        $parent = Split-Path -Parent $Dest
        if ($parent -and -not (Test-Path $parent)) {
            New-Item -ItemType Directory -Force -Path $parent | Out-Null
        }
        Copy-Item -LiteralPath $Src -Destination $Dest -Force
    }
}

$pinPath = Join-Path $RepoRoot "akidevrule-pin.json"
if (-not (Test-Path -LiteralPath $pinPath)) {
    throw "Missing $pinPath"
}
$pin = Get-Content -LiteralPath $pinPath -Raw -Encoding UTF8 | ConvertFrom-Json

$akiSrc = Join-Path $HomeDir ".aki\akidevrule-src"
$akiInstaller = Join-Path $akiSrc "install.mjs"

# Step 1: Ensure akidevrule-src and run initial install.mjs
if (-not $SkipAkiInstall) {
    if (-not (Test-Path -LiteralPath $akiSrc)) {
        Invoke-Step -Description "Clone $($pin.repo) -> $akiSrc and checkout $($pin.commit)" -Action {
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $akiSrc) | Out-Null
            git clone $pin.repo $akiSrc
            if ($LASTEXITCODE -ne 0) { throw "git clone failed" }
            git -C $akiSrc checkout $pin.commit
            if ($LASTEXITCODE -ne 0) { throw "git checkout $($pin.commit) failed" }
        }
    } else {
        Write-Host "[INFO] Found existing $akiSrc (not modifying its git state)." -ForegroundColor Gray
    }

    Invoke-Step -Description "Run node `"$akiInstaller`" (initial deploy)" -Action {
        node $akiInstaller
        if ($LASTEXITCODE -ne 0) { throw "install.mjs failed" }
    }
}

# Step 2: Restore personal config & memory files
Restore-SingleFile -Src (Join-Path $RepoRoot "config\gemini\GEMINI.local.md") -Dest (Join-Path $HomeDir ".gemini\GEMINI.local.md")
Restore-SingleFile -Src (Join-Path $RepoRoot "config\gemini\MEMORY.md") -Dest (Join-Path $HomeDir ".gemini\memory\MEMORY.md")
Restore-SingleFile -Src (Join-Path $RepoRoot "config\claude\CLAUDE.local.md") -Dest (Join-Path $HomeDir ".claude\CLAUDE.local.md")

# Step 3: Restore custom local plugins and non-Aki skills
$pluginsBackupRoot = Join-Path $RepoRoot "plugins"
if (Test-Path -LiteralPath $pluginsBackupRoot) {
    foreach ($dir in (Get-ChildItem -LiteralPath $pluginsBackupRoot -Directory)) {
        Restore-Dir -Src $dir.FullName -Dest (Join-Path $HomeDir ".gemini\config\plugins\$($dir.Name)")
    }
}

$geminiSkillsBackup = Join-Path $RepoRoot "skills\gemini"
if (Test-Path -LiteralPath $geminiSkillsBackup) {
    foreach ($dir in (Get-ChildItem -LiteralPath $geminiSkillsBackup -Directory)) {
        Restore-Dir -Src $dir.FullName -Dest (Join-Path $HomeDir ".gemini\config\skills\$($dir.Name)")
    }
}

$agentsSkillsBackup = Join-Path $RepoRoot "skills\agents"
if (Test-Path -LiteralPath $agentsSkillsBackup) {
    foreach ($dir in (Get-ChildItem -LiteralPath $agentsSkillsBackup -Directory)) {
        Restore-Dir -Src $dir.FullName -Dest (Join-Path $HomeDir ".agents\skills\$($dir.Name)")
    }
}

# Step 4: Restore mcp_config.json only when absent
$mcpTarget = Join-Path $HomeDir ".gemini\config\mcp_config.json"
$mcpTemplate = Join-Path $RepoRoot "config\gemini\mcp_config.template.json"
if (-not (Test-Path -LiteralPath $mcpTarget)) {
    if (Test-Path -LiteralPath $mcpTemplate) {
        Invoke-Step -Description "Create $mcpTarget from template (remember to fill any <REDACTED_*> env values)" -Action {
            $parent = Split-Path -Parent $mcpTarget
            if ($parent -and -not (Test-Path $parent)) {
                New-Item -ItemType Directory -Force -Path $parent | Out-Null
            }
            Copy-Item -LiteralPath $mcpTemplate -Destination $mcpTarget -Force
        }
    }
} else {
    Write-Host "[INFO] Preserved existing $mcpTarget" -ForegroundColor Gray
}

# Step 5: Re-run install.mjs so GEMINI.md merges the restored GEMINI.local.md
if (-not $SkipAkiInstall) {
    Invoke-Step -Description "Run node `"$akiInstaller`" (merge GEMINI.local.md into GEMINI.md)" -Action {
        node $akiInstaller
        if ($LASTEXITCODE -ne 0) { throw "install.mjs final merge failed" }
    }
}

Write-Host ""
Write-Host "Marketplace plugins reference: $(Join-Path $RepoRoot 'config\gemini\marketplace-plugins.txt')" -ForegroundColor Gray
if ($DryRun) {
    Write-Host "Dry-run complete. No files were modified." -ForegroundColor Green
} else {
    Write-Host "Restore complete." -ForegroundColor Green
}

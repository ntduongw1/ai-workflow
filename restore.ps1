param(
    [switch]$DryRun,
    [switch]$SkipAkiInstall,
    [string]$HomeDir = $env:USERPROFILE
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = $PSScriptRoot
$Timestamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$RestoreBackupRoot = Join-Path $HomeDir ".gemini\.restore-backups\$Timestamp"

function Invoke-Git {
    param(
        [Parameter(Mandatory = $true)][string]$Repo,
        [Parameter(Mandatory = $true)][string[]]$GitArgs
    )
    $out = & git -C $Repo @GitArgs
    if ($LASTEXITCODE -ne 0) {
        throw "git -C `"$Repo`" $($GitArgs -join ' ') failed with exit code $LASTEXITCODE"
    }
    return (($out | Out-String).Trim())
}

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
        [Parameter(Mandatory = $true)][string]$Dest,
        [Parameter(Mandatory = $true)][string]$Category
    )
    if (-not (Test-Path -LiteralPath $Src)) {
        throw "Required backup source directory not found: $Src"
    }
    $movedToBackup = $false
    $bakDir = ""
    if (Test-Path -LiteralPath $Dest) {
        $bakDir = Join-Path $RestoreBackupRoot (Join-Path $Category (Split-Path -Leaf $Dest))
        Invoke-Step -Description "Preserve existing directory $Dest -> $bakDir" -Action {
            $bakParent = Split-Path -Parent $bakDir
            if ($bakParent -and -not (Test-Path $bakParent)) {
                New-Item -ItemType Directory -Force -Path $bakParent | Out-Null
            }
            Move-Item -LiteralPath $Dest -Destination $bakDir -Force
        }
        $movedToBackup = $true
    }
    try {
        Invoke-Step -Description "Copy directory $Src -> $Dest" -Action {
            $parent = Split-Path -Parent $Dest
            if ($parent -and -not (Test-Path $parent)) {
                New-Item -ItemType Directory -Force -Path $parent | Out-Null
            }
            Copy-Item -LiteralPath $Src -Destination $Dest -Recurse -Force
        }
    } catch {
        if ($movedToBackup -and -not $DryRun -and (Test-Path -LiteralPath $bakDir)) {
            if (Test-Path -LiteralPath $Dest) {
                Remove-Item -LiteralPath $Dest -Recurse -Force -ErrorAction SilentlyContinue
            }
            Move-Item -LiteralPath $bakDir -Destination $Dest -Force
            Write-Warning "Restore-Dir failed; rolled back original directory to $Dest"
        }
        throw
    }
}

function Restore-SingleFile {
    param(
        [Parameter(Mandatory = $true)][string]$Src,
        [Parameter(Mandatory = $true)][string]$Dest
    )
    if (-not (Test-Path -LiteralPath $Src)) {
        throw "Required backup source file not found: $Src"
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

# Step 1: Ensure akidevrule-src exists and matches pinned commit cleanly
if (-not $SkipAkiInstall) {
    if (-not (Test-Path -LiteralPath $akiSrc)) {
        Invoke-Step -Description "Clone $($pin.repo) -> $akiSrc and checkout $($pin.commit)" -Action {
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $akiSrc) | Out-Null
            git clone $pin.repo $akiSrc
            if ($LASTEXITCODE -ne 0) { throw "git clone failed" }
            Invoke-Git -Repo $akiSrc -GitArgs @('checkout', $pin.commit) | Out-Null
        }
    } else {
        if (-not (Test-Path -LiteralPath (Join-Path $akiSrc ".git"))) {
            throw "$akiSrc exists but is not a git repository."
        }
        $currentHead = Invoke-Git -Repo $akiSrc -GitArgs @('rev-parse', 'HEAD')
        $dirty = Invoke-Git -Repo $akiSrc -GitArgs @('status', '--porcelain')
        if ($currentHead -ne $pin.commit) {
            throw "akidevrule-src HEAD ($currentHead) does not match pinned commit ($($pin.commit)). Align manually before restoring."
        }
        if ($dirty) {
            throw "akidevrule-src has uncommitted changes. Commit or clean before restoring."
        }
        Write-Host "[INFO] Verified $akiSrc matches pinned commit $($pin.shortCommit) (clean tree)." -ForegroundColor Gray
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
        Restore-Dir -Src $dir.FullName -Dest (Join-Path $HomeDir ".gemini\config\plugins\$($dir.Name)") -Category "plugins"
    }
}

$geminiSkillsBackup = Join-Path $RepoRoot "skills\gemini"
if (Test-Path -LiteralPath $geminiSkillsBackup) {
    foreach ($dir in (Get-ChildItem -LiteralPath $geminiSkillsBackup -Directory)) {
        Restore-Dir -Src $dir.FullName -Dest (Join-Path $HomeDir ".gemini\config\skills\$($dir.Name)") -Category "skills-gemini"
    }
}

$agentsSkillsBackup = Join-Path $RepoRoot "skills\agents"
if (Test-Path -LiteralPath $agentsSkillsBackup) {
    foreach ($dir in (Get-ChildItem -LiteralPath $agentsSkillsBackup -Directory)) {
        Restore-Dir -Src $dir.FullName -Dest (Join-Path $HomeDir ".agents\skills\$($dir.Name)") -Category "skills-agents"
    }
}

# Step 4: Restore mcp_config.json only when absent
$mcpTarget = Join-Path $HomeDir ".gemini\config\mcp_config.json"
$mcpTemplate = Join-Path $RepoRoot "config\gemini\mcp_config.template.json"
if (-not (Test-Path -LiteralPath $mcpTarget)) {
    if (Test-Path -LiteralPath $mcpTemplate) {
        Invoke-Step -Description "Create $mcpTarget from template (remember to fill any <REDACTED_*> env/headers values)" -Action {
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

# Step 5: Run install.mjs once at the end so GEMINI.md merges the restored GEMINI.local.md
if (-not $SkipAkiInstall) {
    Invoke-Step -Description "Run node `"$akiInstaller`" (deploy Aki rules/skills and merge GEMINI.local.md)" -Action {
        node $akiInstaller
        if ($LASTEXITCODE -ne 0) { throw "install.mjs failed" }
    }
}

Write-Host ""
Write-Host "Marketplace plugins reference: $(Join-Path $RepoRoot 'config\gemini\marketplace-plugins.txt')" -ForegroundColor Gray
if ($DryRun) {
    Write-Host "Dry-run complete. No files were modified." -ForegroundColor Green
} else {
    Write-Host "Restore complete." -ForegroundColor Green
}

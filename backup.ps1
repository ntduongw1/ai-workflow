Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = $PSScriptRoot
$HomeDir = $env:USERPROFILE
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

$ExcludedDirs = @('__pycache__', 'node_modules', '.git')
$ExcludedFiles = @('.DS_Store', 'Thumbs.db')
$ExcludedExts = @('.pyc', '.pyo')

function Write-Utf8NoBom {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Content
    )
    $parent = Split-Path -Parent $Path
    if ($parent -and -not (Test-Path $parent)) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }
    [System.IO.File]::WriteAllText($Path, $Content, $Utf8NoBom)
}

function Copy-FilteredTree {
    param(
        [Parameter(Mandatory = $true)][string]$SourceDir,
        [Parameter(Mandatory = $true)][string]$TargetDir
    )
    New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
    foreach ($item in Get-ChildItem -LiteralPath $SourceDir -Force) {
        if ($item.PSIsContainer) {
            if ($ExcludedDirs -contains $item.Name) { continue }
            Copy-FilteredTree -SourceDir $item.FullName -TargetDir (Join-Path $TargetDir $item.Name)
        } else {
            if ($ExcludedFiles -contains $item.Name) { continue }
            if ($ExcludedExts -contains $item.Extension) { continue }
            Copy-Item -LiteralPath $item.FullName -Destination (Join-Path $TargetDir $item.Name) -Force
        }
    }
}

function Sync-CleanDir {
    param(
        [Parameter(Mandatory = $true)][string]$Src,
        [Parameter(Mandatory = $true)][string]$Dest
    )
    if (-not (Test-Path -LiteralPath $Src)) {
        Write-Warning "Source directory not found, skipping: $Src"
        return
    }
    if (Test-Path -LiteralPath $Dest) {
        Remove-Item -LiteralPath $Dest -Recurse -Force
    }
    Copy-FilteredTree -SourceDir $Src -TargetDir $Dest
}

function Copy-SingleFile {
    param(
        [Parameter(Mandatory = $true)][string]$Src,
        [Parameter(Mandatory = $true)][string]$Dest
    )
    if (-not (Test-Path -LiteralPath $Src)) {
        Write-Warning "Source file not found, skipping: $Src"
        return
    }
    $parent = Split-Path -Parent $Dest
    if ($parent -and -not (Test-Path $parent)) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }
    Copy-Item -LiteralPath $Src -Destination $Dest -Force
}

Write-Host "=== Backing up personal AI workflow to $RepoRoot ===" -ForegroundColor Cyan

# 1. Single config and memory files
Copy-SingleFile -Src (Join-Path $HomeDir ".gemini\GEMINI.local.md") -Dest (Join-Path $RepoRoot "config\gemini\GEMINI.local.md")
Copy-SingleFile -Src (Join-Path $HomeDir ".gemini\memory\MEMORY.md") -Dest (Join-Path $RepoRoot "config\gemini\MEMORY.md")
Copy-SingleFile -Src (Join-Path $HomeDir ".claude\CLAUDE.local.md") -Dest (Join-Path $RepoRoot "config\claude\CLAUDE.local.md")

# 2. Sanitized MCP config template
$mcpSrc = Join-Path $HomeDir ".gemini\config\mcp_config.json"
$mcpDest = Join-Path $RepoRoot "config\gemini\mcp_config.template.json"
if (Test-Path -LiteralPath $mcpSrc) {
    $mcpObj = Get-Content -LiteralPath $mcpSrc -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($mcpObj.PSObject.Properties['mcpServers'] -and $null -ne $mcpObj.mcpServers) {
        foreach ($srvProp in $mcpObj.mcpServers.PSObject.Properties) {
            $srvVal = $srvProp.Value
            if ($srvVal.PSObject.Properties['env'] -and $null -ne $srvVal.env) {
                foreach ($envProp in $srvVal.env.PSObject.Properties) {
                    $envProp.Value = "<REDACTED_$($envProp.Name)>"
                }
            }
        }
    }
    $mcpJson = ($mcpObj | ConvertTo-Json -Depth 10) + "`n"
    Write-Utf8NoBom -Path $mcpDest -Content $mcpJson
} else {
    Write-Warning "mcp_config.json not found, skipping: $mcpSrc"
}

# 3. Custom local plugins + marketplace plugin list
$localPlugins = @('context-watchdog', 'execution-protocol', 'tinkercad-circuits-local')
$pluginsSrcRoot = Join-Path $HomeDir ".gemini\config\plugins"
$pluginsDestRoot = Join-Path $RepoRoot "plugins"
if (Test-Path -LiteralPath $pluginsSrcRoot) {
    foreach ($pName in $localPlugins) {
        Sync-CleanDir -Src (Join-Path $pluginsSrcRoot $pName) -Dest (Join-Path $pluginsDestRoot $pName)
    }
    $marketplace = Get-ChildItem -LiteralPath $pluginsSrcRoot -Directory |
        Where-Object { $localPlugins -notcontains $_.Name } |
        Select-Object -ExpandProperty Name |
        Sort-Object
    $marketplaceText = ($marketplace -join "`n") + "`n"
    Write-Utf8NoBom -Path (Join-Path $RepoRoot "config\gemini\marketplace-plugins.txt") -Content $marketplaceText
} else {
    Write-Warning "Plugins directory not found: $pluginsSrcRoot"
}

# 4. Non-Aki local skills
$geminiSkills = @('android-cleaner', 'android-cli')
foreach ($sName in $geminiSkills) {
    Sync-CleanDir -Src (Join-Path $HomeDir ".gemini\config\skills\$sName") -Dest (Join-Path $RepoRoot "skills\gemini\$sName")
}

$agentSkills = @('android-cli', 'browser-act', 'find-skills')
foreach ($sName in $agentSkills) {
    Sync-CleanDir -Src (Join-Path $HomeDir ".agents\skills\$sName") -Dest (Join-Path $RepoRoot "skills\agents\$sName")
}

# 5. Update akidevrule-pin.json
$akiSrc = Join-Path $HomeDir ".aki\akidevrule-src"
$akiVerFile = Join-Path $HomeDir ".aki\akidevrule\.version"
$pinVersion = ""
$pinInstalledAt = ""
if (Test-Path -LiteralPath $akiVerFile) {
    foreach ($line in (Get-Content -LiteralPath $akiVerFile -Encoding UTF8)) {
        if ($line -match '^version=(.+)$') { $pinVersion = $Matches[1].Trim() }
        elseif ($line -match '^installed=(.+)$') { $pinInstalledAt = $Matches[1].Trim() }
    }
}

$pinObj = [ordered]@{
    repo        = (git -C $akiSrc remote get-url origin).Trim()
    branch      = (git -C $akiSrc rev-parse --abbrev-ref HEAD).Trim()
    commit      = (git -C $akiSrc rev-parse HEAD).Trim()
    shortCommit = (git -C $akiSrc rev-parse --short HEAD).Trim()
    version     = $pinVersion
    installedAt = $pinInstalledAt
    backedUpAt  = (Get-Date).ToString('o')
}
Write-Utf8NoBom -Path (Join-Path $RepoRoot "akidevrule-pin.json") -Content (($pinObj | ConvertTo-Json -Depth 4) + "`n")

# 6. Sync local mirror D:\ai-vault\akidevrule if present and clean
$akiMirror = Join-Path (Split-Path -Parent $RepoRoot) "akidevrule"
if (Test-Path -LiteralPath (Join-Path $akiMirror ".git")) {
    $mirrorDirty = git -C $akiMirror status --porcelain
    if (-not $mirrorDirty) {
        Write-Host "Syncing local akidevrule mirror at $akiMirror..." -ForegroundColor DarkCyan
        git -C $akiMirror fetch --all --prune | Out-Null
        git -C $akiMirror pull --ff-only | Out-Null
    } else {
        Write-Warning "Local mirror $akiMirror has uncommitted changes; skipped pull."
    }
}

# 7. Secret pattern scan across backed-up directories
$secretPatterns = @(
    'sk-[A-Za-z0-9]{20,}',
    'ghp_[A-Za-z0-9]{20,}',
    'github_pat_[A-Za-z0-9_]{20,}',
    'AIza[0-9A-Za-z\-_]{30,}',
    'Bearer\s+[A-Za-z0-9\-_\.]{20,}'
)
$combinedRegex = '(' + ($secretPatterns -join '|') + ')'
$scanDirs = @('config', 'plugins', 'skills') | ForEach-Object { Join-Path $RepoRoot $_ } | Where-Object { Test-Path $_ }
$secretHits = @()
foreach ($scanDir in $scanDirs) {
    $files = Get-ChildItem -LiteralPath $scanDir -Recurse -File
    foreach ($f in $files) {
        try {
            $matches = Select-String -LiteralPath $f.FullName -Pattern $combinedRegex -ErrorAction SilentlyContinue
            foreach ($m in $matches) {
                $relPath = $f.FullName.Substring($RepoRoot.Length).TrimStart('\')
                $secretHits += "${relPath}:$($m.LineNumber)"
            }
        } catch {
            # Ignore binary or unreadable files
        }
    }
}

if ($secretHits.Count -gt 0) {
    Write-Host ""
    Write-Warning "CANH BAO SECRET: Phat hien chuoi giong token/API key tai cac vi tri sau (khong in gia tri):"
    foreach ($hit in $secretHits) {
        Write-Host "  - $hit" -ForegroundColor Yellow
    }
} else {
    Write-Host "Secret scan: clean (no token/key patterns found)." -ForegroundColor Green
}

# 8. Show git status & diff without committing or pushing
Write-Host ""
Write-Host "=== Git Status & Diff ===" -ForegroundColor Cyan
git -C $RepoRoot status -sb
git -C $RepoRoot diff --stat
Write-Host ""
Write-Host "Da gom xong ban sao vao $RepoRoot." -ForegroundColor Green
Write-Host "Hay kiem tra ky diff o tren, roi tu chay: git -C `"$RepoRoot`" add -A; git -C `"$RepoRoot`" commit -m `"backup: update workflow`"; git -C `"$RepoRoot`" push" -ForegroundColor Gray

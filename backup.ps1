Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = $PSScriptRoot
$HomeDir = $env:USERPROFILE
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

$ExcludedDirs = @('__pycache__', 'node_modules', '.git')
$ExcludedFiles = @('.DS_Store', 'Thumbs.db')
$ExcludedExts = @('.pyc', '.pyo')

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
        throw "Required source directory not found: $Src"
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
        throw "Required source file not found: $Src"
    }
    $parent = Split-Path -Parent $Dest
    if ($parent -and -not (Test-Path $parent)) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }
    Copy-Item -LiteralPath $Src -Destination $Dest -Force
}

function Redact-ObjectValues {
    param([Parameter(Mandatory = $true)]$Obj)
    foreach ($prop in $Obj.PSObject.Properties) {
        $prop.Value = "<REDACTED_$($prop.Name)>"
    }
}

Write-Host "=== Backing up personal AI workflow to $RepoRoot ===" -ForegroundColor Cyan

# 1. Single config and memory files
Copy-SingleFile -Src (Join-Path $HomeDir ".gemini\GEMINI.local.md") -Dest (Join-Path $RepoRoot "config\gemini\GEMINI.local.md")
Copy-SingleFile -Src (Join-Path $HomeDir ".gemini\memory\MEMORY.md") -Dest (Join-Path $RepoRoot "config\gemini\MEMORY.md")
Copy-SingleFile -Src (Join-Path $HomeDir ".claude\CLAUDE.local.md") -Dest (Join-Path $RepoRoot "config\claude\CLAUDE.local.md")

# 2. Sanitized MCP config template (redacts env and headers; handles null server entries)
$mcpSrc = Join-Path $HomeDir ".gemini\config\mcp_config.json"
$mcpDest = Join-Path $RepoRoot "config\gemini\mcp_config.template.json"
if (Test-Path -LiteralPath $mcpSrc) {
    $mcpObj = Get-Content -LiteralPath $mcpSrc -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($mcpObj.PSObject.Properties['mcpServers'] -and $null -ne $mcpObj.mcpServers) {
        foreach ($srvProp in $mcpObj.mcpServers.PSObject.Properties) {
            $srvVal = $srvProp.Value
            if ($null -eq $srvVal) { continue }
            foreach ($secretField in @('env', 'headers')) {
                if ($srvVal.PSObject.Properties[$secretField] -and $null -ne $srvVal.$secretField) {
                    Redact-ObjectValues -Obj $srvVal.$secretField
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
$geminiSkills = @('android-cleaner')
foreach ($sName in $geminiSkills) {
    Sync-CleanDir -Src (Join-Path $HomeDir ".gemini\config\skills\$sName") -Dest (Join-Path $RepoRoot "skills\gemini\$sName")
}

$agentSkills = @('android-cli', 'browser-act', 'find-skills')
foreach ($sName in $agentSkills) {
    Sync-CleanDir -Src (Join-Path $HomeDir ".agents\skills\$sName") -Dest (Join-Path $RepoRoot "skills\agents\$sName")
}

# 5. Update akidevrule-pin.json
$akiSrc = Join-Path $HomeDir ".aki\akidevrule-src"
if (-not (Test-Path -LiteralPath (Join-Path $akiSrc ".git"))) {
    throw "akidevrule-src git repo not found at $akiSrc"
}
$akiDirty = Invoke-Git -Repo $akiSrc -GitArgs @('status', '--porcelain')
if ($akiDirty) {
    throw "akidevrule-src has uncommitted changes; commit or clean before pinning:`n$akiDirty"
}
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
    repo        = Invoke-Git -Repo $akiSrc -GitArgs @('remote', 'get-url', 'origin')
    branch      = Invoke-Git -Repo $akiSrc -GitArgs @('rev-parse', '--abbrev-ref', 'HEAD')
    commit      = Invoke-Git -Repo $akiSrc -GitArgs @('rev-parse', 'HEAD')
    shortCommit = Invoke-Git -Repo $akiSrc -GitArgs @('rev-parse', '--short', 'HEAD')
    version     = $pinVersion
    installedAt = $pinInstalledAt
    backedUpAt  = (Get-Date).ToString('o')
}
Write-Utf8NoBom -Path (Join-Path $RepoRoot "akidevrule-pin.json") -Content (($pinObj | ConvertTo-Json -Depth 4) + "`n")

# 6. Sync local mirror D:\ai-vault\akidevrule if present and clean
$akiMirror = Join-Path (Split-Path -Parent $RepoRoot) "akidevrule"
if (Test-Path -LiteralPath (Join-Path $akiMirror ".git")) {
    $mirrorDirty = Invoke-Git -Repo $akiMirror -GitArgs @('status', '--porcelain')
    if (-not $mirrorDirty) {
        Write-Host "Syncing local akidevrule mirror at $akiMirror..." -ForegroundColor DarkCyan
        try {
            Invoke-Git -Repo $akiMirror -GitArgs @('fetch', '--all', '--prune') | Out-Null
            Invoke-Git -Repo $akiMirror -GitArgs @('pull', '--ff-only') | Out-Null
        } catch {
            Write-Warning "Mirror sync skipped: $($_.Exception.Message)"
        }
    } else {
        Write-Warning "Local mirror $akiMirror has uncommitted changes; skipped pull."
    }
}

# 7. Secret pattern scan across backed-up directories (including hidden files; blocks completion on hit)
$secretPatterns = @(
    'sk-[A-Za-z0-9]{20,}',
    'ghp_[A-Za-z0-9]{20,}',
    'github_pat_[A-Za-z0-9_]{20,}',
    'AIza[0-9A-Za-z\-_]{30,}',
    'Bearer\s+[A-Za-z0-9\-_\.]{20,}',
    '-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----',
    'xox[baprs]-[A-Za-z0-9\-]{10,}',
    'eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}'
)
$combinedRegex = '(' + ($secretPatterns -join '|') + ')'
$scanDirs = @('config', 'plugins', 'skills') | ForEach-Object { Join-Path $RepoRoot $_ } | Where-Object { Test-Path $_ }
$secretHits = @()
foreach ($scanDir in $scanDirs) {
    $files = Get-ChildItem -LiteralPath $scanDir -Recurse -File -Force
    foreach ($f in $files) {
        $matches = Select-String -LiteralPath $f.FullName -Pattern $combinedRegex -ErrorAction Stop
        foreach ($m in $matches) {
            $relPath = $f.FullName.Substring($RepoRoot.Length).TrimStart('\')
            $secretHits += "${relPath}:$($m.LineNumber)"
        }
    }
}

if ($secretHits.Count -gt 0) {
    Write-Host ""
    Write-Host "CANH BAO SECRET: Phat hien chuoi giong token/API key tai cac vi tri sau (dung quy trinh, khong commit):" -ForegroundColor Red
    foreach ($hit in $secretHits) {
        Write-Host "  - $hit" -ForegroundColor Yellow
    }
    exit 1
}
Write-Host "Secret scan: clean (no token/key patterns found)." -ForegroundColor Green

# 8. Show git status & diff without committing or pushing
Write-Host ""
Write-Host "=== Git Status & Diff ===" -ForegroundColor Cyan
Write-Host (Invoke-Git -Repo $RepoRoot -GitArgs @('status', '-sb'))
$diffStat = Invoke-Git -Repo $RepoRoot -GitArgs @('diff', '--stat')
if ($diffStat) { Write-Host $diffStat }
Write-Host ""
Write-Host "Da gom xong ban sao vao $RepoRoot." -ForegroundColor Green
Write-Host "Hay kiem tra ky diff o tren, roi tu chay: git -C `"$RepoRoot`" add config plugins skills akidevrule-pin.json; git -C `"$RepoRoot`" commit -m `"backup: update workflow`"; git -C `"$RepoRoot`" push" -ForegroundColor Gray

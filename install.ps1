# Katana's setup for Windows (PowerShell 5.1+). From a copy of the repository (Node.js builds the window's page):
#
#   git clone https://github.com/flashpuller/Katana.git "$HOME\Katana"
#   powershell -ExecutionPolicy Bypass -File "$HOME\Katana\install.ps1"
#
# While the repository is public it also works alone, and downloads the latest release:
#
#   irm https://raw.githubusercontent.com/flashpuller/Katana/main/install.ps1 | iex
#
# It finds Python 3.10+ or installs Python 3.12 (installer\bootstrap.ps1) and runs Katana's installer with no questions:
# the app window + the CLI (katana), shortcuts, PATH, the model server found on this PC.
# Your chats and settings (%USERPROFILE%\.katana) are kept; run it again to update.
#
# Options (environment variables, set them before the command):
#   $env:KATANA_ARGS  = "--base-url 192.168.0.10:1234 --model qwen3"   extra installer options (install.py --help)
#   $env:KATANA_ASK   = "1"        the setup window instead of the silent defaults
#   $env:KATANA_REF   = "main"     branch or tag to download
#   $env:GITHUB_TOKEN = "..."      only to download from a private repository

function Install-Katana($copy) {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"
    $repo = "flashpuller/Katana"
    $ref = if ($env:KATANA_REF) { $env:KATANA_REF } else { "main" }
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

    Write-Host ""
    Write-Host "  Katana setup" -ForegroundColor Cyan
    Write-Host "  ------------" -ForegroundColor Cyan

    if ($copy -and -not (Test-Path (Join-Path $copy "agent\katana\webapp\ui\index.html")) -and -not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw "Node.js 24 is needed to build the app window's page. Run: winget install -e --id OpenJS.NodeJS.LTS - then open a new PowerShell window and run this again"
    }
    $work = Join-Path $env:TEMP ("katana-setup-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
    New-Item -ItemType Directory -Force -Path $work | Out-Null
    try {
        # Python 3.10+: installer\bootstrap.ps1 writes the path of a good python.exe into a file
        $boot = Join-Path $work "bootstrap.ps1"
        $private = @{ Authorization = "Bearer $env:GITHUB_TOKEN"; "User-Agent" = "katana-setup" }
        if ($copy) {
            Copy-Item (Join-Path $copy "installer\bootstrap.ps1") $boot
        } elseif ($env:GITHUB_TOKEN) {
            Invoke-WebRequest -UseBasicParsing -OutFile $boot -Uri "https://api.github.com/repos/$repo/contents/installer/bootstrap.ps1?ref=$ref" `
                -Headers ($private + @{ Accept = "application/vnd.github.raw" })
        } else {
            Invoke-WebRequest -UseBasicParsing -OutFile $boot -Uri "https://raw.githubusercontent.com/$repo/$ref/installer/bootstrap.ps1"
        }
        $env:MX_PYFILE = Join-Path $work "python.txt"
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $boot | Out-Host
        if (-not (Test-Path $env:MX_PYFILE)) { throw "no Python 3.10+ (see above)" }
        $py = [IO.File]::ReadAllText($env:MX_PYFILE).Trim()

        if ($copy) {
            $installer = Join-Path $copy "agent\install.py"
        } else {
            # the latest release (katana.zip: the program alone); no release yet, a branch asked for or a private
            # repository: the source of $ref
            $zip = Join-Path $work "katana.zip"
            $got = $false
            if ($env:GITHUB_TOKEN) {
                Write-Host "  downloading Katana ($ref) ..."
                Invoke-WebRequest -UseBasicParsing -OutFile $zip -Uri "https://api.github.com/repos/$repo/zipball/$ref" -Headers $private
                $got = $true
            } elseif (-not $env:KATANA_REF) {
                try {
                    Write-Host "  downloading Katana (latest release) ..."
                    Invoke-WebRequest -UseBasicParsing -OutFile $zip -Uri "https://github.com/$repo/releases/latest/download/katana.zip"
                    $got = $true
                } catch { Write-Host "  no release package yet: taking the source of $ref" }
            }
            if (-not $got) {
                Write-Host "  downloading Katana ($ref) ..."
                Invoke-WebRequest -UseBasicParsing -OutFile $zip -Uri "https://github.com/$repo/archive/$ref.zip"
            }
            Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $work "pkg") -Force
            # the release package has install.py at its top; the source has it in <repo>-<ref>\agent
            $installer = Get-ChildItem (Join-Path $work "pkg") -Recurse -Depth 2 -Filter install.py |
                Where-Object { Test-Path (Join-Path $_.DirectoryName "katana\version.py") } | Select-Object -First 1 -ExpandProperty FullName
            if (-not $installer) { throw "the download has no install.py" }
        }

        $installArgs = @()
        if ($env:KATANA_ASK -ne "1") { $installArgs += "--yes" }
        if ($env:KATANA_ARGS) { $installArgs += ($env:KATANA_ARGS -split '\s+' | Where-Object { $_ }) }
        & $py $installer @installArgs
        if ($LASTEXITCODE -ne 0) { throw "the installer stopped with code $LASTEXITCODE" }
    } finally {
        Remove-Item Env:MX_PYFILE -ErrorAction SilentlyContinue
        Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
    }
}

try {
    # started from a copy of the repository: that copy is installed (piped into iex, $PSScriptRoot is empty)
    Install-Katana $(if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "agent\install.py"))) { $PSScriptRoot })
} catch {
    Write-Host "  [ERROR] $($_.Exception.Message)" -ForegroundColor Red
    if ($PSScriptRoot) { exit 1 }
}

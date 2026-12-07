param(
    [string]$Version = "dist85",
    [switch]$SkipInstaller,
    [switch]$SkipSmoke,
    [switch]$Overwrite
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Frontend = Join-Path $Root "frontend"
$Poc = Join-Path $Root "_poc_exe"
$Dist = Join-Path $Poc "dist"
$Target = Join-Path $Poc $Version
$Python = Join-Path $Root "backend\.venv\Scripts\python.exe"
$PyInstaller = Join-Path $Root "backend\.venv\Scripts\pyinstaller.exe"
$Nsis = "C:\Program Files (x86)\NSIS\makensis.exe"
$BrandGate = Join-Path $Root "scripts\check_brand_terms.py"

function Step($Text) { Write-Host "==> $Text" }

if (-not (Test-Path -LiteralPath $Python)) { throw "venv python not found: $Python" }
if (-not (Test-Path -LiteralPath $PyInstaller)) { throw "pyinstaller not found: $PyInstaller" }
if ((Test-Path -LiteralPath $Target) -and -not $Overwrite) {
    throw "target exists: $Target ; pass -Overwrite to rebuild"
}

Step "brand gate: source"
& $Python $BrandGate --mode source
if ($LASTEXITCODE -ne 0) { throw "brand gate source failed" }

Step "frontend build"
Push-Location $Frontend
try {
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "frontend build failed" }
} finally {
    Pop-Location
}

Step "pyinstaller"
if (Test-Path -LiteralPath $Dist) { Remove-Item -LiteralPath $Dist -Recurse -Force }
$PyiBuild = Join-Path $Poc "build\shell_v3"
if (Test-Path -LiteralPath $PyiBuild) { Remove-Item -LiteralPath $PyiBuild -Recurse -Force }
Push-Location $Poc
try {
    & $PyInstaller "shell_v3.spec" --noconfirm
    if ($LASTEXITCODE -ne 0) { throw "pyinstaller failed" }
} finally {
    Pop-Location
}

if (Test-Path -LiteralPath $Target) { Remove-Item -LiteralPath $Target -Recurse -Force }
New-Item -ItemType Directory -Path $Target | Out-Null
Copy-Item -LiteralPath (Join-Path $Dist "MoAn") -Destination (Join-Path $Target "MoAn") -Recurse

$Exe = Join-Path $Target "MoAn\MoAn.exe"
if (-not (Test-Path -LiteralPath $Exe)) { throw "missing exe: $Exe" }

$Setup = $null
if (-not $SkipInstaller) {
    Step "nsis"
    if (-not (Test-Path -LiteralPath $Nsis)) { throw "makensis not found: $Nsis" }
    Push-Location $Poc
    try {
        & $Nsis "/DDIST_DIR=$Version" "installer.nsi"
        if ($LASTEXITCODE -ne 0) { throw "nsis failed" }
    } finally {
        Pop-Location
    }
    $BuiltSetup = Join-Path $Poc "MoAn-Setup-0.1.0.exe"
    $Setup = Join-Path $Target ("MoAn-Setup-0.1.0_" + $Version + ".exe")
    Copy-Item -LiteralPath $BuiltSetup -Destination $Setup -Force
}

Step "brand gate: dist"
if ($Setup) {
    & $Python $BrandGate --mode dist --dist $Target --setup $Setup
} else {
    & $Python $BrandGate --mode dist --dist $Target
}
if ($LASTEXITCODE -ne 0) { throw "brand gate dist failed" }

if (-not $SkipSmoke) {
    Step "smoke: isolated DATA_DIR"
    $SmokeData = Join-Path $Root ("temp\" + $Version + "_smoke\data")
    New-Item -ItemType Directory -Path $SmokeData -Force | Out-Null
    $OldData = $env:DATA_DIR
    $OldPort = $env:MOAN_PORT
    $env:DATA_DIR = $SmokeData
    $env:MOAN_PORT = "8796"
    $p = Start-Process -FilePath $Exe -PassThru -WindowStyle Hidden
    try {
        $ok = $false
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Milliseconds 500
            try {
                $h = Invoke-RestMethod -Uri "http://127.0.0.1:8796/api/health" -TimeoutSec 3
                if ($h.ok) { $ok = $true; break }
            } catch { }
        }
        if (-not $ok) { throw "smoke health check failed" }
        $h | ConvertTo-Json -Depth 4
    } finally {
        Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
        $env:DATA_DIR = $OldData
        $env:MOAN_PORT = $OldPort
    }
}

Step "hashes"
Get-Item -LiteralPath $Exe | Select-Object FullName, Length, LastWriteTime
Get-FileHash -LiteralPath $Exe -Algorithm SHA256 | Format-List
if ($Setup) {
    Get-Item -LiteralPath $Setup | Select-Object FullName, Length, LastWriteTime
    Get-FileHash -LiteralPath $Setup -Algorithm SHA256 | Format-List
}

Step "done: $Target"

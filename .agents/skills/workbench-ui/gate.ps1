# workbench-ui 交付闸门
# 用法:
#   pwsh -File gate.ps1                     # 检默认目标 workbench\index.html
#   pwsh -File gate.ps1 -Targets <path>     # 检指定文件/目录
#   pwsh -File gate.ps1 -ShowAll            # 连 REFLEX 全量列出
# 退出码: 0 = 无未豁免 FAIL；1 = 有未豁免 FAIL；2 = 环境问题

param(
  [string[]]$Targets = @(),
  [string]$Scope = 'app',
  [switch]$ShowAll
)

$ErrorActionPreference = 'Stop'

$here  = $PSScriptRoot
$slop  = Join-Path $here '..\hallmark\scripts\sloplint.mjs'
$waive = Join-Path $here 'waivers.json'

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
  Write-Host 'gate: 找不到 node，无法机检' -ForegroundColor Red
  exit 2
}
if (-not (Test-Path -LiteralPath $slop)) {
  Write-Host "gate: 找不到 sloplint -> $slop" -ForegroundColor Red
  exit 2
}

if ($Targets.Count -eq 0) {
  $Targets = @((Join-Path $here '..\..\..\workbench\index.html'))
}

$args_list = @()
foreach ($t in $Targets) {
  if (-not (Test-Path -LiteralPath $t)) {
    Write-Host "gate: 目标不存在 -> $t" -ForegroundColor Red
    exit 2
  }
  $args_list += $t
}

$raw = & node $slop @args_list '--scope' $Scope '--json' 2>$null | Out-String
if ([string]::IsNullOrWhiteSpace($raw)) {
  Write-Host 'gate: sloplint 无输出（可能解析失败）' -ForegroundColor Red
  exit 2
}

try {
  $obj = $raw | ConvertFrom-Json
} catch {
  Write-Host "gate: 输出不是 JSON，原始内容前 500 字：`n$($raw.Substring(0, [Math]::Min(500, $raw.Length)))" -ForegroundColor Red
  exit 2
}

# ---- 豁免 ----
$rules = @()
if (Test-Path -LiteralPath $waive) {
  try { $rules = (Get-Content -LiteralPath $waive -Encoding UTF8 -Raw | ConvertFrom-Json) } catch {
    Write-Host 'gate: waivers.json 解析失败，按无豁免处理' -ForegroundColor Yellow
    $rules = @()
  }
}

function Test-Waived($f) {
  foreach ($r in $rules) {
    if ("$($r.gate)" -ne "$($f.gate)") { continue }
    if ($r.grade -and "$($r.grade)" -ne "$($f.grade)") { continue }
    if ($r.match) {
      if ($f.evidence -match $r.match) { return $true }
    } else {
      return $true
    }
  }
  return $false
}

$all   = $obj.findings
$kept  = @($all | Where-Object { -not (Test-Waived $_) })
$waved = @($all | Where-Object { Test-Waived $_ })

$fail  = @($kept | Where-Object { $_.grade -eq 'FAIL' })
$reflex= @($kept | Where-Object { $_.grade -eq 'REFLEX' })
$warn  = @($kept | Where-Object { $_.grade -eq 'WARN' })

Write-Host ''
Write-Host "=== 交付闸门 · scope=$Scope ===" -ForegroundColor Cyan
foreach ($t in $args_list) { Write-Host ("目标: " + (Split-Path -Leaf $t)) }
Write-Host ("FAIL {0}    REFLEX {1}    WARN {2}    已豁免 {3}" -f $fail.Count, $reflex.Count, $warn.Count, $waved.Count)

function ShowRows($rows, $label, $color, $limit) {
  if ($rows.Count -eq 0) { return }
  Write-Host ""
  Write-Host "--- $label ---" -ForegroundColor $color
  $sorted = $rows | Sort-Object gate, line
  $shown  = if ($ShowAll) { $sorted } else { $sorted | Select-Object -First $limit }
  foreach ($r in $shown) {
    Write-Host ("  {0,-4} L{1,-5} {2}" -f $r.gate, $r.line, $r.evidence)
  }
  $rest = $rows.Count - $shown.Count
  if ($rest -gt 0) {
    $gates = ($rows | Group-Object gate | Sort-Object Count -Descending | ForEach-Object { "$($_.Name)x$($_.Count)" }) -join ' '
    Write-Host ("  … 还有 {0} 条未列（-ShowAll 看全量）｜分布: {1}" -f $rest, $gates) -ForegroundColor DarkGray
  }
}

ShowRows $fail   '必改 (FAIL)'            'Red'    40
ShowRows $warn   '收尾 (WARN)'            'Yellow' 20
ShowRows $reflex '习惯债 (REFLEX)'        'DarkGray' ($(if ($ShowAll) { 999 } else { 12 }))

Write-Host ''
if ($fail.Count -gt 0) {
  Write-Host "结论: 未过关。修完 FAIL，或写进 waivers.json 并给理由。" -ForegroundColor Red
  exit 1
}
Write-Host "结论: 无未豁免 FAIL，可交付。回执签名:" -ForegroundColor Green
Write-Host ("UI回执 · FAIL 0 · REFLEX {0} · WARN {1} · 豁免 {2}" -f $reflex.Count, $warn.Count, $waved.Count)
exit 0

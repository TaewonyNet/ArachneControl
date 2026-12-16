# Arachne 설치 시작 (Windows PowerShell) — PowerShell 에서 한 줄:
#     irm https://raw.githubusercontent.com/TaewonyNet/ArachneControl/main/install/setup.ps1 | iex
# 옵션 전달:  $env:ARACHNE_SETUP_ARGS = "--no-claude --port 8100"; irm ... | iex
#
# 하는 일은 둘뿐이다: uv 가 없으면 설치 → `uv run <저장소>/install/arachne_setup.py setup`.
# 몸통(프로그램 설치·설정·MCP 등록)은 arachne_setup.py 다. uv 가 이미 있으면 그 명령을 바로 쳐도 같다.
# 환경 변수: ARACHNE_SETUP_URL(설치기 주소 변경) · ARACHNE_SETUP_NO_UV_INSTALL=1(uv 자동 설치 안 함).
# `iex` 로 돌면 exit 가 창을 닫는다 — 멈출 때는 throw 한다.
& {
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$SetupUrl = if ($env:ARACHNE_SETUP_URL) { $env:ARACHNE_SETUP_URL } else {
  "https://raw.githubusercontent.com/TaewonyNet/ArachneControl/main/install/arachne_setup.py" }

function Fail($m) { Write-Host ""; Write-Host "[멈춤] $m" -ForegroundColor Red; throw "Arachne 설치 멈춤" }

function Find-Uv {
  $c = Get-Command uv -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  foreach ($p in @((Join-Path $env:USERPROFILE ".local\bin\uv.exe"), (Join-Path $env:USERPROFILE ".cargo\bin\uv.exe"))) {
    if (Test-Path $p) { return $p }
  }
  return $null
}

if ($SetupUrl -notmatch '^https://') { Fail "설치기 주소는 https:// 여야 합니다: $SetupUrl" }

$Uv = Find-Uv
if (-not $Uv) {
  if ($env:ARACHNE_SETUP_NO_UV_INSTALL) { Fail "uv 가 없습니다. https://docs.astral.sh/uv/ 에서 설치하세요." }
  Write-Host "uv 가 없어 설치합니다(https://astral.sh/uv)."
  try { powershell -NoProfile -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex" | Out-Null }
  catch { Fail "uv 를 설치하지 못했습니다. https://docs.astral.sh/uv/ 에서 설치한 뒤 다시 실행하세요." }
  $Uv = Find-Uv
  if (-not $Uv) { Fail "uv 를 설치했는데 찾지 못했습니다. PowerShell 을 새로 열고 다시 실행하세요." }
}

$ExtraArgs = @()
if ($env:ARACHNE_SETUP_ARGS) { $ExtraArgs = $env:ARACHNE_SETUP_ARGS -split '\s+' | Where-Object { $_ } }

$ErrorActionPreference = "Continue"
& $Uv run --no-project --quiet $SetupUrl setup @ExtraArgs
if ($LASTEXITCODE -ne 0) { Fail "설치를 마치지 못했습니다(위 사유 참고)." }
}

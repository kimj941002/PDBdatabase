<#
  내 PC 앱을 인터넷 주소로 공유 (무료, Cloudflare Tunnel). 접속하려면 APP_PASSWORD 가 필요하다.

    임시 주소:  powershell -ExecutionPolicy Bypass -File ops\share_from_pc.ps1
    고정 도메인: 위 명령에 -NamedTunnel pdb  (~/.cloudflared/config.yml 의 service 는 http://localhost:8060)

  사전 설치:  winget install Cloudflare.cloudflared
  이 창을 닫거나 Ctrl+C 를 누르면 공유가 끝난다. 나만 쓸 때는 start.bat 을 쓴다.
#>
param([string]$NamedTunnel = "", [int]$Port = 8060)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) { throw "cloudflared 가 없습니다: winget install Cloudflare.cloudflared" }

function Test-App { try { (Invoke-WebRequest "http://127.0.0.1:$Port/ping" -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 } catch { $false } }
if (Test-App) { throw "앱이 이미 실행 중입니다. start.bat 창을 먼저 닫으세요 (공유용은 비밀번호를 켜고 다시 시작해야 합니다)." }

# 패키지가 설치된 miniconda 파이썬을 먼저 쓴다 (없으면 PATH 의 python)
$conda = "$env:USERPROFILE\miniconda3"
if (Test-Path "$conda\python.exe") { $env:Path = "$conda;$conda\Library\bin;$conda\Scripts;$env:Path" }
$app = Start-Process python -ArgumentList "-X utf8 -m ops.serve --share --no-browser --port $Port" -WorkingDirectory $root -NoNewWindow -PassThru
try {
  while (-not (Test-App)) { if ($app.HasExited) { throw "앱이 시작되지 않았습니다. 위 메시지를 확인하세요." }; Start-Sleep 1 }
  Write-Host "[*] 아래에 나오는 https://....trycloudflare.com 주소와 비밀번호를 함께 알려주세요." -ForegroundColor Green
  if ($NamedTunnel) { cloudflared tunnel run $NamedTunnel } else { cloudflared tunnel --url "http://localhost:$Port" }
} finally {
  if (-not $app.HasExited) { Stop-Process -Id $app.Id -Force }
}

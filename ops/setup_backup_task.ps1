# 매일 자동 백업 등록 (내 문서 폴더의 PDB_backups 에 최근 14개 보관)
#   등록:  powershell -ExecutionPolicy Bypass -File ops\setup_backup_task.ps1
#   해제:  Unregister-ScheduledTask -TaskName "PDB backup" -Confirm:$false
# 백업이 매일 DB 에 접속하므로 Supabase 무료 프로젝트의 "7일 미사용 정지"도 함께 예방한다.
param([string]$At = "12:30", [int]$Keep = 14)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
# 패키지가 설치된 miniconda 파이썬을 먼저 쓴다 (없으면 PATH 의 python)
$conda = "$env:USERPROFILE\miniconda3"
if (Test-Path "$conda\python.exe") { $env:Path = "$conda;$conda\Library\bin;$conda\Scripts;$env:Path" }
$python = (Get-Command python).Source
if (-not (Test-Path (Join-Path $root ".secrets\secrets.toml"))) { throw "$root\.secrets\secrets.toml 이 없습니다. 앱을 쓰는 폴더에서 실행하세요." }
$out = Join-Path $env:USERPROFILE "PDB_backups"
New-Item -ItemType Directory -Force $out | Out-Null
$cmd = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; & '$python' -X utf8 -m ops.backup --keep $Keep *> '$out\last_run.log'; exit `$LASTEXITCODE"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $root `
  -Argument "-NoProfile -WindowStyle Hidden -Command `"$cmd`""
$trigger = New-ScheduledTaskTrigger -Daily -At $At
# PC 가 꺼져 있던 날은 켜진 뒤 바로 실행, 실패하면 10분 간격으로 3번 재시도
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 10) -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName "PDB backup" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Host "[OK] 매일 $At 자동 백업을 등록했습니다. 위치: $out"

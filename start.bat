@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -c "import reflex, uvicorn, pg8000, websockets, pypdf" 2>nul
if errorlevel 1 (
  echo [*] 처음 한 번 필요한 패키지를 설치합니다...
  python -m pip install -r requirements-reflex.txt
  if errorlevel 1 goto fail
)
python -X utf8 -m ops.serve %*
if errorlevel 1 goto fail
exit /b 0
:fail
echo.
echo [!] 실행하지 못했습니다. 위 메시지를 확인하세요.
pause
exit /b 1

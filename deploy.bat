@echo off
rem Reflex Cloud 배포: 더블클릭하면 이 폴더의 코드가 올라간다 (설정: cloud.yml, 안내: docs/OPERATE.md)
chcp 65001 >nul
cd /d "%~dp0"
rem 패키지가 설치된 miniconda 파이썬을 먼저 쓴다 (더블클릭하면 Microsoft Store 파이썬이 잡힘)
if exist "%USERPROFILE%\miniconda3\python.exe" set "PATH=%USERPROFILE%\miniconda3;%USERPROFILE%\miniconda3\Library\bin;%USERPROFILE%\miniconda3\Scripts;%PATH%"
python -X utf8 ops\make_env.py || goto fail
python -X utf8 -m reflex login || goto fail
python -X utf8 -m reflex deploy ^
  --exclude-from-backend prod.env ^
  --exclude-from-backend protein_api_cache.sqlite ^
  --exclude-from-backend uploaded_files ^
  --exclude-from-backend reflex.lock ^
  --exclude-from-backend docs || goto fail
echo.
echo [OK] 업로드가 끝났습니다. 서버 빌드가 끝나면 위 주소로 접속하세요.
pause
exit /b 0
:fail
echo.
echo [!] 배포하지 못했습니다. 위 메시지를 확인하세요.
pause
exit /b 1

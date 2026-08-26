@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "SERVICE_REUSED=0"
echo [Short Video Workflow] Checking local environment...
if not exist ".venv\Scripts\python.exe" goto missing_venv
where node >nul 2>nul
if errorlevel 1 goto missing_node
where ffmpeg >nul 2>nul
if errorlevel 1 goto missing_ffmpeg
".venv\Scripts\python.exe" -c "import fastapi,sqlalchemy,uvicorn,multipart,funasr,torch,torchaudio,httpx" >nul 2>nul
if errorlevel 1 goto missing_python_deps
if not exist "frontend\node_modules" goto missing_frontend_deps
if not exist "tools\crawlercli\node_modules\@rlwb\crawlercli\dist\main.js" goto crawler_missing
set "CRAWLERCLI_PROFILES_DIR=%CD%\backend\data\crawlercli\profiles"
set "CRAWLERCLI_LOG_DIR=%CD%\backend\data\crawlercli\logs"
set "CRAWLERCLI_ARTIFACTS_DIR=%CD%\backend\data\crawlercli\artifacts"
set "CRAWLERCLI_ACCOUNT_METADATA_DIR=%CD%\backend\data\crawlercli\accounts"
set "CRAWLERCLI_PROFILE_LOCKS_DIR=%CD%\backend\data\crawlercli\profile-locks"
set "CRAWLERCLI_START_LOCK_DIR=%CD%\backend\data\crawlercli\daemon-start.lock"
set "CRAWLERCLI_CONFIG_FILE=%CD%\backend\data\crawlercli\config.json"
echo [Short Video Workflow] Checking fast Douyin collector...
node "tools\crawlercli\node_modules\@rlwb\crawlercli\dist\main.js" doctor >nul 2>nul
if errorlevel 1 echo [Warning] Fast collector is not ready. The app will keep the legacy fallback available.
goto crawler_checked

:crawler_missing
echo [Warning] Fast collector is not installed. The legacy collector will remain available.

:crawler_checked

echo [Short Video Workflow] Checking DeepSeek configuration...
".venv\Scripts\python.exe" "scripts\configure_deepseek.py" --check >nul 2>nul
if not errorlevel 1 goto deepseek_ready
echo.
echo First launch requires a NEW DeepSeek API key.
echo The key stays in backend\.env. It is never stored in start.bat or sent to the browser.
echo.
".venv\Scripts\python.exe" "scripts\configure_deepseek.py"
if errorlevel 1 goto deepseek_config_failed

:deepseek_ready
echo [Short Video Workflow] Building frontend...
pushd frontend
call npm run build >nul
if errorlevel 1 goto frontend_build_failed
popd
powershell -NoProfile -Command "try { $r=Invoke-RestMethod 'http://127.0.0.1:8000/api/generation/status' -TimeoutSec 2; if ($r.project_persistence -eq 'sqlite-v1' -and $r.review_snapshot -eq $true) { exit 0 } } catch { }; exit 1" >nul 2>nul
if not errorlevel 1 goto service_already_running
powershell -NoProfile -Command "try { $r=Invoke-RestMethod 'http://127.0.0.1:8000/api/douyin/collector/status' -TimeoutSec 2; if ($null -ne $r.installed) { exit 0 } } catch { }; exit 1" >nul 2>nul
if not errorlevel 1 goto stale_workflow_service
powershell -NoProfile -Command "try { $c=New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1',8000); $c.Close(); exit 0 } catch { exit 1 }" >nul 2>nul
if not errorlevel 1 goto port_in_use
:start_backend
start "Workflow" cmd /k call scripts\start_backend.bat
echo [Short Video Workflow] Waiting for the local web service...
set /a tries=0
:wait_service
powershell -NoProfile -Command "Start-Sleep -Milliseconds 750" >nul
set /a tries+=1
powershell -NoProfile -Command "try { $r=Invoke-RestMethod 'http://127.0.0.1:8000/api/generation/status' -TimeoutSec 2; if ($null -ne $r.configured) { exit 0 } } catch { }; exit 1" >nul 2>nul
if not errorlevel 1 goto service_ready
if %tries% LSS 30 goto wait_service
echo Backend did not become ready within 30 seconds. Check the Workflow window.
goto failed
:service_already_running
set "SERVICE_REUSED=1"
goto service_ready
:stale_workflow_service
echo [Short Video Workflow] An older backend is running. Restarting it now...
powershell -NoProfile -Command "$connection=Get-NetTCPConnection -State Listen -LocalAddress 127.0.0.1 -LocalPort 8000 -ErrorAction SilentlyContinue | Select-Object -First 1; if (-not $connection) { exit 1 }; $process=Get-Process -Id $connection.OwningProcess -ErrorAction SilentlyContinue; if (-not $process) { exit 1 }; Stop-Process -Id $process.Id -Force; Start-Sleep -Milliseconds 800; exit 0" >nul 2>nul
if errorlevel 1 goto stale_restart_failed
goto start_backend
:service_ready
if /i "%WORKFLOW_NO_BROWSER%"=="1" goto browser_skipped
start "" http://127.0.0.1:8000
:browser_skipped
if "%SERVICE_REUSED%"=="1" echo Service is already running; reused the existing backend.
echo Service started: http://127.0.0.1:8000
if "%SERVICE_REUSED%"=="0" echo Close the Workflow window to stop the service.
exit /b 0

:port_in_use
echo Port 8000 is already occupied by another program.
echo Close that program, then double-click start.bat again.
goto failed
:stale_restart_failed
echo The older Workflow backend could not be stopped automatically.
echo Close the old Workflow window, then double-click start.bat again.
goto failed

:missing_venv
echo Project Python environment is missing: .venv
goto failed
:missing_node
echo Node.js was not found.
goto failed
:missing_ffmpeg
echo FFmpeg was not found.
goto failed
:missing_python_deps
echo Python or ASR dependencies are missing from .venv.
goto failed
:missing_frontend_deps
echo Frontend dependencies are missing: frontend\node_modules
goto failed
:frontend_build_failed
popd
echo Frontend build failed. See the messages above.
goto failed
:deepseek_config_failed
echo DeepSeek configuration was not completed. Start was cancelled safely.
:failed
pause
exit /b 1

@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "ZCODE_DATA_BASE_DIR=%~dp0..\.profile"
call Start.cmd
set "BT_START_EXIT=%ERRORLEVEL%"
popd
exit /b %BT_START_EXIT%

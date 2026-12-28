@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul

set "BT_PWSH="
for %%P in (pwsh.exe) do set "BT_PWSH=%%~$PATH:P"
if not defined BT_PWSH if exist "%ProgramFiles%\PowerShell\7\pwsh.exe" set "BT_PWSH=%ProgramFiles%\PowerShell\7\pwsh.exe"
if not defined BT_PWSH (
    for /f "delims=" %%P in ('%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -Command "Get-AppxPackage -Name OpenAI.CodexPrimaryRuntime* -PackageTypeFilter Main,Framework,Optional | Sort-Object Version -Descending | ForEach-Object { Join-Path $_.InstallLocation 'dependencies\native\powershell\pwsh.exe' } | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1"') do set "BT_PWSH=%%P"
)
if not defined BT_PWSH (
    echo PowerShell 7.4 or newer is required. Install PowerShell 7 and run this file again.
    pause
    exit /b 1
)

pushd "%~dp0" || exit /b 1
"%BT_PWSH%" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build-dev.ps1" %*
set "BT_BUILD_EXIT=%ERRORLEVEL%"
popd

echo.
if not "%BT_BUILD_EXIT%"=="0" echo Build stopped. After fixing the error shown above, double-click this file again.
pause
exit /b %BT_BUILD_EXIT%

@echo off
rem Work on Voix Studio: `dev` opens the app with stand-in engines, `dev check` runs every check. See CONTRIBUTING.md.
setlocal
call :path
for %%t in (uv:astral-sh.uv bun:Oven-sh.Bun) do for /f "tokens=1,2 delims=:" %%a in ("%%t") do (
  where %%a >nul 2>nul || (
    echo Installing %%a with winget...
    winget install --exact --id %%b --accept-source-agreements --accept-package-agreements || exit /b 1
  )
)
call :path
uv run "%~dp0scripts\dev.py" %*
exit /b %errorlevel%

:path
rem a window opened before an installation does not know the new programs
for /f "usebackq delims=" %%p in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%PATH%;%%p"
exit /b 0

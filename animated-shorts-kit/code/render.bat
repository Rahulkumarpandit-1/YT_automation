@echo off
rem Double-click (Windows) -> pick a video -> checks -> pick the LIGHT -> render on YOUR computer (fast).
rem Same steps as render.command (Mac). Old renders are never overwritten (new files get _b, _c, ...).
setlocal EnableDelayedExpansion
cd /d "%~dp0"
where node >nul 2>nul || (echo Install Node.js LTS from https://nodejs.org, then run this again.& pause & exit /b 1)
if not exist node_modules\remotion\ (
  echo First run: installing, this takes a few minutes...
  call npm install || (echo npm install failed.& pause & exit /b 1)
)
set n=0
echo Videos:
for /d %%D in (src\videos\*) do (
  set "nm=%%~nxD"
  if not "!nm:~0,1!"=="_" (set /a n+=1 & set "V!n!=%%~nxD" & echo   !n!^) %%~nxD)
)
set k=!n!
if !n! gtr 1 set /p k=Which video? [!n!]
if "!k!"=="" set k=!n!
set "VIDEO=!V%k%!"
echo == checks for %VIDEO% ==
call npx tsx --tsconfig src\videos\%VIDEO%\tsconfig.json src\engine\check\gates.ts || (echo CHECKS FAILED - send this window to Claude.& pause & exit /b 1)
echo LIGHT:  1^) Lite  (soft premium light + colour)   2^) Full  (Lite + face shading + brush line weight)   3^) Both (to compare)
set /p lk=Choose 1, 2 or 3:
set "LOOKS=lite"
if "%lk%"=="2" set "LOOKS=full"
if "%lk%"=="3" set "LOOKS=lite full"
echo SIZE:  1^) Preview (540x960, fast)   2^) Full HD (1080x1920)
set /p c=Choose 1 or 2:
set "COMP=Preview" & set "SUF=preview"
if "%c%"=="2" (set "COMP=Video" & set "SUF=full")
if not exist out mkdir out
for %%L in (%LOOKS%) do call :render %%L
start "" out
echo Done.
pause
exit /b 0

:render
set "REMOTION_LOOK=%1"
set "F=out\%VIDEO%_%1_%SUF%.mp4"
for %%x in (b c d e f g h i j k) do if exist "!F!" set "F=out\%VIDEO%_%1_%SUF%_%%x.mp4"
echo == rendering !F! ==
call npx remotion render src\index.ts %COMP% "!F!" --codec h264 --concurrency=1 --timeout=300000 && echo Saved: !F!
exit /b 0

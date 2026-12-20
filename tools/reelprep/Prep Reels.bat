@echo off
title Noggix ReelPrep
cd /d "%~dp0"

set "PY=C:\Users\aliih\AppData\Local\Python\pythoncore-3.11-64\python.exe"
if not exist "%PY%" set "PY=py"

if not exist "ffmpeg\bin\ffmpeg.exe" (
  echo First run: downloading the video tool ffmpeg, about 100 MB, one time only...
  curl -L --fail -o ffmpeg.zip https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip || goto :fail
  if exist ffmpeg_tmp rmdir /s /q ffmpeg_tmp
  mkdir ffmpeg_tmp
  tar -xf ffmpeg.zip -C ffmpeg_tmp || goto :fail
  for /d %%D in (ffmpeg_tmp\ffmpeg-*) do move "%%D" ffmpeg >nul
  rmdir /s /q ffmpeg_tmp
  del ffmpeg.zip
)

if not exist "env\Scripts\python.exe" (
  echo First run: installing the caption tools, a few minutes, one time only...
  "%PY%" -m venv env || goto :fail
  env\Scripts\python -m pip install --upgrade pip >nul
  env\Scripts\python -m pip install faster-whisper || goto :fail
)

echo.
env\Scripts\python reelprep.py
echo.
if exist "2 - Ready to post\*.mp4" start "" "2 - Ready to post"
pause
exit /b

:fail
echo.
echo Setup did not finish. Check the internet connection and run Prep Reels.bat again.
pause

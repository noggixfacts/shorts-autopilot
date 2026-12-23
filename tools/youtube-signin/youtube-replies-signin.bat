@echo off
title Noggix Facts - YouTube sign-in for automatic replies
cd /d "%~dp0"
set "PY=C:\Users\aliih\AppData\Local\Programs\Python\Python314\python.exe"
if not exist "%PY%" set "PY=py"
"%PY%" youtube_replies_signin.py
echo.
pause

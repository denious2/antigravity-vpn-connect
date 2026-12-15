@echo off
cd /d "%~dp0"
python -I -B "%~dp0vpn_connect.py" -v %*
if errorlevel 1 (
    echo.
    pause
)

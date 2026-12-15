@echo off
cd /d "%~dp0"
python -I -B "%~dp0vpn_connect.py" --check %*
echo.
pause

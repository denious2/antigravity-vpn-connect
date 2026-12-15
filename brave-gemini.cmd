@echo off
set "BRAVE=C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
if not exist "%BRAVE%" (
    echo Brave not found: %BRAVE%
    pause
    exit /b 1
)
python -I -c "import socket, sys; s = socket.socket(); s.settimeout(1); rc = s.connect_ex(('127.0.0.1', 53139)); s.close(); sys.exit(0 if rc == 0 else 1)"
if errorlevel 1 (
    echo Proxy 127.0.0.1:53139 is not running. Start start.cmd first.
    pause
    exit /b 1
)
start "" "%BRAVE%" ^
  --user-data-dir="%~dp0brave-gemini-profile" ^
  --proxy-server="http://127.0.0.1:53139" ^
  --proxy-bypass-list="127.0.0.1;localhost;::1" ^
  --disable-quic ^
  --force-webrtc-ip-handling-policy=disable_non_proxied_udp ^
  "https://gemini.google.com/" %*

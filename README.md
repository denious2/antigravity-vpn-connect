# Antigravity VPN Connect для Windows (Happ)

Локальный HTTP `CONNECT`-прокси на `127.0.0.1:53139` с жёсткой привязкой к VPN-интерфейсу **Happ** (`Happ Tunnel`).

## Как работает защита (kill-switch)

- При каждом подключении скрипт через Windows API (`iphlpapi.dll`) проверяет, что адаптер **Happ** активен и маршрут по умолчанию (к `1.1.1.1` и к целевому IP) идёт именно через него.
- Исходящий TCP-сокет привязывается к индексу интерфейса Happ через Winsock `IP_UNICAST_IF` и к его локальному IPv4 через `bind()`.
- DNS-запросы (A-записи) идут по HTTPS (DoH к `1.1.1.1`, с резервом `1.0.0.1` и `8.8.8.8`) через тот же привязанный к Happ сокет, минуя системный DNS провайдера, и кэшируются в памяти на 30–300 секунд.
- Разрешены только `CONNECT <host>:443` на внешние IPv4-адреса. Остальное получает `403 Forbidden`.
- Если **Happ** выключен или оборвался, прокси мгновенно возвращает `502 Bad Gateway` и не выпускает трафик через Wi-Fi или Ethernet.

## Запуск

- Двойной клик по `start.cmd` или из терминала:

```powershell
python -I -B vpn_connect.py -v
```

- Однократная диагностика туннеля без запуска сервера (`check.cmd` или):

```powershell
python -I -B vpn_connect.py --check
```

- Отдельное изолированное окно **Brave** для `https://gemini.google.com/` (строго через `127.0.0.1:53139`, с отключённым QUIC и WebRTC UDP): двойной клик по `brave-gemini.cmd` при запущенном `start.cmd`. Профиль браузера хранится отдельно в `brave-gemini-profile\`.

Остановка прокси — `Ctrl+C` в окне консоли (или закрытие окна).

## Настройка в EasyCLIProxyAPI (CPA)

В настройках прокси CPA укажите:
- `proxy-url`: `http://127.0.0.1:53139`
- `proxy-override`: включён (`true`)

## Настройка в Zed (`agent_servers`)

В `settings.json` Zed внутри нужного агента добавьте блок `env`:

```json
"env": {
  "HTTPS_PROXY": "http://127.0.0.1:53139",
  "HTTP_PROXY": "http://127.0.0.1:53139",
  "https_proxy": "http://127.0.0.1:53139",
  "http_proxy": "http://127.0.0.1:53139",
  "NO_PROXY": "127.0.0.1,localhost,::1",
  "no_proxy": "127.0.0.1,localhost,::1"
}
```

## Проверка через curl

В отдельном терминале при запущенном прокси:

```powershell
curl.exe --proxy http://127.0.0.1:53139 --max-time 12 -sS -o NUL -w "CONNECT %{http_connect} | HTTP %{http_code}`n" https://daily-cloudcode-pa.googleapis.com/
```

Проверить внешний IP через прокси:

```powershell
curl.exe --proxy http://127.0.0.1:53139 --max-time 12 -sS https://api.ipify.org/
```

- **С включённым Happ:** ожидается `CONNECT 200` (код `HTTP 404` / `4xx` без авторизации — норма).
- **С выключенным Happ:** ожидается отказ `502` (никакого `CONNECT 200` быть не должно).

## Параметры запуска

- `--port 53139` — изменить локальный порт;
- `--adapter Happ` — имя сетевого интерфейса VPN (если отличается от `Happ`);
- `-v` / `--verbose` — показывать в консоли каждое подключение;
- `--check` — проверить доступность туннеля и DoH и выйти.

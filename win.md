# Установка и настройка Antigravity VPN Connect на Windows x64

Подробная инструкция по развёртыванию локального HTTP `CONNECT`-прокси с kill-switch для **Happ** на Windows и подключению к нему **Zed (`agy.exe`)**, **EasyCLIProxyAPI (CPA)** и изолированного окна **Brave**.

> **Важно о правилах Google.** Использование учётных данных Antigravity в стороннем ПО (например, CPA) может нарушать [правила Antigravity](https://antigravity.google/docs/faq/) и нести риск ограничений для аккаунта. Репозиторий не содержит бинарников, токенов и аккаунтов.

---

## Что даёт эта связка

```text
Zed (agy.exe) ───────────────────────────┐
EasyCLIProxyAPI (127.0.0.1:8317) ────────┼──► vpn_connect.py (127.0.0.1:53139) ──► Happ Tunnel ──► Интернет
Brave (изолированный профиль Gemini) ────┘
```

* **Жёсткий kill-switch на уровне сокета:** при каждом подключении `vpn_connect.py` проверяет через Windows API (`iphlpapi.dll`), что активный маршрут идёт через адаптер `Happ`, и привязывает исходящий сокет через Winsock `IP_UNICAST_IF` + `bind(vpn_ip)`. При обрыве или отключении Happ сразу возвращается `502 Bad Gateway` — утечка реального IP через Wi-Fi/Ethernet исключена.
* **DNS внутри VPN:** резолв A-записей идёт по HTTPS (DoH: `1.1.1.1` → резерв `1.0.0.1` → `8.8.8.8`) строго через привязанный к Happ сокет, с кэшем в памяти на 30–300 секунд.
* **Фильтрация трафика:** пропускаются только `CONNECT <host>:443` на внешние IPv4-адреса. Остальные порты получают `403`, локальные и частные сети (`127.0.0.1`, `192.168.x.x` и др.) — `502`.

---

## Требования

* Windows 10 / 11 (x64).
* **Python 3.10+** (внешние библиотеки `pip` не требуются).
* Установленный и настроенный клиент **Happ** (при подключении поднимает сетевой адаптер `Happ` / `Happ Tunnel`).
* Git (для клонирования репозитория).

---

## Шаг 1. Клонирование и проверка адаптера Happ

1. Склонируйте репозиторий в удобную папку:

```cmd
git clone https://github.com/denious2/antigravity-vpn-connect.git
cd antigravity-vpn-connect
```

2. Включите VPN в **Happ** и при желании проверьте в PowerShell, что адаптер `Happ` активен:

```powershell
Get-NetAdapter | Where-Object { $_.Status -eq 'Up' } | Select-Object Name, InterfaceDescription, ifIndex
```

Скрипт определяет `ifIndex` и локальный IPv4 адаптера `Happ` автоматически (вручную ничего прописывать не нужно). Если ваш VPN-адаптер называется иначе, передайте его имя флагом `--adapter "ИмяАдаптера"`.

---

## Шаг 2. Запуск и проверка kill-switch

1. **Быстрая однократная диагностика** (без запуска сервера) — двойной клик по `check.cmd` или:

```powershell
python -I -B vpn_connect.py --check
```

Ожидается три строки `OK`: обнаружен адаптер `Happ`, сработал DoH через туннель и установлено TCP-соединение на порт `443`.

2. **Запуск прокси** — двойной клик по `start.cmd` или:

```powershell
python -I -B vpn_connect.py -v
```

Окно консоли нужно оставить открытым на время работы (остановка — `Ctrl+C`). При попытке запустить второй экземпляр сработает защита `SO_EXCLUSIVEADDRUSE` (`WinError 10048`) — дубликаты порта исключены.

3. **Боевая проверка с включённым и выключенным Happ** (в отдельном окне `cmd` или PowerShell):

```powershell
curl.exe --proxy http://127.0.0.1:53139 --max-time 12 -sS -o NUL -w "CONNECT %{http_connect} | HTTP %{http_code}`n" https://daily-cloudcode-pa.googleapis.com/
curl.exe --proxy http://127.0.0.1:53139 --max-time 12 -sS https://api.ipify.org/
```

> **Примечание для PowerShell 5.1:** не добавляйте `--noproxy ""` — PowerShell 5.1 вырезает пустые кавычки, из-за чего `curl.exe` неверно разбирает аргументы.

* **Happ включён:** `CONNECT 200 | HTTP 404` (404 без авторизации — норма) и внешний IP вашего VPN.
* **Выключите Happ и повторите запрос к `api.ipify.org`:** должно вернуть `curl: (7) CONNECT tunnel failed, response 502` — реальный IP **не** показывается.
* **Включите Happ обратно:** следующий запрос снова вернёт IP VPN, перезапускать `start.cmd` не нужно.

---

## Шаг 3. Подключение Zed (`agy.exe acp`)

Если вы работаете в **Zed** через внешний агент Antigravity (`agy.exe acp`):

1. Откройте `%APPDATA%\Zed\settings.json`.
2. Внутри `agent_servers.Antigravity` добавьте блок `"env"`:

```json
"agent_servers": {
  "Antigravity": {
    "type": "custom",
    "command": "C:\\Users\\<USER>\\AppData\\Local\\agy\\bin\\agy.exe",
    "args": [
      "acp",
      "--add-dir",
      "D:\\Antigravity"
    ],
    "env": {
      "HTTPS_PROXY": "http://127.0.0.1:53139",
      "HTTP_PROXY": "http://127.0.0.1:53139",
      "https_proxy": "http://127.0.0.1:53139",
      "http_proxy": "http://127.0.0.1:53139",
      "NO_PROXY": "127.0.0.1,localhost,::1",
      "no_proxy": "127.0.0.1,localhost,::1"
    }
  }
}
```

3. **Перезапустите Zed** (при запущенном `start.cmd`).
4. Проверьте, что все внешние соединения `agy.exe` идут строго на `127.0.0.1:53139`:

```powershell
$pids = (Get-Process -Name '*agy*' -ErrorAction SilentlyContinue).Id
Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue |
    Where-Object { $pids -contains $_.OwningProcess } |
    Select-Object LocalAddress, LocalPort, RemoteAddress, RemotePort
```

В колонке `RemoteAddress:RemotePort` должно быть только `127.0.0.1:53139`, а в окне `start.cmd` при работе чата появятся строки `CONNECT ...googleapis.com:443 через Happ`.

*(При работе только через `agy.exe` в Zed установка EasyCLIProxyAPI не требуется.)*

---

## Шаг 4 (опционально). Установка и настройка EasyCLIProxyAPI (CPA)

Нужен, если вы хотите:
* подключить **встроенного агента Zed** (или другой OpenAI-совместимый клиент) к локальному API `http://127.0.0.1:8317/v1`;
* использовать пул из нескольких Google-аккаунтов;
* собрать отдельное десктопное приложение `Antigravity CPA.exe`.

### 4.1. Скачивание и проверка SHA-256

1. Скачайте релиз [EasyCLIProxyAPI v0.3.145](https://github.com/router-for-me/EasyCLIProxyAPI/releases/tag/v0.3.145) — файл `EasyCLIProxyAPI-v0.3.145-Windows-amd64.zip`.
2. Проверьте контрольную сумму SHA-256 (ожидается `275bd53c5fa8c2c51c556cafa5e3e1b6825db22f9af8e25bd08eda9ca41c9639`):

```powershell
python -c "import hashlib, sys; h = hashlib.sha256(open(r'EasyCLIProxyAPI-v0.3.145-Windows-amd64.zip', 'rb').read()).hexdigest(); print(h); sys.exit(0 if h == '275bd53c5fa8c2c51c556cafa5e3e1b6825db22f9af8e25bd08eda9ca41c9639' else 1)"
```

3. Распакуйте архив в отдельную папку (например, `D:\Antigravity\EasyCLIProxyAPI\`) и один раз запустите `EasyCLIProxyAPI.exe`, чтобы он распаковал ядро `cpa-core` и создал файлы конфигурации. Не отключайте Windows Defender и SmartScreen.

### 4.2. Привязка CPA к kill-switch (`127.0.0.1:53139`)

> **Важно:** пропишите прокси **до** прохождения OAuth, чтобы даже обмен токенов сразу пошёл через `Happ`. Не путайте исходящий прокси (`proxy-url`) с адресом самого сервера CPA (`server.host` / `server.port` должен остаться `127.0.0.1:8317`).

Закройте `EasyCLIProxyAPI.exe` (включая значок в трее) и проверьте два файла в папке программы:

1. В `config.toml`:
   ```toml
   host = "127.0.0.1"
   port = 8317
   allow-lan = false
   usage-statistics-enabled = true
   proxy-url = "http://127.0.0.1:53139"
   proxy-override = true
   ```
   *(По умолчанию в `config.toml` уже сгенерирован локальный `api-keys` — это локальный пароль для клиентов на вашем ПК, его можно оставить как есть. Если не нужен автозапуск CPA с Windows, установите `run-on-startup = false`.)*

2. В `cpa-core\config.yaml`:
   * в секции `server:` — `host: 127.0.0.1` и `port: 8317`;
   * в секции `requests:` — `proxy-url: "http://127.0.0.1:53139"`.

### 4.3. Запуск, OAuth и проверка

1. Убедитесь, что **Happ** включён и `start.cmd` запущен.
2. Запустите `EasyCLIProxyAPI.exe` и в разделе аккаунтов пройдите **Antigravity OAuth**.
3. В окне `start.cmd` должны появиться строки `CONNECT oauth2.googleapis.com:443`, `CONNECT www.googleapis.com:443` и `CONNECT daily-cloudcode-pa.googleapis.com:443` через `Happ`.
4. Проверьте, что порт `8317` слушает только `127.0.0.1` (не `0.0.0.0`):

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8317 | Select-Object LocalAddress, LocalPort, OwningProcess
```

После успешного OAuth каталог моделей доступен по адресу `http://127.0.0.1:8317/v1` (с вашим локальным `api-keys` из `config.toml`).

---

## Шаг 5 (опционально). Изолированное окно Brave для `gemini.google.com`

Скрипт `brave-gemini.cmd` открывает отдельное окно Brave с собственным профилем (`brave-gemini-profile\`), не затрагивая ваш основной браузер:

* проверяет, что `127.0.0.1:53139` запущен;
* направляет весь HTTPS-трафик окна на `--proxy-server="http://127.0.0.1:53139"`;
* отключает QUIC (`--disable-quic`) и WebRTC поверх не-проксируемого UDP (`--force-webrtc-ip-handling-policy=disable_non_proxied_udp`);
* открывает `https://gemini.google.com/`.

Папка `brave-gemini-profile\` содержит куки и сессии входа — она уже добавлена в `.gitignore` и не должна попадать в Git.

> **Если Google показывает «подозрительный трафик» с разными IP (`IP1 ≠ IP2`):** это означает, что выбранный VPN-сервер в Happ маршрутизирует `www.google.com` и `gemini.google.com` через разные выходные IP на своей стороне. Локальный прокси на это повлиять не может — выберите в Happ узел с единым выходным IP для всех доменов Google (либо используйте модели Gemini через API — `agy.exe` / CPA).

---

## Типовые ошибки и диагностика

| Симптом | Причина и решение |
|---|---|
| `WinError 10048` при запуске `start.cmd` | Прокси уже запущен в другом окне консоли (защита `SO_EXCLUSIVEADDRUSE`). Закройте дубликат. |
| `502 Bad Gateway` | Сработал kill-switch: Happ выключен, оборвался, либо маршрут к `1.1.1.1` идёт через Wi-Fi/Ethernet. Запустите `check.cmd`. |
| `403 Forbidden` | Попытка открыть не-HTTPS порт (прокси разрешает только `CONNECT *:443`). |
| Прокси работает, но `agy.exe` не виден в логе `start.cmd` | Перезапустите Zed после правки `settings.json`, чтобы процесс `agy.exe` подхватил `HTTPS_PROXY`. |
| В CPA не применяются настройки прокси | Закройте `EasyCLIProxyAPI.exe` полностью (включая трей) и проверьте `proxy-url` в `config.toml` и `cpa-core\config.yaml`. |

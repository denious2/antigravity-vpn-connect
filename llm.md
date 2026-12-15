# Установка Antigravity VPN Connect на Windows x64 с помощью ИИ-агента

**Сначала проверь ОС и архитектуру.** Инструкция предназначена только для **Windows 10/11 x64 (`AMD64`)**. Для macOS и Linux этот сценарий не предназначен.

Если пользователь дал ссылку на этот файл и попросил выполнить установку, выполни её на его Windows-машине через терминал и файловую систему. Если у тебя нет доступа к терминалу Windows, скажи об этом сразу и предложи открыть этот файл в локальном агенте.

**Результат по умолчанию** — развёрнутый локальный HTTP `CONNECT`-прокси `vpn_connect.py` на `127.0.0.1:53139` с жёсткой привязкой к интерфейсу **Happ** (`IP_UNICAST_IF` + `bind` + DoH внутри туннеля) и подтверждённый kill-switch. **Дополнения (шаги 4, 5 и 6) выполняй только по явной просьбе пользователя:**
* Шаг 4 — подключение **Zed (`agy.exe acp`)** к `http://127.0.0.1:53139`.
* Шаг 5 — установка и настройка **EasyCLIProxyAPI v0.3.145** через `http://127.0.0.1:53139`.
* Шаг 6 — настройка изолированного окна **Brave** (`brave-gemini.cmd`) для `https://gemini.google.com/`.

**Обязательные ограничения безопасности:**
* Не отключай Windows Defender и SmartScreen.
* Не выводи в чат или логи API-ключи, `management-secret-key`, токены OAuth, куки, профили браузера и личные данные.
* Перед правкой конфигов пользователя (`settings.json` Zed и др.) делай резервную копию.
* Не завершай чужие процессы и не отключай живой VPN пользователя без его явного согласия.
* Вход в Google OAuth, подтверждения в браузере и системные диалоги оставляй пользователю.

---

## 1. Получи проект

Если файл открыт внутри готового клона репозитория, работай в нём и проверь `git status`, не перезаписывая локальные изменения. Для новой установки выполни:

```cmd
git clone https://github.com/denious2/antigravity-vpn-connect.git
cd antigravity-vpn-connect
```

Прочитай [README.md](README.md), [win.md](win.md) и проверь код [vpn_connect.py](vpn_connect.py) перед запуском. Убедись, что `.gitignore` исключает `brave-gemini-profile/`, `__pycache__/` и логи.

---

## 2. Проверь Windows, Python, порты и Happ

Выполни в PowerShell:

```powershell
[System.Environment]::Is64BitOperatingSystem
$env:PROCESSOR_ARCHITECTURE
python --version
Get-NetAdapter | Where-Object { $_.Status -eq 'Up' } | Select-Object Name, InterfaceDescription, ifIndex | Format-Table -AutoSize
Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | Select-Object InterfaceAlias, ifIndex, NextHop, RouteMetric | Format-Table -AutoSize
Get-NetTCPConnection -State Listen -LocalPort 53139, 8317 -ErrorAction SilentlyContinue | Select-Object LocalAddress, LocalPort, OwningProcess | Format-Table -AutoSize
```

* Нужны Windows x64 (`AMD64`) и **Python 3.10+**. Зависимости из `pip` и `npm` не требуются.
* Проверь наличие активного адаптера `Happ` (`Happ Tunnel`) с более высоким приоритетом маршрута (меньшей `RouteMetric`), чем у Wi-Fi/Ethernet.
* Если VPN выключен, попроси пользователя включить **Happ**. Если адаптер VPN называется иначе, зафиксируй его имя для флага `--adapter`.
* Если порт `53139` уже занят — проверь владельца (`Get-Process -Id <PID>`). Если это уже запущенный экземпляр `vpn_connect.py`, не запускай второй дубликат.

---

## 3. Проверь прокси и kill-switch

1. Выполни однократную диагностику туннеля и DoH (без запуска сервера):

```powershell
python -I -B vpn_connect.py --check
```

Ожидается код выхода `0` и три строки `OK` (адаптер `Happ`, DoH через туннель, TCP 443).

2. Проверь срабатывание kill-switch без отключения живого VPN пользователя:

```powershell
python -I -B vpn_connect.py --check --adapter NonExistentVPN
```

Ожидается код выхода `1` и сообщение `ЗАБЛОКИРОВАНО (kill-switch)`.

3. **Запуск постоянного прокси.** Не оставляй долгоживущий `vpn_connect.py` внутри короткоживущего shell-вызова агента (многие агенты завершают дочерние процессы после выхода команды). Для локального автотеста подними временный экземпляр, проверь `curl.exe`, затем останови его и попроси пользователя запустить `start.cmd` двойным кликом (или в отдельном окне терминала).

4. Проверь живой запущенный прокси на `127.0.0.1:53139`:

```powershell
curl.exe --proxy http://127.0.0.1:53139 --max-time 12 -sS -o NUL -w "CONNECT %{http_connect} | HTTP %{http_code}`n" https://daily-cloudcode-pa.googleapis.com/
curl.exe --proxy http://127.0.0.1:53139 --max-time 12 -sS https://api.ipify.org/
```

> **Особенность PowerShell 5.1:** не передавай `--noproxy ""` в `curl.exe` — пустые кавычки удаляются парсером PowerShell 5.1 и ломают разбор флага `--proxy`.

Ожидается `CONNECT 200 | HTTP 404` (404 без авторизации — норма) и внешний IP VPN-сервера. Дополнительно предложи пользователю при желании выключить Happ на пару секунд и повторить `curl.exe` к `api.ipify.org` — должен вернуться `curl: (7) CONNECT tunnel failed, response 502`.

Если дополнения не запрошены, переходи к шагу 7.

---

## 4. Только по запросу — подключение Zed (`agy.exe acp`)

1. Проверь наличие `%APPDATA%\Zed\settings.json`. Сохрани резервную копию (например, `settings.json.bak`) перед правкой.
2. Найди секцию `agent_servers.Antigravity` (команда `agy.exe` с аргументом `acp`). Добавь внутрь неё блок `"env"`, сохраняя синтаксис JSONC и все существующие параметры:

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

3. Попроси пользователя **перезапустить Zed** при запущенном `start.cmd`.
4. После перезапуска проверь активные TCP-соединения `agy.exe`:

```powershell
$pids = (Get-Process -Name '*agy*' -ErrorAction SilentlyContinue).Id
Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue |
    Where-Object { $pids -contains $_.OwningProcess } |
    Select-Object LocalAddress, LocalPort, RemoteAddress, RemotePort | Format-Table -AutoSize
```

Все внешние соединения `agy.exe` должны идти исключительно на `127.0.0.1:53139`.

---

## 5. Только по запросу — установка EasyCLIProxyAPI v0.3.145

Предупреди пользователя о [правилах Google Antigravity](https://antigravity.google/docs/faq/) и риске ограничений при использовании стороннего ПО.

1. Скачай `EasyCLIProxyAPI-v0.3.145-Windows-amd64.zip` из [релиза v0.3.145](https://github.com/router-for-me/EasyCLIProxyAPI/releases/tag/v0.3.145) (если прокси `127.0.0.1:53139` запущен — качай через `--proxy http://127.0.0.1:53139`).
2. Проверь SHA-256 через Python `hashlib` (надежнее, чем `Get-FileHash` в урезанных окружениях PowerShell). Ожидаемый хеш:
   `275bd53c5fa8c2c51c556cafa5e3e1b6825db22f9af8e25bd08eda9ca41c9639`
   При несовпадении немедленно удали архив и останови установку.
3. Распакуй содержимое в отдельную папку пользователя (убери лишнюю вложенную папку, чтобы `EasyCLIProxyAPI.exe` лежал в корне выбранного каталога) и удали временный ZIP.
4. Попроси пользователя запустить `EasyCLIProxyAPI.exe` вручную (чтобы он без обрыва завершил распаковку `cpa-core`), а затем **полностью закрыть** его (включая значок в трее). Если в `cpa-core` остались недораспакованные `cpa-core.staging` или `.cli-proxy-api.exe.replace.*` — удали их перед повторным запуском.
5. Убедись, что процессы `EasyCLIProxyAPI` и `cli-proxy-api` не запущены, и пропиши прокси **до** OAuth:
   * в `config.toml`:
     * `host = "127.0.0.1"`, `port = 8317`, `allow-lan = false`;
     * `usage-statistics-enabled = true`;
     * `proxy-url = "http://127.0.0.1:53139"`, `proxy-override = true`;
     * локальный `api-keys` должен оставаться непустым (не выводи его значение).
   * в `cpa-core\config.yaml`:
     * в `server:` — `host: 127.0.0.1`, `port: 8317` (не путать с исходящим прокси!);
     * в `requests:` — `proxy-url: "http://127.0.0.1:53139"`.
6. Попроси пользователя снова запустить `EasyCLIProxyAPI.exe` при работающем `start.cmd` и пройти **Antigravity OAuth** в браузере.
7. Проверь, что ядро CPA слушает **только `127.0.0.1:8317`** (не `0.0.0.0` и не `::`), а в логе `start.cmd` появились подключения к `oauth2.googleapis.com` и `daily-cloudcode-pa.googleapis.com` через `Happ`.

---

## 6. Только по запросу — изолированное окно Brave (`brave-gemini.cmd`)

1. Проверь путь к `brave.exe` (`C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe`, `Program Files (x86)` или `%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe`).
2. При необходимости обнови путь в [brave-gemini.cmd](brave-gemini.cmd). **Важно для Windows `cmd.exe`:** сохраняй все `.cmd`-файлы строго с переносами строк **`CRLF` (`\r\n`)** и только в **ASCII** (не добавляй `chcp 65001` внутрь UTF-8 `.cmd` с `LF` и не используй флаг `--host-resolver-rules`, вызывающий баннер предупреждения в Chromium).
3. Убедись, что `brave-gemini-profile/` указан в `.gitignore`.
4. Попроси пользователя запустить `brave-gemini.cmd` при открытом `start.cmd`. Предупреди, что если сервер VPN в Happ выпускает `www.google.com` и `gemini.google.com` с разных IP (`IP1 ≠ IP2`), Google может блокировать веб-страницу — это ограничение самого VPN-узла.

---

## 7. Итоговый отчёт

Сообщи пользователю:
* версию Python, статус и имя адаптера Happ, адреса и владельцев портов `53139` (и `8317`, если устанавливался CPA);
* результаты `--check`, имитации kill-switch и `curl.exe`;
* какие опциональные шаги выполнены (Zed, EasyCLIProxyAPI, Brave) и пути к созданным файлам/бэкапам;
* что подтверждено автоматически, а что осталось проверить вручную (например, боевой тест с временным отключением Happ).

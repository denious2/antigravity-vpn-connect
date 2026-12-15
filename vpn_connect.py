#!/usr/bin/env python3
"""Локальный HTTP CONNECT-прокси для Windows с жёсткой привязкой к VPN-интерфейсу Happ.

Принимает только HTTPS-туннели (порт 443) на 127.0.0.1:53139.
Привязывает исходящие IPv4-сокеты и DNS-запросы (DoH к 1.1.1.1) исключительно к
интерфейсу Happ Tunnel через Winsock IP_UNICAST_IF + bind(vpn_ip).
При обрыве или отключении VPN сразу возвращает 502 Bad Gateway без утечки на Wi-Fi/Ethernet.
"""

import argparse
import contextlib
import ctypes
from ctypes import wintypes
import datetime
import http.client
import ipaddress
import json
import re
import select
import socket
import socketserver
import ssl
import struct
import sys
import threading
import time

if sys.platform != "win32":
    raise SystemExit("Этот скрипт предназначен только для Windows.")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 53139
DEFAULT_ADAPTER = "Happ"
DEFAULT_MAX_CONNECTIONS = 128

IP_UNICAST_IF = 31  # Winsock2 IPPROTO_IP: 4-byte ifIndex в сетевом порядке байт
IF_OPER_STATUS_UP = 1
ERROR_BUFFER_OVERFLOW = 111
GAA_FLAG_SKIP_ANYCAST = 0x0002
GAA_FLAG_SKIP_MULTICAST = 0x0004
GAA_FLAG_SKIP_DNS_SERVER = 0x0008

TIMEOUT = 10
IDLE_TIMEOUT = 300
DNS_CACHE_MIN_TTL = 30
DNS_CACHE_MAX_TTL = 300
DOH_SERVER_IP = ipaddress.IPv4Address("1.1.1.1")
DOH_ENDPOINTS = (
    (ipaddress.IPv4Address("1.1.1.1"), "cloudflare-dns.com", "/dns-query?name={host}&type=A"),
    (ipaddress.IPv4Address("1.0.0.1"), "cloudflare-dns.com", "/dns-query?name={host}&type=A"),
    (ipaddress.IPv4Address("8.8.8.8"), "dns.google", "/resolve?name={host}&type=A"),
)
TLS = ssl.create_default_context()
_DNS_CACHE: dict[tuple[str, int], tuple[float, list[ipaddress.IPv4Address]]] = {}
_DNS_CACHE_LOCK = threading.Lock()


class SOCKADDR_IN(ctypes.Structure):
    _fields_ = [
        ("sin_family", ctypes.c_ushort),
        ("sin_port", ctypes.c_ushort),
        ("sin_addr", ctypes.c_ubyte * 4),
        ("sin_zero", ctypes.c_char * 8),
    ]


class SOCKET_ADDRESS(ctypes.Structure):
    _fields_ = [
        ("lpSockaddr", ctypes.c_void_p),
        ("iSockaddrLength", ctypes.c_int),
    ]


class IP_ADAPTER_UNICAST_ADDRESS(ctypes.Structure):
    pass


IP_ADAPTER_UNICAST_ADDRESS._fields_ = [
    ("Length", ctypes.c_ulong),
    ("Flags", wintypes.DWORD),
    ("Next", ctypes.POINTER(IP_ADAPTER_UNICAST_ADDRESS)),
    ("Address", SOCKET_ADDRESS),
]


class IP_ADAPTER_ADDRESSES(ctypes.Structure):
    pass


IP_ADAPTER_ADDRESSES._fields_ = [
    ("Length", ctypes.c_ulong),
    ("IfIndex", wintypes.DWORD),
    ("Next", ctypes.POINTER(IP_ADAPTER_ADDRESSES)),
    ("AdapterName", ctypes.c_char_p),
    ("FirstUnicastAddress", ctypes.POINTER(IP_ADAPTER_UNICAST_ADDRESS)),
    ("FirstAnycastAddress", ctypes.c_void_p),
    ("FirstMulticastAddress", ctypes.c_void_p),
    ("FirstDnsServerAddress", ctypes.c_void_p),
    ("DnsSuffix", ctypes.c_wchar_p),
    ("Description", ctypes.c_wchar_p),
    ("FriendlyName", ctypes.c_wchar_p),
    ("PhysicalAddress", ctypes.c_ubyte * 8),
    ("PhysicalAddressLength", wintypes.DWORD),
    ("Flags", wintypes.DWORD),
    ("Mtu", wintypes.DWORD),
    ("IfType", wintypes.DWORD),
    ("OperStatus", ctypes.c_int),
]


_iphlpapi = ctypes.windll.iphlpapi
_iphlpapi.GetBestInterface.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
_iphlpapi.GetBestInterface.restype = wintypes.DWORD
_iphlpapi.GetAdaptersAddresses.argtypes = [
    ctypes.c_ulong,
    ctypes.c_ulong,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_ulong),
]
_iphlpapi.GetAdaptersAddresses.restype = ctypes.c_ulong


def best_interface_for(ip: ipaddress.IPv4Address) -> int:
    """Возвращает ifIndex интерфейса Windows, через который идёт маршрут к IPv4."""
    dest = struct.unpack("<I", ip.packed)[0]
    if_index = wintypes.DWORD(0)
    rc = _iphlpapi.GetBestInterface(dest, ctypes.byref(if_index))
    if rc != 0 or not if_index.value:
        raise OSError(f"Не удалось определить маршрут к {ip} (код {rc})")
    return int(if_index.value)


def iter_ipv4_adapters():
    """Перечисляет активные IPv4-адаптеры Windows через GetAdaptersAddresses."""
    flags = GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST | GAA_FLAG_SKIP_DNS_SERVER
    size = ctypes.c_ulong(16384)
    buf = None
    for _ in range(4):
        buf = ctypes.create_string_buffer(size.value)
        rc = _iphlpapi.GetAdaptersAddresses(socket.AF_INET, flags, None, buf, ctypes.byref(size))
        if rc == 0:
            break
        if rc != ERROR_BUFFER_OVERFLOW:
            raise OSError(f"GetAdaptersAddresses завершилась с кодом {rc}")
    else:
        raise OSError("Не удалось выделить буфер для GetAdaptersAddresses")

    adapters = []
    cur = ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_ADDRESSES))
    while cur:
        a = cur.contents
        ips = []
        u = a.FirstUnicastAddress
        while u:
            sa = u.contents.Address
            if sa.lpSockaddr and sa.iSockaddrLength >= ctypes.sizeof(SOCKADDR_IN):
                sin = ctypes.cast(sa.lpSockaddr, ctypes.POINTER(SOCKADDR_IN)).contents
                if sin.sin_family == socket.AF_INET:
                    ips.append(ipaddress.IPv4Address(bytes(sin.sin_addr)))
            u = u.contents.Next
        adapters.append(
            {
                "index": int(a.IfIndex),
                "status": int(a.OperStatus),
                "name": a.FriendlyName or "",
                "description": a.Description or "",
                "ips": ips,
            }
        )
        cur = a.Next
    return adapters


def is_vpn_adapter(adapter: dict, target_name: str) -> bool:
    """Проверяет, соответствует ли адаптер ожидаемому VPN-интерфейсу (по умолчанию Happ)."""
    needle = target_name.strip().lower()
    name = adapter["name"].strip().lower()
    desc = adapter["description"].strip().lower()
    if name == needle:
        return True
    if needle == "happ" and "happ tunnel" in desc:
        return True
    return False


def find_vpn_tunnel(target_name: str) -> tuple[int, str, str]:
    """Находит активный туннель VPN и проверяет, что маршрут к 1.1.1.1 идёт через него.

    Возвращает (if_index, ipv4_str, friendly_name).
    """
    best_idx = best_interface_for(DOH_SERVER_IP)
    for adapter in iter_ipv4_adapters():
        if adapter["index"] != best_idx:
            continue
        if adapter["status"] != IF_OPER_STATUS_UP:
            raise OSError(f"Интерфейс {adapter['name']!r} не активен")
        if not is_vpn_adapter(adapter, target_name):
            raise OSError(
                f"Маршрут к {DOH_SERVER_IP} идёт через {adapter['name']!r} "
                f"({adapter['description']!r}), а не через {target_name!r}"
            )
        for ip in adapter["ips"]:
            if not ip.is_link_local and not ip.is_loopback and not ip.is_unspecified:
                return adapter["index"], str(ip), adapter["name"]
        raise OSError(f"У интерфейса {adapter['name']!r} нет рабочего IPv4-адреса")
    raise OSError(f"Интерфейс VPN {target_name!r} не найден (best ifIndex={best_idx})")


def connect_vpn(ip: ipaddress.IPv4Address, if_index: int, vpn_ip: str) -> socket.socket:
    """Открывает TCP-соединение к внешнему IPv4:443 строго через интерфейс VPN."""
    if not isinstance(ip, ipaddress.IPv4Address) or not ip.is_global or ip.is_multicast:
        raise ValueError("Требуется внешний IPv4-адрес")
    if best_interface_for(ip) != if_index:
        raise OSError(f"Маршрут к {ip} идёт в обход VPN-интерфейса (ifIndex={if_index})")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(TIMEOUT)
        if not if_index:
            raise OSError("Нет индекса интерфейса VPN")
        # Привязка к интерфейсу (IP_UNICAST_IF) и локальному IP туннеля исключает утечку через Wi-Fi.
        sock.setsockopt(socket.IPPROTO_IP, IP_UNICAST_IF, struct.pack("!I", if_index))
        sock.bind((vpn_ip, 0))
        sock.connect((str(ip), 443))
        return sock
    except BaseException:
        sock.close()
        raise


def _query_doh_endpoint(
    host: str,
    if_index: int,
    vpn_ip: str,
    doh_ip: ipaddress.IPv4Address,
    doh_hostname: str,
    path_template: str,
) -> tuple[list[ipaddress.IPv4Address], int]:
    path = path_template.format(host=host)
    with connect_vpn(doh_ip, if_index, vpn_ip) as raw:
        with TLS.wrap_socket(raw, server_hostname=doh_hostname) as conn:
            conn.sendall(
                (
                    f"GET {path} HTTP/1.1\r\n"
                    f"Host: {doh_hostname}\r\n"
                    "Accept: application/dns-json\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii")
            )
            response = http.client.HTTPResponse(conn)
            response.begin()
            if response.status != 200:
                raise OSError(f"Ошибка DoH {doh_ip} через VPN (HTTP {response.status})")
            answer = json.loads(response.read(65536))

    records = [rr for rr in answer.get("Answer", []) if rr.get("type") == 1]
    addrs = [ipaddress.IPv4Address(rr["data"]) for rr in records]
    ttls = [int(rr["TTL"]) for rr in records if isinstance(rr.get("TTL"), int)]
    ttl = min(ttls) if ttls else DNS_CACHE_MIN_TTL
    ttl = max(DNS_CACHE_MIN_TTL, min(DNS_CACHE_MAX_TTL, ttl))
    return addrs, ttl


def resolve_doh(host: str, if_index: int, vpn_ip: str) -> list[ipaddress.IPv4Address]:
    """Резолвит IPv4 A-записи через DoH строго внутри VPN-туннеля (с кэшем и резервными серверами)."""
    try:
        addr = ipaddress.ip_address(host)
        if not isinstance(addr, ipaddress.IPv4Address):
            raise ValueError("Поддерживается только IPv4")
        return [addr]
    except ValueError:
        pass
    if not re.fullmatch(r"[a-zA-Z0-9.-]{1,253}", host):
        raise ValueError("Некорректное имя хоста")

    cache_key = (host.lower(), if_index)
    now = time.monotonic()
    with _DNS_CACHE_LOCK:
        cached = _DNS_CACHE.get(cache_key)
        if cached and cached[0] > now:
            return list(cached[1])

    last_err: Exception | None = None
    for doh_ip, doh_hostname, path_template in DOH_ENDPOINTS:
        try:
            addrs, ttl = _query_doh_endpoint(host, if_index, vpn_ip, doh_ip, doh_hostname, path_template)
            if addrs:
                with _DNS_CACHE_LOCK:
                    _DNS_CACHE[cache_key] = (time.monotonic() + ttl, addrs)
                return addrs
            last_err = OSError(f"DoH {doh_ip} не вернул A-записей для {host}")
        except (OSError, ValueError, http.client.HTTPException) as exc:
            last_err = exc
            # Если маршрут уже не идёт через Happ, сразу прекращаем (kill-switch).
            if best_interface_for(DOH_SERVER_IP) != if_index:
                raise
            continue

    if last_err is not None:
        raise last_err
    return []


def log(message: str, *, verbose: bool = True) -> None:
    if not verbose:
        return
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {message}", flush=True)


class Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        client = self.request
        client.settimeout(TIMEOUT)
        slots: threading.BoundedSemaphore = self.server.slots
        if not slots.acquire(blocking=False):
            with contextlib.suppress(OSError):
                client.sendall(b"HTTP/1.1 503 Service Unavailable\r\n\r\n")
            return
        try:
            self.forward(client)
        finally:
            slots.release()

    def forward(self, client: socket.socket) -> None:
        verbose: bool = self.server.verbose
        adapter_name: str = self.server.adapter_name
        host = "<unknown>"
        with contextlib.ExitStack() as stack:
            try:
                header = b""
                while b"\r\n\r\n" not in header:
                    chunk = client.recv(4096)
                    if not chunk or len(header) + len(chunk) > 16384:
                        return
                    header += chunk
                head, rest = header.split(b"\r\n\r\n", 1)
                match = re.fullmatch(
                    rb"CONNECT ([a-zA-Z0-9.-]+):443 HTTP/1\.[01]",
                    head.split(b"\r\n", 1)[0],
                )
                if not match:
                    client.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
                    log("403 Forbidden (разрешён только CONNECT *:443)", verbose=verbose)
                    return

                host = match[1].decode("ascii")
                if_index, vpn_ip, iface_name = find_vpn_tunnel(adapter_name)
                addrs = resolve_doh(host, if_index, vpn_ip)
                if not addrs:
                    raise OSError(f"Не найдено A-записей для {host}")

                for ip in addrs:
                    try:
                        peer = stack.enter_context(connect_vpn(ip, if_index, vpn_ip))
                        log(
                            f"CONNECT {host}:443 -> {ip} через {iface_name} ({vpn_ip})",
                            verbose=verbose,
                        )
                        break
                    except (OSError, ValueError):
                        continue
                else:
                    raise OSError(f"Не удалось подключиться к {host} через {iface_name}")
            except (OSError, ValueError, http.client.HTTPException) as exc:
                log(f"502 {host}:443 — {exc}", verbose=True)
                with contextlib.suppress(OSError):
                    client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                return

            try:
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                client.settimeout(IDLE_TIMEOUT)
                peer.settimeout(IDLE_TIMEOUT)
                if rest:
                    peer.sendall(rest)
                while True:
                    ready, _, _ = select.select([client, peer], [], [], IDLE_TIMEOUT)
                    if not ready:
                        return
                    for src in ready:
                        data = src.recv(65536)
                        if not data:
                            return
                        (peer if src is client else client).sendall(data)
            except OSError:
                return


class ProxyServer(socketserver.ThreadingTCPServer):
    # На Windows SO_REUSEADDR допускает перехват порта вторым процессом — отключаем.
    allow_reuse_address = False
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class,
        *,
        adapter_name: str,
        max_connections: int,
        verbose: bool,
    ) -> None:
        self.adapter_name = adapter_name
        self.slots = threading.BoundedSemaphore(max_connections)
        self.verbose = verbose
        super().__init__(server_address, handler_class)

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def run_check(adapter_name: str) -> int:
    """Однократная проверка туннеля и DoH без запуска сервера."""
    try:
        if_index, vpn_ip, iface_name = find_vpn_tunnel(adapter_name)
        print(f"OK: найден активный VPN-интерфейс {iface_name!r} (ifIndex={if_index}, IPv4={vpn_ip})")
        addrs = resolve_doh("daily-cloudcode-pa.googleapis.com", if_index, vpn_ip)
        if not addrs:
            print("ОШИБКА: DoH не вернул IPv4 для daily-cloudcode-pa.googleapis.com")
            return 1
        print(f"OK: DoH через {iface_name!r} работает (daily-cloudcode-pa.googleapis.com -> {addrs[0]})")
        with connect_vpn(addrs[0], if_index, vpn_ip) as s:
            print(f"OK: TCP 443 через {s.getsockname()[0]} -> {s.getpeername()[0]}:443 установлен")
        return 0
    except Exception as exc:
        print(f"ЗАБЛОКИРОВАНО (kill-switch): {exc}")
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Локальный HTTP CONNECT-прокси для Windows с kill-switch по интерфейсу Happ."
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Адрес прослушивания (по умолчанию {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Порт (по умолчанию {DEFAULT_PORT})")
    parser.add_argument(
        "--adapter",
        default=DEFAULT_ADAPTER,
        help=f"Имя сетевого адаптера VPN (по умолчанию {DEFAULT_ADAPTER})",
    )
    parser.add_argument(
        "--max-connections",
        type=int,
        default=DEFAULT_MAX_CONNECTIONS,
        help=f"Максимум одновременных туннелей (по умолчанию {DEFAULT_MAX_CONNECTIONS})",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Проверить туннель Happ и DNS через VPN и выйти",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Подробный лог каждого подключения")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.check:
        return run_check(args.adapter)

    try:
        if_index, vpn_ip, iface_name = find_vpn_tunnel(args.adapter)
        log(f"VPN активен: {iface_name} (ifIndex={if_index}, IPv4={vpn_ip})")
    except OSError as exc:
        log(f"Внимание: VPN сейчас не активен ({exc}). Запросы будут получать 502 до включения {args.adapter}.")

    try:
        server = ProxyServer(
            (args.host, args.port),
            Handler,
            adapter_name=args.adapter,
            max_connections=args.max_connections,
            verbose=args.verbose,
        )
    except OSError as exc:
        print(f"Не удалось открыть {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1

    with server:
        log(f"Прокси запущен на http://{args.host}:{args.port} (только {args.adapter}, порт 443). Остановка: Ctrl+C")
        try:
            server.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            log("Остановка прокси...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

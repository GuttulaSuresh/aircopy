"""Zero-config LAN discovery over mDNS/DNS-SD (``_aircopy._tcp.local.``).

Advertises: device id, name, platform and key fingerprint (never the key or
any clipboard data). Discovery is only a convenience: trust still requires
pairing, and transfers go only to paired devices.
"""
from __future__ import annotations

import logging
import socket
import threading
import time

log = logging.getLogger("aircopy.discovery")
SERVICE = "_aircopy._tcp.local."


def local_ipv4_addresses() -> list[str]:
    ips: list[str] = []
    try:
        import ifaddr

        for adapter in ifaddr.get_adapters():
            for ip in adapter.ips:
                if isinstance(ip.ip, str) and not ip.ip.startswith(("127.", "169.254.")):
                    ips.append(ip.ip)
    except Exception:
        pass
    if not ips:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))  # no packet is sent
            ips.append(s.getsockname()[0])
            s.close()
        except OSError:
            pass
    return ips or ["127.0.0.1"]


def primary_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return local_ipv4_addresses()[0]


class Discovery:
    def __init__(self, device_id: str, name: str, port: int, fingerprint: str, platform: str, on_change=None):
        self.device_id = device_id
        self.name = name
        self.port = port
        self.fingerprint = fingerprint
        self.platform = platform
        self.on_change = on_change or (lambda: None)
        self.found: dict[str, dict] = {}
        self._zc = None
        self._info = None
        self._browser = None
        self._lock = threading.Lock()
        self.error: str | None = None

    def start(self, advertise: bool = True) -> None:
        try:
            from zeroconf import IPVersion, ServiceBrowser, ServiceInfo, Zeroconf

            self._zc = Zeroconf(ip_version=IPVersion.V4Only)
            if advertise:
                self._info = ServiceInfo(
                    SERVICE,
                    f"{self.device_id}.{SERVICE}",
                    addresses=[socket.inet_aton(ip) for ip in local_ipv4_addresses()],
                    port=self.port,
                    properties={"id": self.device_id, "name": self.name[:60], "fp": self.fingerprint, "plat": self.platform, "v": "1"},
                    server=f"aircopy-{self.device_id}.local.",
                )
                self._zc.register_service(self._info, allow_name_change=True)
            self._browser = ServiceBrowser(self._zc, SERVICE, handlers=[self._on_service])
        except Exception as exc:  # e.g. multicast blocked
            self.error = str(exc)
            log.warning("mDNS discovery unavailable: %s", exc)

    def stop(self) -> None:
        if not self._zc:
            return
        try:
            if self._info:
                self._zc.unregister_service(self._info)
            self._zc.close()
        except Exception:
            pass

    def _on_service(self, zeroconf, service_type, name, state_change) -> None:
        from zeroconf import ServiceStateChange

        if state_change is ServiceStateChange.Removed:
            with self._lock:
                for k, v in list(self.found.items()):
                    if v.get("service") == name:
                        self.found.pop(k)
            self.on_change()
            return
        threading.Thread(target=self._resolve, args=(zeroconf, service_type, name), daemon=True).start()

    def _resolve(self, zeroconf, service_type, name) -> None:
        info = zeroconf.get_service_info(service_type, name, timeout=3000)
        if not info:
            return
        props = {k.decode(): (v.decode() if isinstance(v, bytes) else v) for k, v in (info.properties or {}).items()}
        dev_id = props.get("id")
        if not dev_id or dev_id == self.device_id:
            return
        addrs = info.parsed_addresses()
        with self._lock:
            self.found[dev_id] = {
                "device_id": dev_id,
                "name": props.get("name", dev_id),
                "platform": props.get("plat", ""),
                "fingerprint": props.get("fp", ""),
                "host": addrs[0] if addrs else "",
                "port": info.port,
                "service": name,
                "seen": time.time(),
            }
        self.on_change()

    def list(self) -> list[dict]:
        with self._lock:
            return [dict(v) for v in self.found.values()]

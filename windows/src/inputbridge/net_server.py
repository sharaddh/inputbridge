"""Single-phone, local-network TLS listener."""
from __future__ import annotations

import ipaddress
import secrets
import socket
import sys
import threading
import time
from typing import Callable

from inputbridge.identity import Identity, QR_LIFETIME, QR_VERSION
from inputbridge.protocol import (
    DEFAULT_PORT,
    HANDSHAKE_TIMEOUT,
    HEARTBEAT_TIMEOUT,
    ProtocolError,
    enrolled_credential,
    verify,
)
from inputbridge.transport import Link


class BridgeServer:
    def __init__(
        self,
        port: int = DEFAULT_PORT,
        token_hex: str = "",
        device_name: str = "Windows laptop",
        on_status: Callable[[str], None] | None = None,
        on_message: Callable[[dict], None] | None = None,
        on_state: Callable[[str], None] | None = None,
        *,
        host: str | None = None,
        identity: Identity | None = None,
        on_enrolled: Callable[[Identity, bytes], None] | None = None,
        timeout: float = HEARTBEAT_TIMEOUT,
    ) -> None:
        self.host = local_ip() if host is None else host
        self.port = port
        self.device_name = device_name
        self.on_status = on_status
        self.on_message = on_message
        self.on_state = on_state
        self.on_enrolled = on_enrolled
        self.timeout = timeout
        self.identity = identity or Identity.create()
        self._context = self.identity.server_context()
        self._token = bytes.fromhex(token_hex) if token_hex else b""
        if len(self._token) not in (0, 16, 32):
            raise ValueError("Invalid credential")
        self._expires = time.monotonic() + QR_LIFETIME
        self._lock = threading.RLock()
        self._listener: socket.socket | None = None
        self.hotspot = ""
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._link: Link | None = None
        self._candidates: set[Link] = set()
        self._last_rejection = 0.0

    @property
    def listening(self) -> bool:
        return self._listener is not None

    @property
    def connected(self) -> bool:
        link = self._link
        return link is not None and not link.closed.is_set()

    @property
    def paired(self) -> bool:
        return self.connected

    @property
    def enrolled(self) -> bool:
        return len(self._token) == 32

    @property
    def qr_remaining(self) -> float:
        return max(0.0, self._expires - time.monotonic()) if len(self._token) == 16 else 0.0

    def qr_payload(self) -> dict | None:
        with self._lock:
            if self.listening and self.qr_remaining:
                return self.identity.qr_payload(self.host, self.port, self._token, self.hotspot)
            return None

    def rotate(self) -> None:
        self._stop(graceful=True, replacement=secrets.token_bytes(16))

    def revoke(self) -> bool:
        """Return whether an enrollment completed before the listener closed."""
        return self._stop(graceful=True, replacement=b"")

    def start(self, hotspot: str = "") -> bool:
        with self._lock:
            return self._start(hotspot)

    def _start(self, hotspot: str) -> bool:
        if self.listening:
            return self.hotspot == hotspot
        if hotspot and (not is_lan_address(hotspot) or not is_lan_address(self.host)
                        or hotspot == self.host or not 1024 <= self.port <= 65535):
            self._status("Check the phone’s hotspot address and choose a port above 1023.")
            return False
        if not self.enrolled and not self.qr_remaining:
            self._status("Create a new QR to pair a phone.")
            return False
        if not is_lan_address(self.host) and self.host != "127.0.0.1":
            self._status("Connect to Wi-Fi or a phone hotspot first.")
            return False
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind((self.host, self.port))
            self.port = server.getsockname()[1]
            if not hotspot:
                server.listen(4)
                server.settimeout(0.25)
        except OSError:
            server.close()
            self._status("Cannot listen on this address. Check Wi-Fi and close other InputBridge windows.")
            return False
        self._listener = server
        self.hotspot = hotspot
        self._cancel = threading.Event()
        if hotspot:
            self._thread = threading.Thread(target=self._dial_hotspot,
                args=(server, self.host, hotspot, self.port, self._cancel), name="bridge-hotspot", daemon=True)
        else:
            self._thread = threading.Thread(target=self._accept, args=(server,), name="bridge-server", daemon=True)
        self._thread.start()
        self._state("listening")
        self._status(f"Connecting to the phone hotspot at {hotspot}:{self.port}" if hotspot
                     else f"Listening on {self.host}:{self.port}")
        return True

    def stop(self) -> None:
        self._stop()

    def _stop(self, *, expected: socket.socket | None = None, graceful: bool = False,
              replacement: bytes | None = None) -> bool:
        with self._lock:
            # A previous accept loop can finish after a new network was selected.
            # Check ownership and detach its thread in one critical section.
            if expected is not None and self._listener is not expected:
                return False
            server, self._listener = self._listener, None
            self._cancel.set()
            self.hotspot = ""
            thread, self._thread = self._thread, None
            link, self._link = self._link, None
            enrolled = self.enrolled
            if replacement is not None:
                self._token = replacement
                self._expires = time.monotonic() + QR_LIFETIME
            for candidate in self._candidates:
                candidate.interrupt()
            self._candidates.clear()
            if server or link:
                self._state("disconnected")
        if server:
            try:
                server.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            server.close()
        if link:
            if graceful and link.enqueue("disconnect", {}):
                link.closed.wait(0.2)
            link.interrupt()
        if thread and thread is not threading.current_thread():
            thread.join(timeout=0.5)
        return enrolled

    def send(self, msg_type: str, payload: dict | None = None) -> bool:
        link = self._link
        return link is not None and link.enqueue(msg_type, payload or {})

    def abort(self) -> None:
        link = self._link
        if link:
            link.interrupt()

    def disconnect(self) -> None:
        self._stop(graceful=True)

    def _peer(self, server: socket.socket, raw: socket.socket) -> Link | None:
        with self._lock:
            if self._listener is not server or self.connected or len(self._candidates) >= 4:
                raw.close()
                return None
            try:
                raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                tls = self._context.wrap_socket(raw, server_side=True, do_handshake_on_connect=False)
                link = Link(tls)
            except OSError:
                raw.close()
                return None
            self._candidates.add(link)
            return link

    def _dial_hotspot(self, server: socket.socket, host: str, phone: str, port: int, cancel: threading.Event) -> None:
        # The user explicitly selected this phone. Never try other peers or
        # change source interfaces. The desktop remains the TLS server.
        reconnect_until = time.monotonic() + 90
        try:
            while not cancel.is_set():
                with self._lock:
                    if self._listener is not server:
                        return
                    if self.enrolled and time.monotonic() >= reconnect_until:
                        self._status("Hotspot reconnect timed out. Choose Phone hotspot to try again.")
                        break
                    if not self.enrolled and not self.qr_remaining:
                        self._status("Hotspot QR expired. Choose Phone hotspot to create a new one.")
                        break
                try:
                    raw = socket.create_connection((phone, port), timeout=1, source_address=(host, 0))
                except OSError:
                    if cancel.wait(1.5):
                        return
                    continue
                link = self._peer(server, raw)
                if link is not None and self._handle(server, link):
                    reconnect_until = time.monotonic() + 90
                if cancel.wait(1):
                    break
        finally:
            self._stop(expected=server)

    def _accept(self, server: socket.socket) -> None:
        try:
            while True:
                with self._lock:
                    if self._listener is not server:
                        break
                    # Enrollment replaces the QR secret with a saved credential.
                    # Inspect both states in the same snapshot.
                    if not self.enrolled and not self.qr_remaining:
                        self._status("QR expired. Create a new code to pair.")
                        break
                try:
                    raw, address = server.accept()
                except TimeoutError:
                    continue
                if (not is_lan_address(address[0]) and address[0] != "127.0.0.1") or self.connected:
                    raw.close()
                    continue
                link = self._peer(server, raw)
                if link is not None:
                    threading.Thread(target=self._handle, args=(server, link), name="bridge-peer", daemon=True).start()
        except OSError:
            if self._listener is server:
                self._status("Listener stopped. Check the network and reconnect.")
        finally:
            self._stop(expected=server)

    def _authenticate(self, server: socket.socket, link: Link) -> bytes:
        deadline = time.monotonic() + HANDSHAKE_TIMEOUT
        link.sock.settimeout(HANDSHAKE_TIMEOUT)
        link.sock.do_handshake()
        link.write("hello", {"protocol": QR_VERSION}, None)
        obj = link.read_request(deadline)
        with self._lock:
            if self._listener is not server or self._link or link.closed.is_set():
                raise EOFError
            token = self._token
            result = verify(obj, token, link.session)
            if (not result.ok or obj["type"] != "pair_request" or obj["seq"] != 1
                    or type(obj["payload"].get("protocol")) is not int
                    or obj["payload"] != {"protocol": QR_VERSION}
                    or not (self.enrolled or self.qr_remaining)):
                code = "clock" if result.reason == "stale timestamp" else "rescan"
                link.write("error", {"code": code}, None)
                raise ProtocolError("pairing rejected")
            link.tracker.check(obj)
            enroll = len(token) == 16
            key = enrolled_credential(token, link.session) if enroll else token
            link.write("pair_approval", {"protocol": QR_VERSION, "enroll": enroll}, token)
            if enroll:
                self._token = key
                if self.on_enrolled:
                    try:
                        self.on_enrolled(self.identity, key)
                    except (ValueError, OSError):
                        self._status("Could not save the pairing. Scan a new QR next time.")
            self._candidates.discard(link)
            self._link = link
            self._state("connected")
            self._status("Phone authenticated. Input stays on this laptop until you switch.")
            return key

    def _handle(self, server: socket.socket, link: Link) -> bool:
        authenticated = False
        try:
            key = self._authenticate(server, link)
            authenticated = True
            link.serve(key, lambda obj: self._dispatch(link, obj), lambda: self.timeout, lambda: self.device_name)
        except (EOFError, OSError, ValueError, RecursionError) as exc:
            if link is self._link:
                if isinstance(exc, TimeoutError):
                    self._status("Phone stopped responding.")
                elif isinstance(exc, ProtocolError):
                    self._status("Invalid phone message. Connection closed.")
            elif isinstance(exc, ProtocolError) and time.monotonic() - self._last_rejection > 5:
                self._last_rejection = time.monotonic()
                self._status("Pairing rejected. Check both clocks and scan the current QR.")
        finally:
            link.close()
            with self._lock:
                self._candidates.discard(link)
                if self._link is link:
                    self._link = None
                    self._state("disconnected")
                    self._status("Phone disconnected. Reconnecting to the hotspot." if self.hotspot
                                 else "Phone disconnected. Listening for reconnection.")
        return authenticated

    def _dispatch(self, link: Link, obj: dict) -> None:
        with self._lock:
            if self._link is link and self.on_message:
                self.on_message(obj)

    def _state(self, state: str) -> None:
        if self.on_state:
            self.on_state(state)

    def _status(self, text: str) -> None:
        if self.on_status:
            self.on_status(text)


_LAN = tuple(ipaddress.ip_network(prefix) for prefix in
             ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"))


def is_lan_address(host: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(host)
        return any(addr in net for net in _LAN)
    except ipaddress.AddressValueError:
        return False


def local_addresses() -> list[str]:
    addresses: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            # Look up the default route without sending a packet.
            sock.connect(("192.0.2.1", 9))
            addresses.append(sock.getsockname()[0])
    except OSError:
        pass
    if sys.platform.startswith("linux"):
        import fcntl
        import struct
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                for _, name in socket.if_nameindex():
                    try:
                        request = struct.pack("256s", name.encode()[:15])
                        info = fcntl.ioctl(sock.fileno(), 0x8915, request)  # SIOCGIFADDR
                        addresses.append(socket.inet_ntoa(info[20:24]))
                    except OSError:
                        continue
        except OSError:
            pass
    else:
        try:
            addresses.extend(socket.gethostbyname_ex(socket.gethostname())[2])
        except OSError:
            pass
    return list(dict.fromkeys(host for host in addresses if is_lan_address(host)))


def local_ip() -> str:
    return next(iter(local_addresses()), "")


def hotspot_gateway(host: str) -> str:
    """Suggest the selected adapter's gateway. The user confirms before dialing."""
    if not is_lan_address(host):
        return ""
    try:
        if sys.platform.startswith("linux"):
            import fcntl
            import struct
            with open("/proc/net/route", encoding="ascii") as routes, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                for line in routes:
                    row = line.split()
                    if len(row) < 4 or row[1] != "00000000" or int(row[3], 16) & 3 != 3:
                        continue
                    try:
                        info = fcntl.ioctl(sock.fileno(), 0x8915, struct.pack("256s", row[0].encode()[:15]))
                    except OSError:
                        continue
                    if socket.inet_ntoa(info[20:24]) != host:
                        continue
                    gateway = socket.inet_ntoa(int(row[2], 16).to_bytes(4, sys.byteorder))
                    if gateway != host and is_lan_address(gateway):
                        return gateway
        elif sys.platform == "win32":
            import ctypes
            # GetBestRoute only reads the routing table. MIB_IPFORWARDROW
            # consists of 14 DWORDs with dwForwardNextHop at index 3.
            row = (ctypes.c_uint32 * 14)()
            best = ctypes.WinDLL("iphlpapi").GetBestRoute
            best.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
            best.restype = ctypes.c_uint32
            dest = int.from_bytes(socket.inet_aton("192.0.2.1"), sys.byteorder)
            source = int.from_bytes(socket.inet_aton(host), sys.byteorder)
            if best(dest, source, row) == 0:
                gateway = socket.inet_ntoa(row[3].to_bytes(4, sys.byteorder))
                if gateway != host and is_lan_address(gateway):
                    return gateway
    except (OSError, AttributeError, ValueError, OverflowError):
        pass
    return ""

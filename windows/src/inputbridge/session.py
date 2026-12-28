"""Own the LAN listener and the one paired identity across GUI actions."""
from __future__ import annotations

import sys
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable

from inputbridge.config import config_path
from inputbridge.identity import Identity, LinuxPairingStore, PairingStore
from inputbridge.net_server import BridgeServer, local_addresses


class DesktopSession:
    def __init__(self, cfg: dict, report: Callable[[str], None], store: PairingStore | None = None):
        self.report = report
        self.store = store or (
            PairingStore(config_path().with_name("pairing.bin")) if sys.platform == "win32"
            else LinuxPairingStore(config_path().with_name("pairing.id"))
        )
        self._storage = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pairing")
        self._deleting: Future | None = None
        self._renew = False
        self._renew_hotspot = ""
        self.warning = ""
        self.unreadable = False
        self.addresses = local_addresses()
        host = cfg["host"] if cfg["host"] in self.addresses else next(iter(self.addresses), "")
        try:
            saved = self.store.load()
        except (ValueError, OSError):
            self.unreadable = True
            self.warning = "Cannot open saved pairing. Unlock your keyring and restart, or replace the pairing."
            self.report(self.warning)
            saved = None
        self.server = BridgeServer(
            host=host, port=cfg["port"], device_name=cfg["device_name"],
            identity=saved[0] if saved else None, token_hex=saved[1].hex() if saved else "",
            on_status=report, timeout=cfg["connection_timeout"], on_enrolled=self._enrolled,
        )
        self._wanted = bool(cfg["auto_connect"]) and not self.unreadable

    @property
    def busy(self) -> bool:
        return self._deleting is not None

    def _enrolled(self, identity: Identity, key: bytes) -> None:
        # Secret Service may prompt for an unlock. A slow keyring must never
        # block the TLS worker or the input watchdog.
        self._storage.submit(self._save, identity, key)

    def _save(self, identity: Identity, key: bytes) -> None:
        try:
            self.store.save(identity, key)
        except (OSError, ValueError):
            self.warning = "Paired for this session only. Scan a fresh QR after restarting."
            self.report(self.warning)

    def start(self) -> None:
        if self._wanted:
            self.listen()

    def listen(self, hotspot: str = "") -> None:
        if self.unreadable or self.busy or self.server.connected:
            return
        self._wanted = True
        if not self.server.host:
            self.report("Connect to Wi-Fi or a phone hotspot to start pairing.")
            return
        if self.server.hotspot != hotspot:
            self.server.stop()
            if not self.server.enrolled:
                self.server.rotate()
        if not self.server.enrolled and not self.server.qr_remaining:
            self.server.rotate()
        if not self.server.start(hotspot):
            self._wanted = False

    def disconnect(self) -> None:
        self._wanted = False
        self.server.disconnect()
        if not self.server.enrolled:
            self.server.revoke()
        self.report("Listening stopped. Input is on this computer.")

    def forget(self, renew: bool = False) -> None:
        if self.busy:
            return
        self._wanted = False
        # revoke() serializes with approval, including its queued storage write.
        self._renew_hotspot = self.server.hotspot if renew else ""
        if self.server.revoke() or self.unreadable:
            self._renew = renew
            # Serializing storage operations prevents a slow enrollment write
            # from resurrecting a pairing after the user revoked it.
            self._deleting = self._storage.submit(self.store.clear)
        elif renew:
            self.listen(self._renew_hotspot)
        else:
            self.report("Pairing cancelled.")

    def poll(self) -> bool:
        if not self._deleting or not self._deleting.done():
            return False
        deletion, self._deleting = self._deleting, None
        try:
            removed = deletion.result()
        except (ValueError, OSError):
            self.unreadable = True
            self.warning = "Could not remove the saved pairing. Check storage permissions and try again."
            self.report(self.warning)
            return True
        self.warning = ("Pairing disabled. An old InputBridge item may remain in the keyring."
                        if removed is False else "")
        self.unreadable = False
        self.report("Pairing removed. Input is on this computer.")
        if self.warning:
            self.report(self.warning)
        if self._renew:
            self.listen(self._renew_hotspot)
        return True

    def networks(self, addresses: list[str], selected: str = "") -> None:
        self.addresses = addresses
        if self.busy or self.server.connected:
            return
        if selected not in addresses:
            selected = self.server.host if self.server.host in addresses else next(iter(addresses), "")
        if self.server.host == selected:
            return
        if self.server.listening:
            self.server.stop()
        if not self.server.enrolled:
            # Never move a still-readable pairing code to another network.
            self.server.revoke()
        self.server.host = selected
        if self._wanted:
            self.listen()

    def close(self) -> None:
        self.server.disconnect()
        self._storage.shutdown(wait=True)

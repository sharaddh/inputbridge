"""Pass the JVM fixture command as arguments. All sockets are loopback-only."""
import json
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "windows/src"))

from inputbridge.capture import Capture
from inputbridge.config import normalize_config
from inputbridge.controller import BridgeController
from inputbridge.net_server import BridgeServer
from inputbridge.routing_state import RoutingMode


class TestSource(Capture):
    """Synthetic, deterministic input. Never installs OS hooks."""

    running = False

    def start(self):
        self.running = True

    def stop(self):
        self.running = False
        self.clear_pending_input()

    def move(self, x):
        self._enqueue(self._route[2], dict(kind="pointer", action="move", x=x, y=0.5))

    def chord(self, *keys):
        for vk in keys:
            text = {69: "é", 65: "A" if 0xA0 in keys else "a"}.get(vk, "")
            assert self._process_key(vk, True, text=text)
        for vk in reversed(keys):
            assert self._process_key(vk, False)


def wait_until(predicate, reason, timeout=6):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise TimeoutError(reason)
        time.sleep(0.005)


def main():
    if not __debug__:
        raise RuntimeError("Run the integration checks without Python optimization")
    acks = []
    phases = []
    hotspot = sys.argv[1] == "--hotspot"
    if hotspot:
        sys.argv.pop(1)
    server = BridgeServer(host="10.254.213.41" if hotspot else "127.0.0.1",
                          port=27123 if hotspot else 0, device_name="Laptop / कार्यालय")
    controller = BridgeController(server, capture_factory=TestSource)
    controller.configure(normalize_config(dict(pointer_rate_hz=120, override_phone=True,
                                               middle_button_action="recents", scroll_sensitivity=1.25)))
    source = controller.capture
    dispatch = server.on_message

    def received(message):
        data = message["payload"]
        if message["type"] == "ack" and data["echoType"] == "input":
            acks.append((time.monotonic_ns() - data["tInputMonoNs"]) / 1e6)
        dispatch(message)

    server.on_message = received
    server.rotate()
    assert server.start("10.254.213.1" if hotspot else "")
    controller.start()
    proc = subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def read_phone():
        for line in proc.stdout:
            if line.startswith("phase "):
                phases.append(int(line.split()[-1]))
            else:
                print(line.rstrip())

    reader = threading.Thread(target=read_phone, daemon=True)
    reader.start()
    try:
        qr = server.qr_payload()
        if hotspot:
            assert "h" in qr and "a" not in qr
        else:
            # The direct test uses a private address for parsing and loopback for the socket.
            qr["a"] = f"192.168.255.255:{server.port}"
        proc.stdin.write(json.dumps(qr, separators=(",", ":")) + "\n")
        proc.stdin.close()
        for phase in (1, 2):
            wait_until(lambda: controller.capabilities, "Missing capabilities")
            assert controller.capabilities["deviceName"] == "Phone / téléphone"
            assert not server.qr_payload()
            assert source.routing() == (False, False)
            mode = RoutingMode.PHONE_BOTH if phase == 1 else RoutingMode.PHONE_KEYBOARD
            if phase == 1:
                # Enter through the same shortcut path as the operating system.
                assert not source._process_key(0xA0, True)
                assert source._process_key(0x14, True)
                assert source._process_key(0x14, False)
                assert not source._process_key(0xA0, False)
            else:
                assert not source._process_key(0xA0, True)
                assert source._process_key(0x14, True)
                assert source._process_key(0xC0, True)
                assert source._process_key(0xC0, False)
                assert source._process_key(0x14, False)
                assert not source._process_key(0xA0, False)
            wait_until(lambda: controller.sm.current == mode, "Route not acknowledged", 2)
            assert source.routing() == (True, phase == 1)
            if phase == 1:
                # Simulate three seconds of a 1 kHz mouse, much faster than the
                # display. Press and release at the final pixel without waiting.
                start = time.monotonic()
                for i in range(3000):
                    source.move(i / 3000)
                    time.sleep(max(0, start + (i + 1) / 1000 - time.monotonic()))
                for down in (True, False):
                    source._button("left", down, {"x": 1.0, "y": 0.0})
                for delta in (120, -120):
                    assert source._wheel(delta, False, {"x": 1.0, "y": 0.0})
                source.chord(0x14)
                source.chord(65)
                source.chord(0xA0, 65)
                source.chord(0x14)
                assert source.routing() == (True, True)
                for chord in [(0xA2, 67), (0xA2, 86), (0xA4, 9), (0x5B,)]:
                    source.chord(*chord)
            source.chord(69)
            wait_until(lambda: phase in phases, "Phone did not confirm input")
            if phase == 1:
                stats = controller.metrics()
                assert stats["dropped"] == 0 and stats["moves_captured"] == 3000
                print(f"3000 samples, {stats['moves_sent']} sent, {stats['moves_coalesced']} superseded, "
                      f"{stats['moves_per_second']}/s in last second, no FIFO overflow.")
                server.abort()
                wait_until(lambda: not controller.capabilities, "Input survived disconnect")
                assert source.routing() == (False, False)
        source.chord(0xA0, 0x14, 0xC0)
        assert controller.sm.current == RoutingMode.LAPTOP
        assert source.routing() == (False, False)
        server.disconnect()
        assert proc.wait(timeout=5) == 0
        reader.join(timeout=1)
        assert len(acks) > 5 and phases == [1, 2]
        print(f"Loopback input ACK median {statistics.median(acks):.2f} ms, "
              f"p95 {statistics.quantiles(acks, n=20, method='inclusive')[-1]:.2f} ms ({len(acks)} samples).")
    finally:
        controller.stop()
        server.stop()
        if proc.poll() is None:
            proc.terminate()
            proc.wait()
        proc.stdout.close()


if __name__ == "__main__":
    main()

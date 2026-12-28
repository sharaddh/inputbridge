import base64
import json
import socket
import ssl
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from cryptography.hazmat.primitives.serialization import Encoding

from inputbridge.capture import Capture
from inputbridge.controller import BridgeController
from inputbridge.identity import Identity, PairingStore
from inputbridge.net_server import BridgeServer, hotspot_gateway, is_lan_address
from inputbridge.protocol import (
    MAX_MESSAGE_BYTES, ProtocolError, decode_line, encode_line, enrolled_credential,
    make_message, verify,
)
from inputbridge.qrcode import make_matrix
from inputbridge.routing_state import RoutingMode
from inputbridge.transport import FrameBuffer

SECRET = bytes(range(16))


class Phone:
    def __init__(self, server, token=SECRET, identity=None):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        cert = (identity or server.identity).certificate
        context.load_verify_locations(cadata=cert.public_bytes(Encoding.PEM).decode())
        raw = socket.create_connection(("127.0.0.1", server.port), timeout=2)
        self.sock = context.wrap_socket(raw)
        self.reader = self.sock.makefile("rb")
        self.token = token
        self.seq = 0
        hello = self.read()
        assert hello["type"] == "hello"
        self.session = hello["sessionId"]

    def read(self):
        data = self.reader.readline(MAX_MESSAGE_BYTES)
        if not data:
            raise EOFError
        return decode_line(data, self.token)

    def send(self, msg_type, payload, seq=None):
        self.seq += 1
        obj = make_message(msg_type, payload, self.session, seq or self.seq, self.token)
        self.sock.sendall(encode_line(obj))
        return obj

    def pair(self):
        self.send("pair_request", {"protocol": 3})
        reply = self.read()
        assert reply["type"] == "pair_approval"
        assert verify(reply, self.token, self.session).ok
        assert reply["payload"] == {"protocol": 3, "enroll": len(self.token) == 16}
        assert self.token.hex() not in json.dumps(reply)
        if reply["payload"]["enroll"]:
            self.token = enrolled_credential(self.token, self.session)
        assert self.read()["type"] == "capabilities_request"
        return reply

    def close(self):
        self.reader.close()
        self.sock.close()


class TestTransport(unittest.TestCase):
    def setUp(self):
        self.disconnected = threading.Event()
        self.messages = []
        self.server = BridgeServer(
            host="127.0.0.1", port=0, token_hex=SECRET.hex(),
            on_state=lambda state: self.disconnected.set() if state == "disconnected" else None,
            on_message=self.messages.append,
        )
        self.addCleanup(self.server.stop)
        self.assertTrue(self.server.start())

    def phone(self, token=SECRET):
        peer = Phone(self.server, token)
        self.addCleanup(peer.close)
        return peer

    def test_qr_consumed_and_reconnect_without_reusing_qr(self):
        qr = self.server.qr_payload()
        self.assertEqual(base64.urlsafe_b64decode(qr["k"]), self.server.identity.pin + SECRET)
        phone = self.phone()
        phone.pair()
        self.assertIsNone(self.server.qr_payload())
        phone.send("disconnect", {})
        self.assertTrue(self.disconnected.wait(1))
        self.assertTrue(self.server.listening)
        old = self.phone()
        old.send("pair_request", {"protocol": 3})
        self.assertEqual(old.read()["type"], "error")
        new = self.phone(phone.token)
        self.assertNotEqual(phone.session, new.session)
        new.pair()

    def test_idle_socket_does_not_block_phone(self):
        idle = socket.create_connection(("127.0.0.1", self.server.port))
        self.addCleanup(idle.close)
        self.phone().pair()
        self.assertTrue(self.server.connected)

    def test_expired_qr_is_hidden_and_cannot_authenticate(self):
        phone = self.phone()
        self.server._expires = time.monotonic() - 1
        self.assertIsNone(self.server.qr_payload())
        try:
            phone.send("pair_request", {"protocol": 3})
            self.assertEqual(phone.read()["type"], "error")
        except (EOFError, OSError):
            pass  # The expiry check may already have closed the listener.
        self.assertTrue(self.disconnected.wait(1))
        self.assertFalse(self.server.enrolled)
        self.assertFalse(self.server.start())

    def test_wrong_certificate_rejected(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            Phone(self.server, identity=Identity.create())
        self.assertFalse(self.server.connected)

    def test_wrong_key_and_unsolicited_input_rejected(self):
        phone = self.phone(b"x" * 16)
        phone.send("pair_request", {"protocol": 3})
        self.assertEqual(phone.read()["type"], "error")
        self.assertFalse(self.server.paired)
        good = self.phone()
        good.pair()
        good.send("input", {"kind": "pointer"})
        self.assertTrue(self.disconnected.wait(1))
        self.assertEqual(self.messages, [])

    def test_replay_ends_session_and_server_keeps_listening(self):
        phone = self.phone()
        phone.pair()
        obj = phone.send("capabilities", {"capabilities": {"ime": True}})
        phone.sock.sendall(encode_line(obj))
        self.assertTrue(self.disconnected.wait(1))
        self.assertEqual(len(self.messages), 1)
        self.assertTrue(self.server.listening)

    def test_concurrent_sends_have_wire_sequence_order(self):
        phone = self.phone()
        phone.pair()
        threads = [threading.Thread(target=lambda: [
            self.server.send("input", {"kind": "key"}) for _ in range(20)
        ]) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        messages = [phone.read() for _ in range(80)]
        self.assertEqual([m["seq"] for m in messages], list(range(4, 84)))

    def test_rotation_disconnects_and_replaces_session(self):
        self.phone().pair()
        self.server.rotate()
        self.assertFalse(self.server.connected)
        self.assertTrue(self.server.start())
        self.assertIsNotNone(self.server.qr_payload())
        self.assertFalse(self.server.send("input", {}))

    def test_revoke_notifies_the_phone_and_detaches_late_accept_loop(self):
        phone = self.phone()
        phone.pair()
        old = self.server._listener
        self.assertTrue(self.server.revoke())
        self.assertEqual(phone.read()["type"], "disconnect")
        self.assertFalse(self.server.enrolled)
        self.server.rotate()
        self.assertTrue(self.server.start())
        self.disconnected.clear()
        self.server._stop(expected=old)
        self.assertFalse(self.disconnected.is_set())
        self.assertTrue(self.server.listening)
        self.assertTrue(self.server._thread.is_alive())
        self.assertIsNotNone(self.server.qr_payload())

    def test_unauthenticated_traffic_never_keeps_session_alive(self):
        phone = self.phone()
        phone.pair()
        phone.sock.sendall(encode_line(make_message("hello", {}, phone.session, 2, None)))
        self.assertTrue(self.disconnected.wait(1))

    def test_incomplete_frame_does_not_refresh_heartbeat(self):
        self.server.timeout = 0.2
        phone = self.phone()
        phone.pair()
        phone.sock.sendall(b'{"partial":')
        self.assertTrue(self.disconnected.wait(1.5))

    def test_unconfirmed_input_restores_control_over_real_tls(self):
        class SyntheticCapture(Capture):
            running = False

            def start(self):
                self.running = True

            def stop(self):
                self.running = False

        ready, active, returned = threading.Event(), threading.Event(), threading.Event()

        def changed(mode):
            if mode == RoutingMode.PHONE_KEYBOARD:
                active.set()
            elif mode == RoutingMode.LAPTOP and active.is_set():
                returned.set()

        ctrl = BridgeController(self.server, on_mode=changed, capture_factory=SyntheticCapture,
                                on_capabilities=lambda caps: ready.set() if caps else None)
        self.addCleanup(ctrl.stop)
        ctrl.start()
        phone = self.phone()
        phone.pair()
        phone.send("capabilities", {"capabilities": {"ime": True}})
        self.assertTrue(ready.wait(1))
        ctrl.set_mode(RoutingMode.PHONE_KEYBOARD)
        request = phone.read()
        self.assertEqual(request["type"], "mode")
        phone.send("ack", {"echoType": "mode", "accepted": True, "routeId": request["payload"]["routeId"]})
        self.assertTrue(active.wait(1))
        self.assertTrue(ctrl.capture._process_key(65, True, text="a"))
        self.assertEqual(phone.read()["type"], "input")
        # Leave TCP open without acknowledging the key. The shorter active
        # watchdog must restore input well before the 5-second idle timeout.
        self.assertTrue(returned.wait(3))
        self.assertEqual(ctrl.capture.routing(), (False, False))
        self.assertFalse(ctrl.capture._process_key(66, True, text="b"))
        self.assertTrue(self.server.listening)


class TestHotspot(unittest.TestCase):
    def test_hotspot_code_fits_and_preserves_both_network_addresses(self):
        payload = Identity.create().qr_payload("192.168.200.201", 65535, SECRET, "192.168.200.100")
        self.assertEqual(set(payload), {"v", "h", "k"})
        binary = base64.urlsafe_b64decode(payload["h"] + "==")
        self.assertEqual(binary, bytes((192, 168, 200, 201, 192, 168, 200, 100, 255, 255)))
        self.assertEqual(len(make_matrix(payload)), 37)

    def test_invalid_targets_cannot_trigger_a_dial(self):
        server = BridgeServer(host="10.10.1.100", token_hex=SECRET.hex())
        self.addCleanup(server.stop)
        with patch("inputbridge.net_server.socket.create_connection") as dial:
            for target in ("10.10.1.100", "8.8.8.8", "0.0.0.0", "127.0.0.1", "localhost", "bad ip"):
                self.assertFalse(server.start(target))
            server.port = 443
            self.assertFalse(server.start("10.10.1.1"))
            dial.assert_not_called()
        self.assertFalse(server.listening)
        self.assertIsNone(server.qr_payload())
        self.assertEqual(hotspot_gateway("127.0.0.1"), "")

    def test_hotspot_is_cancelled_on_rotation_and_does_not_accept_inbound(self):
        server = BridgeServer(host="10.10.1.100", port=27123, token_hex=SECRET.hex())
        self.addCleanup(server.stop)
        control = MagicMock()
        control.getsockname.return_value = ("10.10.1.100", 27123)
        started = threading.Event()

        def unavailable(*args, **kwargs):
            started.set()
            raise TimeoutError

        with patch("inputbridge.net_server.socket.socket", return_value=control), \
                patch("inputbridge.net_server.socket.create_connection", side_effect=unavailable) as dial:
            self.assertTrue(server.start("10.10.1.1"))
            self.assertTrue(started.wait(1))
            self.assertIn("h", server.qr_payload())
            thread = server._thread
            server.rotate()
            self.assertFalse(thread.is_alive())
            control.listen.assert_not_called()
            dial.assert_called_once_with(("10.10.1.1", 27123), timeout=1, source_address=("10.10.1.100", 0))
            self.assertFalse(server.listening)
            self.assertEqual(server.hotspot, "")


class TestFraming(unittest.TestCase):
    def test_fragmented_and_batched_frames(self):
        buf = FrameBuffer()
        self.assertEqual(buf.feed(b"one\ntw"), [b"one"])
        self.assertEqual(buf.feed(b"o\nthree\n"), [b"two", b"three"])
        with self.assertRaises(ProtocolError):
            buf.feed(b"X" * MAX_MESSAGE_BYTES)

    def test_plaintext_input_and_bad_types_rejected(self):
        for bad in (b'{"v":1,"type":"input"}', b'{"v":1,"type":[]}', b'{"v":1,"v":2}',
                    b'{"v":1,"type":"hello","sessionId":"s","seq":true,"ts":4,"payload":{}}'):
            with self.assertRaises(ProtocolError):
                decode_line(bad)
        with self.assertRaises(ProtocolError):
            make_message("input", {}, "s", 1, None)

    def test_qr_fits_largest_address_and_port(self):
        payload = Identity.create().qr_payload("192.168.255.255", 65535, SECRET)
        self.assertEqual(len(make_matrix(payload)), 37)
        self.assertTrue(is_lan_address("172.31.4.1"))
        for host in ("127.0.0.1", "0.0.0.0", "8.8.8.8", "172.32.0.1", "host.local"):
            self.assertFalse(is_lan_address(host))

    def test_store_round_trip_using_fake_os_protector(self):
        with TemporaryDirectory() as temp, patch("inputbridge.identity._dpapi", side_effect=lambda b, decrypt: b):
            store = PairingStore(Path(temp) / "key")
            identity = Identity.create()
            token = SECRET * 2
            store.save(identity, token)
            restored, key = store.load()
            self.assertEqual((restored.pin, key), (identity.pin, token))
            store.clear()
            self.assertIsNone(store.load())

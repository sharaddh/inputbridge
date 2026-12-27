import base64
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from inputbridge.config import normalize_config
from inputbridge.identity import Identity, LinuxPairingStore
from inputbridge.session import DesktopSession


class TestSession(unittest.TestCase):
    def setUp(self):
        self.notes = []
        self.store = Mock()
        self.store.load.return_value = None

    def session(self, auto=True, addresses=None):
        with patch("inputbridge.session.local_addresses", return_value=addresses or ["127.0.0.1"]):
            session = DesktopSession(normalize_config(dict(auto_connect=auto)), self.notes.append, self.store)
        session.server.port = 0
        self.addCleanup(session.close)
        return session

    def wait_for_delete(self, session):
        for _ in range(100):
            if session.poll():
                return
            time.sleep(0.01)
        self.fail("Storage did not finish")

    def test_no_qr_without_listener(self):
        session = self.session(auto=False)
        session.start()
        server = session.server
        self.assertFalse(server.listening)
        self.assertIsNone(server.qr_payload())
        session.listen()
        original = server.qr_payload()
        self.assertIsNotNone(original)
        session.disconnect()
        self.assertFalse(server.listening)
        self.assertIsNone(server.qr_payload())
        session.listen()
        self.assertNotEqual(original["k"], server.qr_payload()["k"])

    def test_saved_pairing_reconnects_without_showing_a_code(self):
        self.store.load.return_value = Identity.create(), os.urandom(32)
        session = self.session()
        session.start()
        server = session.server
        self.assertTrue(server.listening)
        self.assertTrue(server.enrolled)
        self.assertIsNone(server.qr_payload())
        session.disconnect()
        self.assertTrue(server.enrolled)
        session.listen()
        self.assertIsNone(server.qr_payload())
        session.forget()
        self.wait_for_delete(session)
        self.store.clear.assert_called_once()
        self.assertFalse(server.listening)
        self.assertFalse(server.enrolled)

    def test_rotation_waits_for_previous_save(self):
        self.store.load.return_value = Identity.create(), os.urandom(32)
        wait = threading.Event()
        self.store.save.side_effect = lambda *_: wait.wait(timeout=1)
        session = self.session()
        session.start()
        session._enrolled(session.server.identity, os.urandom(32))
        session.forget(renew=True)
        self.assertTrue(session.busy)
        self.assertIsNone(session.server.qr_payload())
        self.store.clear.assert_not_called()
        wait.set()
        self.wait_for_delete(session)
        self.store.clear.assert_called_once()
        self.assertIsNotNone(session.server.qr_payload())

    def test_enrollment_that_finishes_during_revoke_is_cleared(self):
        session = self.session()
        session.start()
        revoke = session.server.revoke

        def complete_approval():
            session.server._token = os.urandom(32)
            session._enrolled(session.server.identity, session.server._token)
            return revoke()

        with patch.object(session.server, "revoke", side_effect=complete_approval):
            session.forget()
        self.wait_for_delete(session)
        self.assertEqual([call[0] for call in self.store.method_calls], ["load", "save", "clear"])
        self.assertFalse(session.server.enrolled)

    def test_revoking_with_locked_keyring_disables_saved_pairing(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pairing.id"
            path.write_text("ab" * 16)
            self.store = LinuxPairingStore(path)
            with patch.object(self.store, "_secret", side_effect=OSError):
                session = self.session()
                self.assertTrue(session.unreadable)
                session.forget(renew=True)
                self.wait_for_delete(session)
                self.assertFalse(session.unreadable)
                self.assertIn("keyring", session.warning)
                self.assertIsNone(session.store.load())
                self.assertIsNotNone(session.server.qr_payload())

    def test_unreadable_credentials_are_never_silently_replaced(self):
        self.store.load.side_effect = OSError()
        self.store.clear.side_effect = OSError()
        session = self.session()
        session.start()
        session.listen()
        self.assertFalse(session.server.listening)
        self.assertTrue(session.warning)
        session.forget(renew=True)
        self.wait_for_delete(session)
        self.assertTrue(session.unreadable)
        self.assertFalse(session.server.listening)
        self.store.save.assert_not_called()

    def test_network_change_invalidates_the_old_code_and_disconnect_stays_off(self):
        session = self.session()
        session.start()
        qr = session.server.qr_payload()
        session.networks([])
        self.assertFalse(session.server.listening)
        session.networks(["127.0.0.1"])
        self.assertNotEqual(session.server.qr_payload()["k"], qr["k"])
        session.disconnect()
        session.networks([])
        session.networks(["127.0.0.1"])
        self.assertFalse(session.server.listening)

    def test_unavailable_secret_service_does_not_write_secret(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pairing.id"
            store = LinuxPairingStore(path)
            with patch("inputbridge.identity.subprocess.run", side_effect=FileNotFoundError):
                with self.assertRaises(OSError):
                    store.save(Identity.create(), os.urandom(32))
            self.assertFalse(path.exists())

    def test_secret_service_sends_key_only_on_stdin(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pairing.id"
            store = LinuxPairingStore(path)
            key = os.urandom(32)
            identity = Identity.create()
            with patch("inputbridge.identity.subprocess.run") as run:
                run.return_value.stdout = b""
                store.save(identity, key)
                args, kwargs = run.call_args
                encoded = kwargs["input"]
                self.assertTrue(base64.b64decode(encoded).startswith(key))
                self.assertNotIn(encoded.decode(), json.dumps(args))
                self.assertEqual(len(path.read_bytes()), 32)
                self.assertNotIn(key, path.read_bytes())
                run.return_value.stdout = encoded + b"\n"
                restored, token = store.load()
                self.assertEqual(token, key)
                self.assertEqual(identity.pin, restored.pin)
                store.clear()
                self.assertFalse(path.exists())

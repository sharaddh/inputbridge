import unittest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from inputbridge.protocol import (  # noqa: E402
    PROTOCOL_VERSION,
    ProtocolError,
    SequenceTracker,
    decode_line,
    encode_line,
    make_message,
    verify,
)


SESSION = "0123456789abcdef" * 2


class TestProtocol(unittest.TestCase):
    def test_encrypted_roundtrip(self) -> None:
        token = bytes(range(32))
        msg = make_message("input", {"kind": "key", "vk": 65}, SESSION, 1, token)
        self.assertEqual(msg["v"], PROTOCOL_VERSION)
        self.assertNotIn("payload", msg)
        line = decode_line(encode_line(msg).strip(), token)
        self.assertEqual(line["payload"]["vk"], 65)
        self.assertTrue(verify(line, token, min_seq=1).ok)

    def test_tamper_detected(self) -> None:
        token = bytes(range(32))
        msg = make_message("input", {"kind": "key", "vk": 65}, SESSION, 1, token)
        encoded = bytearray(encode_line(msg).strip())
        encoded[-2] ^= 1
        with self.assertRaises(ProtocolError):
            decode_line(bytes(encoded), token)

    def test_wrong_token_rejected(self) -> None:
        msg = make_message("heartbeat", {}, SESSION, 1, bytes(range(32)))
        with self.assertRaises(ProtocolError):
            decode_line(encode_line(msg).strip(), bytes(reversed(range(32))))

    def test_legacy_signed_pairing(self) -> None:
        token = bytes(range(32))
        msg = make_message("pair_request", {"deviceName": "phone"}, SESSION, 1, token)
        self.assertEqual(msg["v"], 1)
        line = decode_line(encode_line(msg).strip())
        self.assertTrue(verify(line, token, min_seq=1).ok)

    def test_invalid_session_ids(self) -> None:
        for session in ("s", "", "0" * 31, "g" * 32, "A" * 32, "a" * 33):
            msg = make_message("hello", {"protocol": 3}, session, 1, None)
            with self.assertRaises(ProtocolError):
                decode_line(encode_line(msg))

    def test_unsigned_error(self) -> None:
        msg = make_message("error", {"message": "rescan"}, SESSION, 1, None)
        self.assertNotIn("sig", msg)
        self.assertEqual(decode_line(encode_line(msg).strip())["type"], "error")

    def test_sequence_tracker(self) -> None:
        token = bytes(range(32))
        tracker = SequenceTracker()
        msg = decode_line(
            encode_line(make_message("heartbeat", {}, SESSION, 1, token)).strip(), token
        )
        self.assertTrue(tracker.check(msg).ok)
        self.assertFalse(tracker.check(msg).ok)
        msg2 = decode_line(
            encode_line(make_message("heartbeat", {}, SESSION, 2, token)).strip(), token
        )
        self.assertTrue(tracker.check(msg2).ok)

    def test_max_size(self) -> None:
        with self.assertRaises(ProtocolError):
            encode_line({"type": "input", "payload": {"data": "x" * 70000}})


if __name__ == "__main__":
    unittest.main()

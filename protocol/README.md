# InputBridge 0.4 wire protocol

The desktop accepts one Android client over TCP with pinned TLS 1.2 or 1.3. The normal port is 27123. Each application frame is one UTF-8 JSON object followed by LF, at most 65,536 bytes including LF. Neither peer sends application data over a cleartext socket.

## Pair and reconnect

The QR has three fields. `v` is the integer 3. `k` is the URL-safe Base64 encoding of the 32-byte DER certificate fingerprint followed by 16 fresh secret bytes. The desktop uses SHA-256 for the fingerprint. A QR expires after five minutes or its first successful enrollment.

Exactly one address field identifies the TCP connection direction.

- `a` contains the desktop’s private or link-local IPv4 address and port as text. Android opens TCP to the desktop.
- `h` is available from 0.4.1. It contains 10 bytes in network byte order, encoded in 14 unpadded URL-safe Base64 characters. The first four bytes identify the desktop, the next four identify the phone and the last two hold the port. The addresses must be distinct local IPv4 addresses and the port must be at least 1024. The desktop connects to the indicated phone while Android waits for that desktop address on the named hotspot interface.

The TCP direction does not change the TLS roles or the following exchange.

1. Android checks the certificate dates and fingerprint during the TLS handshake.
2. The desktop sends [hello](messages/hello.example.json) with a fresh 32-character lowercase hexadecimal `sessionId`, sequence 1 and a payload declaring protocol 3.
3. Android sends `pair_request` with its own sequence 1 and the same protocol payload. The desktop responds with `pair_approval` at sequence 2. The approval payload includes `protocol` and the boolean `enroll`. A rejection sends `error` and ends the session.
4. These handshake frames use envelope `v=1`. The request and approval carry a lowercase hex HMAC-SHA-256 signature in `sig`, calculated over compact sorted-key JSON excluding `sig`. Only hello and error are unsigned inside TLS.
5. On enrollment both sides use the QR secret to authenticate the exchange. They derive the saved credential with HMAC-SHA-256 keyed by that secret over the UTF-8 bytes of `InputBridge enrollment v3`, one zero byte and the ASCII session ID. The approval carries no credential. Reconnection uses the saved credential and `enroll=false`.

Sequence numbers increase independently in each direction across the handshake and data exchange. The timestamp `ts` is Unix time in milliseconds. Authenticated messages require the expected session and a clock difference of at most 30 seconds.

## Authenticated data

After approval, `v=2` frames carry `v`, `type`, `sessionId`, `seq`, `ts`, `enc`, `iv` and `ct`. The first six fields in compact sorted-key JSON are the authenticated metadata. `enc` is `AES-256-GCM`. The application key is SHA-256 of the ASCII prefix `inputbridge-aead-v2` followed by the enrolled credential. The IV is 12 random bytes. The ciphertext includes the 16-byte authentication tag. Both binary fields use unpadded URL-safe Base64. TLS remains active.

The [capabilities](messages/capabilities.example.json) and [movement](messages/input_mouse_move.example.json) files show **decoded payloads only**. The sample timestamps and IDs are illustrative.

| Message | Direction | Meaning |
| --- | --- | --- |
| `capabilities_request` | Desktop to phone | Advertise the desktop name, request fresh readiness |
| `capabilities` | Phone to desktop | Report input services, lock state, screen size, phone name and rate limit |
| `mode` | Desktop to phone | Select a route ID, mode and matching keyboard and mouse flags. Mouse modes can include rate and temporary preferences |
| `ack` | Phone to desktop | Confirm a mode by route ID and acceptance, or echo the input send timestamp |
| `input` | Desktop to phone | Key press with modifiers or normalized pointer move, down, up or wheel |
| `heartbeat` | Both | Keep the session live. Echo the desktop monotonic timestamp when supplied |
| `release_all` | Desktop to phone | Invalidate the active route and any pending input |
| `disconnect` | Either | End the connection |

A phone rejects input outside its current route or above 500 input frames in a one-second window. Movement acknowledgments are sampled. An acknowledgment indicates receipt, with no guarantee that Android has displayed a frame or completed a gesture. See [timing and recovery](../docs/TRD.md#latency-and-recovery).

The [Python implementation](../windows/src/inputbridge/protocol.py) and [Kotlin implementation](../android/app/src/main/java/com/inputbridge/android/protocol/Protocol.kt) are exercised together by the [loopback check](../scripts/check_interop.sh).

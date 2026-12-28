# InputBridge architecture

The 0.4 desktop and Android companion form a one-to-one local connection. Normally the desktop listens on one selected IPv4 address. In **Phone hotspot** mode the desktop connects from that address to the confirmed phone gateway. Android initiates pinned TLS in either direction. No cloud relay, ADB connection, driver or background discovery server is involved. See the [wire format](../protocol/README.md) and [pairing limits](SECURITY.md).

## Desktop

The shared package lives in [windows/src/inputbridge](../windows/src/inputbridge). The Linux launcher uses the same package.

| Component | Responsibility |
| --- | --- |
| `app.py` and `ui/` | Own Tk, update state on the UI thread, show pairing, routes, settings and diagnostics |
| `session.py` and `identity.py` | Select a local interface, create the TLS identity, serialize protected pairing writes and revocation |
| `net_server.py` | Accept up to four pending handshakes or connect to the selected phone hotspot, authenticate one phone and reject stale callbacks |
| `transport.py` and `protocol.py` | Give one worker ownership of each TLS socket, sequence frames, validate messages and service heartbeats |
| `controller.py` | Check readiness, negotiate routes, pace motion and release input on failure |
| `capture.py` and `buffer.py` | Track press ownership, recognize shortcuts and keep discrete actions in order |
| `input_capture.py` | Run Windows low-level hooks and use physical virtual-desktop coordinates |
| `linux_native.py`, `linux_shortcuts.py` and `linux/native/` | Register desktop shortcuts and run an unprivileged helper for the selected devices on Hyprland or native X11 |
| `linux_keys.py` and `linux_capture.py` | Translate XKB key names for both Linux backends and provide a focused Tk fallback on unsupported desktops |

Network callbacks enqueue UI updates. Windows hook callbacks enqueue command or input records. A socket pair wakes the TLS worker when there is output. A separate watchdog handles route deadlines even if the socket worker stalls.

The native Linux shortcut helper registers only while an unlocked phone advertises input capabilities. On Hyprland, temporary Lua bindings dispatch Wayland global shortcuts. A timer expires them if the desktop process stops renewing them. The active helper uses a transparent layer with exclusive keyboard focus and shortcut inhibition for keyboard routes, and a pointer input region for mouse routes. A narrow status line marks the active devices. X11 uses passive shortcut grabs and separate keyboard and pointer grabs. Helpers close when the control pipe closes or its heartbeat expires. Closing a route discards its event pipe before opening the next one.

Shift + Caps Lock and Shift + backtick share keys with the keyboard-only chord. The switch resolves on release. A single chord generates one request. Caps Lock alone toggles phone letter case in the desktop translator, so the shortcut never sends a lock event to Android.

## Routing lifecycle

1. Startup, authentication and every reconnect select `LAPTOP`. Android reports its keyboard, accessibility, display and lock state. The computer checks the requested devices separately.
2. A user action increments the route ID, clears pending input and enters `CONNECTING`. Android validates the flags, checks its services and acknowledges the exact ID. Suppression starts only after a positive response within 1.5 seconds.
3. An active route is `PHONE_BOTH`, `PHONE_KEYBOARD` or `PHONE_MOUSE`. Each action names its route. Modifier state travels with key presses. A key pressed locally retains its local release, even across a switch.
4. Pause clears the route. Resume requests the previously active mode again. Capability loss, failed delivery, emergency return or disconnection restore local input. A reconnect always needs a fresh user switch.
5. Disconnect stops the listener and preserves enrollment. Forget invalidates enrollment and queues protected storage deletion after any outstanding save. Replacing a pairing waits for deletion before displaying a fresh QR.

## Pointer and keyboard delivery

Motion has a single replaceable slot ahead of the forwarder. The rate is capped at the lower of the two devices’ settings, up to 120 Hz. The 128-entry discrete FIFO bypasses motion pacing. Every button and wheel event contains its own coordinates. The TLS queue also merges adjacent moves, and route changes discard outstanding input.

On one Hyprland display the helper requests pointer lock and uses relative motion while the lock is active. With several displays it maps each surface into the bounding rectangle of the whole desktop. Crossing a shared edge preserves pointer position and the active route. Adding or removing a display releases control so the next switch can read the new layout.

On Android, [BridgeClient](../android/app/src/main/java/com/inputbridge/android/net/BridgeClient.kt) owns a socket and fresh sequence state per connection. [BridgeRuntime](../android/app/src/main/java/com/inputbridge/android/service/BridgeRuntime.kt) rejects outdated client callbacks. The foreground service exposes Disconnect. The IME uses the current editor and the accessibility service handles navigation and touch gestures.

Each axis spans the first through last usable pixel. Android applies insets where available and clamps the calibrated position. The cursor and gesture use the same point. A display callback takes the latest movement, while a separate queue serializes up to 16 waiting touch gestures. Press duration comes from the desktop’s monotonic clock. A drag becomes a swipe on release.

## Latency and recovery

The 250 ms input budget includes desktop queuing, additional network delay relative to the fastest observed delivery in this session, and remaining Android dispatch time. The two monotonic clocks have unrelated origins. The estimate cannot measure a fixed one-way delay. A gesture already dispatched to Android may still finish after a route change.

Heartbeats run about once per second. If outstanding input goes unconfirmed for 1.5 seconds, the desktop watchdog returns control and aborts the link. The idle timeout defaults to five seconds. Android retries transient losses with a delay starting at 500 ms and capped at five seconds. After five consecutive failures on a fresh scan or twelve for a saved pairing, it stops and shows a recovery action. Authentication resets the failure count. A changed certificate or rejected pairing requires user action immediately. The desktop attempts a hotspot connection until its unused code expires or for 90 seconds after an enrolled link drops.

Desktop diagnostics measures capture-to-queue delay and acknowledgment round trips. Phone frame delay covers receipt to display callback. For physical latency, follow the [hardware test plan](TEST_PLAN.md).

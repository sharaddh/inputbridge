# Pairing and privacy

Use matching 0.4 desktop and phone sources on a trusted Wi-Fi network or personal hotspot. Older 0.3 packages used a different pairing exchange that exposed a credential. Replace both applications, discard earlier codes and pair again.

## Who can connect

The desktop binds to one selected private or link-local IPv4 address, normally TCP port 27123. The test harness uses loopback. The phone accepts canonical local IPv4 addresses in a version 3 QR. A local address alone never establishes trust.

For **Phone hotspot**, confirm that your phone owns the indicated Wi-Fi gateway. The desktop initiates TCP to that one address from the selected network. After confirmation Android binds to the named hotspot address for pairing or reconnection and discards connections from addresses other than the scanned laptop. It closes the listener when the laptop connects, a wait ends or the user cancels. Android still verifies the laptop certificate. The apps never modify firewall policy. Desktop hotspot mode must be selected again after a restart.

- Keep the QR private. It contains a SHA-256 certificate fingerprint and a random 16-byte enrollment secret. Someone who copies a current code and can reach the listener could enroll first. Stop listening or create a fresh code if the screen was shared.
- A code expires after five minutes and is consumed on successful approval. One phone can be enrolled. Enrollment alone leaves desktop input local.
- Android requires TLS 1.2 or 1.3 and checks the leaf certificate’s validity dates and exact fingerprint for this connection. The QR supplies the trust anchor for the self-signed desktop certificate. The app does not change global trust settings.
- Both sides authenticate pairing messages and derive the enrolled credential inside TLS. A new connection has a fresh random session ID. Post-approval messages use authenticated encryption, increasing sequence numbers and a timestamp tolerance of 30 seconds. See the [protocol](../protocol/README.md).
- A wrong pin, rejected credential or invalid message cannot enable phone routing. An intercepted network may still reveal connection timing, volume and endpoint addresses or disrupt availability.

## Storage and revocation

| Device | Pairing storage |
| --- | --- |
| Windows | Current-user DPAPI protects the desktop private key, certificate and credential in `~/.inputbridge/pairing.bin`. |
| Linux | Secret Service stores the same material. `~/.inputbridge/pairing.id` holds a random lookup ID. A new pairing is session-only if saving fails. |
| Android | An Android Keystore key seals the endpoint, pin and enrolled credential in private preferences. App backup is disabled. |

**Disconnect** ends control and preserves saved access. **Forget phone** on the desktop invalidates its credential. **Forget laptop** on Android removes its local copy. Forget on both devices when retiring a pairing. If a Linux keyring is locked during removal, the app deletes the lookup ID and warns that an orphaned keyring item may need manual removal. If a device or account is compromised, revoke on the other device as well.

## What the apps can do

Windows hooks observe input to detect switches. On native X11 and supported Hyprland sessions, Linux installs temporary shortcuts while an unlocked phone is ready. Separate unprivileged helpers receive the selected inputs only during an acknowledged phone route. No raw input-device permissions or permanent compositor configuration changes are needed. Other desktops use the focused Tk fallback. A route starts after an explicit switch and a matching Android acknowledgment. The Android IME can act on the focused editor. Accessibility enables gestures, Back, Home and recent apps. The primary pointer is a non-touchable accessibility overlay. Drawing over other apps is an optional fallback.

Text, shortcuts and pointer coordinates are sensitive. InputBridge sends them only for the active route. Copy and paste operate inside the Android editor using the phone clipboard. There is no clipboard replication, screenshot upload or cloud relay. Diagnostic logs omit input contents, QR payloads and credentials. Both devices may show local network addresses in status messages and logs. Review any exported file before sharing.

Repeat the switch shortcut to return. Use Ctrl + Alt + Esc on Linux or Ctrl + Alt + F12 on Windows for emergency return. Native Linux capture ends when its control pipe closes or the app stops responding. Hyprland automatically expires temporary shortcuts if the app crashes. A secured phone turning its screen off closes the session. Operating systems may intercept shortcuts, and already dispatched actions cannot always be cancelled.

## Limits

The apps rely on trustworthy endpoints and OS permission enforcement. A compromised account or paired computer can misuse its privileges. The automated checks cover normal pairing, pin mismatch, replay rejection, timeouts, input permissions and recovery. They do not constitute an independent security audit. Test on the intended hardware before distribution. Keep release keystores and signing passwords outside version control.

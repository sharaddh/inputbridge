# InputBridge

Use a Windows or Linux computer’s keyboard and mouse on an Android phone over local Wi-Fi. Select the keyboard, mouse or both. Connecting and reconnecting always leave input on the computer until you explicitly switch.

**InputBridge 0.4.2** · The [release folder](release/0.4.2/) contains the Windows, Linux and Android apps and a [quick start](release/0.4.2/README.txt). Existing 0.4.0 and 0.4.1 pairings still work. The archived 0.3 packages use an incompatible pairing protocol that exposed the pairing credential. Replace them and scan a fresh code.

## Setup

1. Start the desktop app. Connect both devices to a trusted Wi-Fi network or phone hotspot that allows devices to communicate.
2. Install the Android companion. Tap **Scan laptop QR** and grant camera and local network access when prompted. Scan the private code on the computer within five minutes.
3. For mouse control, enable **InputBridge** under Android Accessibility. For typing, enable and select the **InputBridge keyboard**. Enable both for all shortcuts. Use the keyboard’s switch button to return to your usual keyboard.
4. Once the desktop reports readiness, choose **Keyboard + mouse**, **Keyboard only** or **Mouse only**. The default switch shortcut is **Shift + Caps Lock**.
5. Repeat the same shortcut to return. **Ctrl + Alt + Esc** is the Linux emergency return. On Windows use **Ctrl + Alt + F12**. A disconnect always restores local control.

### When Android provides the hotspot

Keep an existing working connection. If the phone cannot reach the laptop, use 0.4.1 or newer on both devices and join the phone’s hotspot from the computer.

1. On the desktop Home tab, choose **Phone hotspot** under the local address. Confirm the phone’s hotspot address, usually the computer’s Wi-Fi gateway.
2. In Android, choose **Scan laptop QR** or **Scan a different QR**. Scan the new **Pair by hotspot** code. Check the addresses and tap **Connect**. The computer now initiates the connection.
3. To reuse a saved hotspot pairing after restarting, choose **Phone hotspot** again and tap **Reconnect to laptop** on Android. If you changed connection directions or either address changed, choose **Pair again** and scan the new code.

Choose **Use regular Wi-Fi** to go back. InputBridge never edits your firewall. A firewall rule tied to one pair of addresses stops matching when the hotspot assigns new addresses.

### Windows

Use Windows 11 with Python 3.11 or newer and the Tcl/Tk component. From the repository root in PowerShell, run

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r windows\requirements.txt
$env:PYTHONPATH = "$PWD\windows\src"
.\.venv\Scripts\python.exe -m inputbridge.app
```

See [Windows setup and packaging](windows/README.md) for the tray, shortcut behavior and build options.

### Linux

Install Python 3.11 or newer with Tk and venv. Use an X11 session or XWayland. For saved pairing, install the Secret Service client and unlock your desktop keyring. See [Linux setup](linux/README.md) for package names and limitations.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r linux/requirements.txt
. .venv/bin/activate
sh linux/run.sh
```

On native X11 and Hyprland with Lua shortcut support, switch from any ordinary app while the phone is ready. InputBridge can stay minimized. No control window opens and reaching a screen edge keeps the route active. On other Wayland desktops, Home explains when the focused-window fallback is in use.

### Android

Use Android Studio or JDK 21 with Android SDK Platform 37, Build Tools 36.0.0 and Platform Tools. Set `ANDROID_HOME` or put your own `sdk.dir` in the ignored `android/local.properties`. The Gradle wrapper selects Gradle 9.6.0.

```sh
cd android
sh gradlew :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

In PowerShell, replace `sh gradlew` with `.\gradlew.bat`. Android 8 (API 26) or later is required. A camera is needed for first pairing. A debug build needs no release key. See [signing and release notes](release/README_RELEASE.md) when preparing a distribution build.

## Controls

| Input | Android action |
| --- | --- |
| Shift + Caps Lock | Switch both keyboard and mouse |
| Shift + Caps Lock + backtick (&#96;) | Switch only the keyboard |
| Shift + backtick (&#96;) | Switch only the mouse |
| Caps Lock | Toggle uppercase on the device receiving the keyboard |
| Ctrl + C / V / X / A | Copy, paste, cut or select all in the active editor |
| Ctrl + Z / Y or Ctrl + Shift + Z | Undo or redo in supporting editors |
| Ctrl + Shift + V | Paste as plain text where supported |
| Ctrl + Insert / Shift + Insert / Shift + Delete | Copy, paste or cut in the active editor |
| Super (Windows key) or Super + D | Home |
| Super + N / Super + A | Notifications or quick settings |
| Alt + Tab or Super + Tab | Recent apps |
| Arrows and Enter outside an editor | Move focus and select where supported on Android 13 or newer |
| Escape or Alt + Left | Back |
| Left click / hold / drag | Tap, long press or swipe on release |
| Right click / middle click | Configurable long press or Back, and recent apps or Home |
| Wheel / Shift + wheel | Vertical or horizontal touch scrolling |

Hold the keys together, then release. Repeating a mode shortcut returns control to the computer. Choosing another shortcut switches directly to that mode. The backtick key usually sits under Esc on a US keyboard. While connected, Shift + backtick is reserved for switching instead of typing a tilde.

Copy and paste use the phone clipboard. Clipboard contents never sync between devices. Navigation needs accessibility. The selected keyboard handles text in focused Android editors. The OS or individual apps may reserve shortcuts. The visible pointer triggers touch gestures, so native mouse hover and continuous native dragging are unavailable.

## Connection and pointer tips

- Select the computer’s Wi-Fi address on Home if a VPN or another adapter appears first. The desktop listens on that one local IPv4 address, normally TCP port 27123. If needed, allow the app through the private-network firewall. Avoid guest networks that isolate clients.
- After an interruption, the phone retries with the saved identity. Use **Reconnect to laptop** after an intentional disconnect and **Start listening** on the computer if needed. Pair again if the computer’s address changed or either device forgot the pairing.
- Pause returns input locally. Resume requests the same devices again. Switching away from the InputBridge keyboard during a typing session ends the connection. Select it again before reconnecting.
- New installations allow up to 120 position updates per second. Both devices cap the rate. A lower existing preference is preserved. Set both limits to 120 Hz for the highest rate or lower the limit if the network struggles.
- Desktop Diagnostics shows measured movement rate and acknowledgment round trips. Phone diagnostics shows display callback delay. Neither measures end-to-end cursor latency. Network scheduling, screen refresh and gesture dispatch take time.
- The arrow tip, or the center of a dot or crosshair, marks the tap. Use phone Settings to align the hotspot or reset calibration. Enable desktop pointer overrides only if you want the computer’s style, buttons and scroll settings for this route.

## Engineering

- [Architecture and lifecycle](docs/TRD.md)
- [Pairing, privacy and security limits](docs/SECURITY.md)
- [Wire protocol](protocol/README.md)
- [Checks and on-device test plan](docs/TEST_PLAN.md)
- [Static landing page and download preview](landing-page/README.md)

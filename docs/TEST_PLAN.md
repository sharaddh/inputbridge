# InputBridge verification

Use sources from the same revision. The commands below exercise the implementation without producing distribution packages. See the [setup guide](../README.md) for dependencies.

## Automated checks

Run the shared desktop suite from the repository root with Python 3.11 or later and the desktop requirements installed.

```sh
PYTHONPATH=windows/src python3 -m unittest discover -s windows/tests -v
```

For Windows PowerShell, use

```powershell
$env:PYTHONPATH = "$PWD\windows\src"
python -m unittest discover -s windows/tests -v
```

Linux window tests are opt-in. Use a disposable X display with Tk, Xvfb and xauth. These checks take focus, exercise Tk input and use temporary settings and loopback listeners.

```sh
PYTHONPATH=windows/src INPUTBRIDGE_TEST_DESKTOP=1 xvfb-run -a python3 -m unittest discover -s windows/tests -v
```

For Android use JDK 21, the Android SDK and the checked-in wrapper. Use `.\gradlew.bat` in PowerShell.

```sh
cd android
sh gradlew :app:testDebugUnitTest :app:lintDebug
cd ..
```

The Android suite includes JVM protocol and pointer tests, Robolectric editor tests, accessibility gesture callbacks and native rendering checks at small phone widths. Set `INPUTBRIDGE_SCREENSHOTS` to an absolute directory before running the tests to save sample screen renders. Use `--rerun-tasks` when cached results would skip rendering.

## Desktop and phone interoperability

After the Android tests populate Gradle’s cache, run this from the repository root in a POSIX shell.

```sh
sh scripts/check_interop.sh
```

The runner uses `kotlinc` when available or the Kotlin compiler bundled with the Gradle 9.6.0 distribution. Set `GRADLE_HOME` for a manually unpacked Gradle, `GRADLE_USER_HOME` for a nonstandard cache or `JSON_JAR` for a separate org.json dependency. Keep Python assertions enabled.

The fixture uses the real Python controller, TLS listener and Kotlin network client with synthetic input on loopback. It verifies pin rejection, one-time enrollment, Shift + Caps Lock, a 3,000-sample motion burst, an edge click, wheel events in both directions, Caps Lock with and without Shift, Ctrl + C/V, Alt + Tab, Super, Unicode, loss of connection, authenticated reconnect, keyboard-only mode and local return. The script reports median and 95th-percentile acknowledgment times. These figures exclude a real wireless network and display.

On Linux, run `sh scripts/check_interop.sh --hotspot` with `unshare`, `ip` and user namespaces available. The test assigns separate local addresses to the phone and computer in an isolated network namespace. It exercises the same checks with desktop-initiated TCP.

## Hardware checks before release

Use a disposable document, two ordinary Android apps and a trusted private network. Record the computer OS, phone model, Android version, rate settings and refresh rate.

| Test | Expected outcome |
| --- | --- |
| Deny camera or local network access, then grant it | The app explains what to enable and allows retry. No route starts during setup. |
| Join a phone hotspot, select Phone hotspot on the computer and confirm the gateway | Scan the new code. Decline once to verify cancellation, then confirm the phone prompt. Pairing must leave input local. Verify a reconnect and turn off the hotspot while active to check fail-safe return. |
| Scan an expired or replaced code | The old code fails. A fresh one pairs once. Restart both apps and reconnect with saved credentials where storage is available. |
| Enable only accessibility or only the IME | Only eligible desktop routes are available. Switching the active IME away or removing required accessibility releases control. |
| Type in a standard Android editor | Uppercase, Shift + arrows, Unicode, Select All, Copy, Cut, Paste and Undo work where supported. Holding Paste produces one edit. Verify the computer clipboard is unchanged. |
| Test navigation with a focused editor | Super or Super + D opens Home once. Alt + Tab and Super + Tab show Recents. Escape goes Back. Note any chords the desktop reserves. |
| Move, stop and immediately click | The tap lands at the visible hotspot. Check center, four edges and corners, portrait, landscape, display scaling and negative monitor origins. Reset calibration before the first run. |
| Tap twice, hold, drag and scroll | Ordered gestures, long press and swipe on release, correct wheel direction and Shift + wheel. Change right and middle button settings and confirm each action. |
| Switch while holding modifiers or mouse buttons | Local keys get their releases. No stale click or key repeats on the new route. Pause and resume preserve the selected devices. |
| Interrupt Wi-Fi while moving, disconnect from either end, lock the phone and restart the desktop | Input returns locally. No buffered action plays on reconnect. A manual switch is always required. A changed desktop IP may require scanning a new code. |
| Switch in a different foreground app | Use Shift + Caps Lock for both, Shift + Caps Lock + backtick for keyboard only and Shift + backtick for mouse only. The foreground app receives only unswitched devices. Move past all four corners, test each chord twice and confirm no control window opens on Hyprland or X11. |
| Cross two connected monitors in both mouse modes | Move slowly across the shared edge in both directions. Check that the phone pointer stays continuous and no click reaches the desktop. On Hyprland, changing the number of displays should return control locally. |
| Test keyboard-only control with two desktop windows | Click each window and type a letter. Both windows should receive clicks and only the Android editor should receive letters. Repeat the shortcut and verify local typing. |
| Test Caps Lock | With the phone keyboard active, type a letter, press Caps Lock and type it again. Check Shift reverses the case, then turn Caps Lock off. The route stays active throughout. |
| Test recovery | Repeat the active shortcut. Test Ctrl + Alt + F12 on Windows or Ctrl + Alt + Esc on Linux. Disconnect or lock the phone during a drag. Verify immediate local recovery and no automatic routing on reconnect. |
| Forget or replace a pairing during reconnect | The previous credential cannot regain access. Check the warning if the Linux keyring is locked. Diagnostic exports omit typed contents and pairing secrets. |

For end-to-end latency, film physical mouse movement and the phone in the same high-frame-rate recording. Count frames from movement onset to the first pointer change. Repeat with slow aiming, abrupt reversals and fast sweeps at 30, 60 and 120 Hz. Report typical and worst observed delay together with the recording frame interval. Compare desktop queue and round-trip metrics with phone frame delay to locate bottlenecks.

Stop release testing if input stays suppressed after recovery, any action crosses routes, revocation fails or an unsupported setup is shown as ready.

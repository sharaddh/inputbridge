InputBridge 0.4.2
=================

Use the Android app and one desktop app from this folder. If you downloaded
the ZIP, extract it first. Close any older desktop copy. The 0.3 apps and
their pairing codes are incompatible with this release.

Install and start
-----------------

Windows 11, x64
  Open InputBridge-0.4.2-Windows-x64.exe. It runs on its own.
  This EXE is unsigned. Windows may show an unknown publisher warning.
  Only run a copy you trust.

Linux, x86-64
  Use an X11 or XWayland session with glibc 2.28 or newer and libgcc.
  Global switches here need glibc 2.34 or newer, libxkbcommon and native
  X11 or Hyprland with Lua bindings, hyprctl and libwayland-client.
  Other Wayland desktops use a focused InputBridge window. The Home
  screen tells you when this fallback is active.
  From the folder containing the app, run

    chmod +x ./InputBridge-0.4.2-Linux-x86_64
    ./InputBridge-0.4.2-Linux-x86_64

  If your USB drive blocks execution, copy the file to your home folder.
  To remember pairing between launches, use secret-tool with an unlocked
  desktop keyring. Otherwise, scan a new code when you restart.

Both desktop apps include Python and Tk. Run them as an ordinary user.

Android 8 or newer
  Copy InputBridge-0.4.2-Android.apk to the phone and open it to install.
  The APK uses the same local signing certificate as the 0.4.0 release APK.
  If Android asks for permission to install from your file manager, grant
  it only for a trusted copy. You can turn that permission off afterward.

Pair and switch
---------------

1. Join the same trusted Wi-Fi network or phone hotspot. On the computer,
   check that InputBridge shows the address for that network.
2. On Android, tap Scan laptop QR. Allow camera and local network access
   when prompted. Scan the private code within five minutes. If switching
   from 0.3, use a fresh code. Keep it out of screenshots and messages.
3. Enable InputBridge in Android Accessibility for the pointer and navigation.
   Enable and select the InputBridge keyboard for typing and editing.
4. Once the desktop reports that the phone is ready, use these shortcuts
   from an ordinary application. Hold the keys together, then release.

   Shift + Caps Lock                Keyboard and mouse
   Shift + Caps Lock + backtick     Keyboard only
   Shift + backtick                 Mouse only

   Backtick (`) is usually below Esc. Repeat a shortcut to return to the
   computer. A different shortcut switches modes. Caps Lock alone changes
   letter case. Phone lock or disconnection always releases the route.

   Emergency return on Linux        Ctrl + Alt + Esc
   Emergency return on Windows      Ctrl + Alt + F12

   Hyprland shows a thin line at the top of the screen. Blue means the
   keyboard is on the phone. Green means the mouse. Two colors mean both.
   The desktop controls the Caps Lock light and may change it on a switch.

The mouse wheel scrolls. Shift + wheel scrolls horizontally when both
devices are routed. Left click taps. Holding or dragging sends a long
press or swipe when you release. Apps requiring native mouse input or
hover can behave differently.

Ctrl + C, V, X, A, Z and Y operate in the active Android editor. Copy
and paste use the phone clipboard. Super opens Home. Alt + Tab shows
recent apps. Where supported on Android 13 or newer, use the arrows and
Enter to choose an app. Esc goes Back. Super + N opens notifications
and Super + A opens quick settings. Some system shortcuts are reserved.
For the highest update rate, set both pointer limits to 120 Hz. Actual
delay depends on Wi-Fi, device load and screen refresh. If taps are
offset, use the phone's pointer calibration.

When the Android phone supplies Wi-Fi
------------------------------------

If the normal connection works, keep it. You can reuse your saved 0.4.x
pairing. If Android cannot reach the laptop, try the following with
0.4.1 or newer on both devices.

1. Connect the computer to the phone's hotspot. On the desktop Home
   tab, choose Phone hotspot below Local address. Confirm the phone's
   hotspot address (the Wi-Fi gateway). Only use your own hotspot.
2. On Android, scan the new Pair by hotspot code. Confirm the addresses
   and tap Connect. The laptop initiates the connection to the phone.
3. After a restart, choose Phone hotspot on the computer and Reconnect
   to laptop on Android. If you change connection directions or either
   address changes, choose Pair again and scan a fresh code.

Use regular Wi-Fi returns to the normal connection method. The default
port is TCP 27123. InputBridge leaves the firewall unchanged. A rule tied
to the old addresses may stop matching after a hotspot restart.

Verification
------------

SHA256SUMS.txt lists all three apps. From the extracted folder on Linux,
run "sha256sum -c SHA256SUMS.txt". On Windows you can compare the output
of "Get-FileHash .\InputBridge-0.4.2-Windows-x64.exe" with the listed hash.

The desktop packages passed isolated hotspot QR, keyboard and mouse
checks with the Android connection code. Windows was tested under Wine.
The APK signature and alignment were verified. Native Windows behavior
and physical end-to-end cursor latency still need hardware testing.

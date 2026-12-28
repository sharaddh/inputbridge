InputBridge 0.4.1
=================

Use the Android app and one desktop app from this folder. If you downloaded
the ZIP, extract it first. Close any older desktop copy. The 0.3 apps and
their pairing codes are incompatible with this release.

Install and start
-----------------

Windows 11, x64
  Open InputBridge-0.4.1-Windows-x64.exe. It runs on its own.
  This EXE is unsigned. Windows may show an unknown publisher warning.
  Only run a copy you trust.

Linux, x86-64
  Use an X11 or XWayland session with glibc 2.28 or newer and libgcc.
  From the folder containing the app, run

    chmod +x ./InputBridge-0.4.1-Linux-x86_64
    ./InputBridge-0.4.1-Linux-x86_64

  If your USB drive blocks execution, copy the file to your home folder.
  To remember pairing between launches, use secret-tool with an unlocked
  desktop keyring. Otherwise, scan a new code when you restart.

Both desktop apps include Python and Tk. Run them as an ordinary user.

Android 8 or newer
  Copy InputBridge-0.4.1-Android.apk to the phone and open it to install.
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
4. On the computer, choose Keyboard + mouse, Keyboard only or Mouse only.
   Pairing alone leaves the computer in control. Shift + Caps Lock switches
   to your preferred mode. Caps Lock returns control to the computer.
   On Windows, Ctrl + Alt + F12 is the emergency return. On Linux, keep
   InputBridge focused and leave the control window to return.

Ctrl + C and Ctrl + V use the Android clipboard in a focused editor.
Super opens Home. Alt + Tab opens recent apps. Some apps and desktops
reserve these shortcuts. The pointer sends Android touch gestures.
For the highest update rate, set both pointer limits to 120 Hz. Actual
delay depends on Wi-Fi, device load and screen refresh. If taps are
offset, use the phone's pointer calibration.

When the Android phone supplies Wi-Fi
------------------------------------

If the normal connection works, keep it. You can reuse a saved 0.4.0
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
of "Get-FileHash .\InputBridge-0.4.1-Windows-x64.exe" with the listed hash.

The desktop packages passed isolated hotspot QR, keyboard and mouse
checks with the Android connection code. Windows was tested under Wine.
The APK signature and alignment were verified. Native Windows behavior
and physical end-to-end cursor latency still need hardware testing.

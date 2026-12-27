# Linux desktop

For the standalone x86-64 app, follow the [quick start](../release/0.4.0/README.txt). The desktop needs X11 or XWayland. No device-node access, input group membership or root privileges are required to run InputBridge.

## Running from source

Use Python 3.11 or later.

| Distribution | Python and Tk | Optional keyring client |
| --- | --- | --- |
| Debian / Ubuntu | `python3 python3-venv python3-tk` | `libsecret-tools` |
| Fedora | `python3 python3-tkinter` | `libsecret` |
| Arch | `python tk` | `libsecret` |

From the repository root, run

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r linux/requirements.txt
sh linux/run.sh
```

On a Wayland desktop, a working XWayland display is required for this Tk backend. The launcher resolves the shared source relative to itself, so it works from a different working directory.

The launcher prefers system Tk. For a local Python with the Tk extension but missing native libraries, it also checks the ignored `linux/build/tk/lib` directory for compatible Tcl and Tk 8.6 libraries and their script directories. This optional development runtime is machine-specific. Install the distribution packages on a new host.

## How control works

Pair on Home and click a ready mode or press **Shift + Caps Lock** with InputBridge focused. Mouse modes open a full-screen control surface whose edges match the phone’s usable screen. Keyboard-only mode opens a smaller typing window. Switching focus away restores local control. Press **Caps Lock** to exit, or close the control window.

The desktop environment may intercept **Alt + Tab**, **Super** or **Ctrl + Alt + F12**. Avoid the last combination on systems that use it to switch virtual terminals. Use **Caps Lock** or choose a local emergency shortcut in Settings. App shortcuts are scoped to the InputBridge windows.

X11 may toggle the computer’s Caps Lock indicator when you switch. InputBridge preserves the previous letter case for typing on Android. Returning with Caps Lock normally toggles the indicator back. If you leave by changing focus, check the indicator before typing locally or use a different switch shortcut.

An unlocked Secret Service keyring and `secret-tool` allow reconnects after restarting. The only pairing data in `~/.inputbridge/pairing.id` is a random item ID. Without the keyring, the app reports session-only pairing. Scan a fresh code after restarting. An unreadable saved pairing is never silently replaced.

## Packaging

See the [portable build instructions](../release/README_RELEASE.md#portable-desktop-builds) for a single executable.

### Optional folder build

On the target Linux distribution, use an active environment with the dependencies above. From the repository root, run

```sh
python3 -m pip install pyinstaller
python3 -m PyInstaller --clean --noconfirm --onedir --name InputBridge \
  --paths windows/src --distpath linux/dist --workpath linux/build \
  --specpath linux/build windows/src/inputbridge/app.py
```

Keep the entire `linux/dist/InputBridge` directory. The host still supplies the graphical session and optional keyring. Check shortcuts and focus loss in both X11 and XWayland before distributing.

# Linux desktop

For the standalone x86-64 app, follow the [quick start](../release/0.4.2/README.txt). The desktop needs X11 or XWayland. No device-node access, input group membership or root privileges are required to run InputBridge.

## Running from source

Use Python 3.11 or later. For native controls install a C compiler, GNU Make, pkg-config and the development files for the selected backend. For portable builds install both sets.

| Backend | Development packages on Debian or Ubuntu | Packages on Arch |
| --- | --- | --- |
| Native X11 | `build-essential pkg-config libx11-dev libxkbcommon-dev` | `base-devel libx11 libxkbcommon` |
| Hyprland | `build-essential pkg-config libwayland-dev libwayland-bin wayland-protocols libxkbcommon-dev` | `base-devel wayland wayland-protocols libxkbcommon` |

The Wayland helper requires Wayland headers with pointer value120 support (1.21 or newer). The source launcher builds the relevant helper into `linux/build/native`. The packaged app bundles both helpers and uses system display libraries. This version's bundled native helpers require glibc 2.34 or newer. The panel still runs on older compatible hosts using the focused fallback.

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

Pair on Home. On native X11 or Hyprland with Lua bindings (tested on 0.57.2), switch from another application while the phone is connected and unlocked. InputBridge can stay minimized.

| Shortcut | Devices controlled on Android |
| --- | --- |
| Shift + Caps Lock | Keyboard and mouse |
| Shift + Caps Lock + backtick (&#96;) | Keyboard only |
| Shift + backtick (&#96;) | Mouse only |
| Ctrl + Alt + Esc | Emergency return to Linux |

Hold the entire shortcut, then release it. Repeat it to return. Caps Lock alone changes letter case. Press Ctrl + C or Ctrl + V in Android editors, use Alt + Tab for recent apps, Super for Home, and scroll with the wheel. Desktop or system shortcuts reserved by the OS can take precedence.

On Hyprland the native helper creates a transparent input layer only during the active route. A thin blue line marks keyboard control, green marks mouse control and both colors mean both devices. The pointer stays local in keyboard-only mode. Moving to an edge never ends the route. The desktop controls the physical Caps Lock indicator, so it can differ from phone letter case. Temporary shortcuts expire automatically if the app exits unexpectedly. No config file is edited.

On X11 the app grabs only the selected devices. When an exclusive grab fails, the app releases the route. If native support is unavailable, Home states that a focused window is required. That fallback works in Tk through XWayland and releases input when it loses focus.

An unlocked Secret Service keyring and `secret-tool` allow reconnects after restarting. The only pairing data in `~/.inputbridge/pairing.id` is a random item ID. Without the keyring, the app reports session-only pairing. Scan a fresh code after restarting. An unreadable saved pairing is never silently replaced.

## Packaging

See the [portable build instructions](../release/README_RELEASE.md#portable-desktop-builds) for a single executable.

### Optional folder build

On the target Linux distribution, use an active environment with the dependencies above. From the repository root, run

```sh
python3 -m pip install pyinstaller
make -C linux/native all
python3 -m PyInstaller --clean --noconfirm --onedir --name InputBridge \
  --add-binary "linux/build/native/inputbridge-x11:native" \
  --add-binary "linux/build/native/inputbridge-wayland:native" \
  --paths windows/src --distpath linux/dist --workpath linux/build \
  --specpath linux/build windows/src/inputbridge/app.py
```

Keep the entire `linux/dist/InputBridge` directory. The host still supplies the graphical session and optional keyring. Test shortcuts and emergency release on X11 and Hyprland before distributing.

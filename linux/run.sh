#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ -n "${WAYLAND_DISPLAY:-}" ] && [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then
    backend=wayland
elif [ -z "${WAYLAND_DISPLAY:-}" ] && [ -n "${DISPLAY:-}" ]; then
    backend=x11
else
    backend=
fi
if [ -n "$backend" ] && ! make -s -C "$root/linux/native" "$backend"; then
    echo "Native shortcuts could not be built. See linux/README.md for the required packages." >&2
fi
if ! python3 -c "import tkinter" 2>/dev/null; then
    # A developer can keep a matching Tcl/Tk runtime here on a minimal host.
    tk="$root/linux/build/tk/lib"
    if [ -f "$tk/libtk8.6.so" ] && [ -f "$tk/libtcl8.6.so" ]; then
        export LD_LIBRARY_PATH="$tk${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
        export TCL_LIBRARY="$tk/tcl8.6" TK_LIBRARY="$tk/tk8.6"
    fi
    if ! python3 -c "import tkinter" 2>/dev/null; then
        echo "Install the Tk package for this Python version. See linux/README.md." >&2
        exit 1
    fi
fi
if ! python3 -c "import cryptography" 2>/dev/null; then
    echo "Activate the project environment and install linux/requirements.txt first." >&2
    exit 1
fi
export PYTHONPATH="$root/windows/src${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m inputbridge.app "$@"

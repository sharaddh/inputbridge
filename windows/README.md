# Windows desktop

For the standalone executable, follow the [quick start](../release/0.4.2/README.txt). To run from source, use Python 3.11 or newer with Tcl/Tk and the [root setup instructions](../README.md#windows). After installing dependencies in an active Python environment, you can also run `.\windows\run_app.ps1` in PowerShell.

The common Python package lives under `windows/src/inputbridge`. Linux injects its own capture adapter and shares the same controller, TLS server, settings and UI.

## Control and recovery

- The tray menu can open the panel, switch to the preferred phone mode, return, pause, open settings or exit. Double-click the icon to reopen the panel. Start minimized only takes effect with a saved pairing, a working listener and a visible tray icon.
- Change the toggle and emergency bindings under **Settings → Shortcuts**. Use **Shift + Caps Lock** for both devices, **Shift + Caps Lock + backtick** for keyboard only and **Shift + backtick** for mouse only. Repeat the shortcut to return. Plain **Caps Lock** changes letter case. **Ctrl + Alt + F12** is the emergency return.
- In mouse mode, pointer positions use the physical virtual desktop, including negative monitor origins. Motion still updates Windows’ absolute cursor coordinates. Routed clicks and wheel events are suppressed locally. A local press made before switching still gets its local release.
- Hooks cannot control the secure desktop, sign-in prompts, secure attention sequences or every elevated application. An interrupted connection restores local control and clears queued input. If an application reserves a chord, try an ordinary desktop window.
- Preferences live in `%USERPROFILE%\.inputbridge\config.json`. Windows protects the enrolled key and certificate key using the current account’s DPAPI in `pairing.bin`. **Disconnect** stops listening. **Forget phone** removes the saved relationship.

## Packaging

See the [portable build instructions](../release/README_RELEASE.md#portable-desktop-builds) for a single executable.

### Optional folder build

From the repository root with an active virtual environment, run

```powershell
python -m pip install -r windows\requirements.txt pyinstaller
Set-Location windows
python -m PyInstaller --clean --noconfirm InputBridge.spec
```

Distribute the whole new `windows\dist\InputBridge` folder including `_internal`. Build on Windows. Do not mix files with an earlier output folder or use the archived ZIP. Run the [hardware checks](../docs/TEST_PLAN.md) before sharing a build.

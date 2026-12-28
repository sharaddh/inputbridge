"""One-file Windows or Linux distribution. Run with PyInstaller on the target OS."""
import platform
import re
import subprocess
import sys
from pathlib import Path

root = Path(SPECPATH).parent
src = root / "windows" / "src"
android_build = (root / "android" / "app" / "build.gradle.kts").read_text(encoding="utf-8")
version = re.search(r'versionName\s*=\s*"(\d+\.\d+\.\d+)"', android_build).group(1)
arch = platform.machine().lower()
if arch == "amd64":
    arch = "x86_64"
windows = sys.platform == "win32"
if windows:
    target = "Windows-" + {"x86_64": "x64", "i386": "x86"}.get(arch, arch)
elif sys.platform.startswith("linux"):
    target = "Linux-" + arch
else:
    raise SystemExit("Run this spec on Windows or Linux.")
name = f"InputBridge-{version}-{target}"

options = {}
if windows:
    from PyInstaller.utils.win32 import versioninfo as vi

    numbers = tuple(map(int, version.split("."))) + (0,)
    info = {
        "FileDescription": "InputBridge",
        "FileVersion": version,
        "InternalName": "InputBridge",
        "OriginalFilename": name + ".exe",
        "ProductName": "InputBridge",
        "ProductVersion": version,
    }
    options["icon"] = str(root / "windows" / "InputBridge.ico")
    options["version"] = vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=numbers, prodvers=numbers, mask=0x3F, flags=0, OS=0x40004, fileType=1),
        kids=[
            vi.StringFileInfo([vi.StringTable("040904B0", [vi.StringStruct(k, v) for k, v in info.items()])]),
            vi.VarFileInfo([vi.VarStruct("Translation", [1033, 1200])]),
        ],
    )

analysis = Analysis(
    [str(src / "inputbridge" / "app.py")],
    pathex=[str(src)],
    excludes=["inputbridge.linux_capture", "inputbridge.linux_native", "inputbridge.linux_shortcuts"]
    if windows else ["inputbridge.input_capture", "inputbridge.tray"],
)
if not windows:
    # Prefer the system's libgcc runtime. Bundling the build host's version can
    # require a much newer glibc than either Python or the cryptography wheel.
    analysis.binaries = [item for item in analysis.binaries if item[0] != "libgcc_s.so.1"]
    subprocess.run(["make", "-C", str(root / "linux" / "native"), "all"], check=True)
    # Keep these executable, but use the host's display libraries. A missing
    # Wayland library should never affect an X11 session (or vice versa).
    for backend in ("x11", "wayland"):
        helper = root / "linux" / "build" / "native" / ("inputbridge-" + backend)
        analysis.binaries.append(("native/" + helper.name, str(helper), "BINARY"))

exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name=name,
    console=not windows,
    upx=False,
    **options,
)
